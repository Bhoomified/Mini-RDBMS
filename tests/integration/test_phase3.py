"""Phase 3 contracts, with isolated database files and bounded lock waits."""

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from mini_rdbms.common.errors import RecoveryError, StorageError
from mini_rdbms.integration.database import Database
from mini_rdbms.integration.labs import benchmark, lock_lab
from mini_rdbms.integration.session import Session
from mini_rdbms.storage.page import PAGE_SIZE
from mini_rdbms.storage.page_manager import PageManager
from mini_rdbms.storage.wal import BEGIN, COMMIT, PAGE_IMAGE, WriteAheadLog
from mini_rdbms.web import WebState, make_handler


class Phase3(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = str(Path(temp.name) / "demo.db")
        self.db = Database(self.path)
        self.addCleanup(self.db.close)
        self.s = Session(self.db)
        self.run_sql("CREATE TABLE t (id INT PRIMARY KEY, v TEXT NOT NULL)")
        self.run_sql("INSERT INTO t VALUES (1,'one'),(2,'two')")

    def run_sql(self, query):
        return self.s.execute(query).unwrap()

    def reopened(self):
        return Session(Database(self.path)).execute("SELECT * FROM t ORDER BY id").unwrap()

    def test_batch(self):
        results = list(
            self.s.batch(
                "/* a; */ BEGIN; INSERT INTO t VALUES(3,'A;B''s'); -- ;\nEND TRANSACTION; @; DELETE FROM t"
            )
        )
        self.assertEqual(len(results), 4)
        self.assertEqual(results[-1][1].error.category, "lexical")
        self.assertEqual(self.reopened()[-1]["v"], "A;B's")

    def test_metadata_and_schema_rewrite(self):
        self.run_sql("CREATE TABLE IF NOT EXISTS t (id INT)")
        self.run_sql("CREATE INDEX ix ON t (v) USING HASH")
        self.run_sql("ALTER TABLE t ADD COLUMN note TEXT")
        self.assertEqual(self.run_sql("SHOW TABLES"), [{"name": "t"}])
        self.assertEqual(self.run_sql("DESCRIBE t")[-1]["name"], "note")
        self.assertEqual(self.run_sql("SHOW INDEXES FROM t")[0]["name"], "ix")
        self.assertIsNone(self.reopened()[0]["note"])
        self.assertFalse(self.s.execute("ALTER TABLE t ADD COLUMN bad INT NOT NULL").is_ok)
        self.assertEqual(self.run_sql("SELECT id FROM t WHERE v='two'"), [{"id": 2}])

    def test_contextual_identifiers_and_semantic_location(self):
        self.run_sql("CREATE TABLE tables (end INT, column TEXT)")
        self.run_sql("SELECT end FROM tables")
        error = self.s.execute("SELECT unknown_name FROM t").error
        self.assertEqual(error.position.column, 8)
        self.assertFalse(self.s.execute("SELECT id AS x, v AS x FROM t").is_ok)

    def test_abort_on_all_errors(self):
        for invalid in (
            "BEGIN",
            "SELECT FROM t",
            "SELECT bad FROM t",
            "INSERT INTO t VALUES (1,'x')",
            "DROP TABLE t",
        ):
            self.run_sql("BEGIN")
            self.run_sql("DELETE FROM t WHERE id=2")
            self.assertFalse(self.s.execute(invalid).is_ok)
            self.assertIsNone(self.s.executor.transaction)
            self.assertEqual(len(self.run_sql("SELECT * FROM t")), 2)
        for action in ("COMMIT", "END", "END TRANSACTION", "ROLLBACK"):
            self.assertFalse(self.s.execute(action).is_ok)

    def test_oversize_relocation_is_atomic(self):
        self.run_sql("CREATE INDEX ix ON t (v) USING HASH")
        self.assertFalse(self.s.execute("UPDATE t SET v='" + "x" * 5000 + "' WHERE id=1").is_ok)
        self.assertEqual(self.run_sql("SELECT id FROM t WHERE v='one'"), [{"id": 1}])

    def test_explain_analyze(self):
        path = Path(self.path)
        before = path.stat()
        with patch.object(self.db.storage, "scan", side_effect=AssertionError("unexpected scan")):
            plan = self.run_sql("EXPLAIN SELECT * FROM t WHERE id=1")
        self.assertEqual(plan["plan"]["access_path"], "FULL_SCAN")
        self.assertNotIn("actual", plan)
        self.assertEqual(self.db.catalog.indexes(), ())
        self.assertEqual(path.stat().st_ino, before.st_ino)
        self.assertFalse(self.s.execute("EXPLAIN ANALYZE DELETE FROM t").is_ok)
        self.run_sql("CREATE INDEX ix ON t (id) USING HASH")
        metrics = self.run_sql("EXPLAIN ANALYZE SELECT * FROM t WHERE id>0 AND id=2")["actual"]
        self.assertEqual(metrics["actual_candidates"], 1)
        self.assertEqual(metrics["rows_returned"], 1)
        self.assertEqual(metrics["record_fetches"], 1)
        self.assertGreater(metrics["duration_ms"], 0)

    def test_direct_index_writes(self):
        self.run_sql("CREATE INDEX ix ON t (id) USING BTREE")
        with patch.object(self.db.storage, "scan", side_effect=AssertionError("full scan")):
            self.assertEqual(self.run_sql("UPDATE t SET v='X' WHERE id>=1 AND id=2")["affected"], 1)
            self.assertEqual(self.run_sql("DELETE FROM t WHERE id>1")["affected"], 1)
        self.assertEqual(self.reopened(), [{"id": 1, "v": "one"}])

    def test_isolation_and_shutdown(self):
        other = Session(self.db)
        self.run_sql("BEGIN")
        self.run_sql("INSERT INTO t VALUES (3,'secret')")
        self.run_sql("SELECT * FROM t")
        self.run_sql("EXPLAIN SELECT * FROM t")
        other.execute("BEGIN").unwrap()
        other.execute("COMMIT").unwrap()
        with self.assertRaises(StorageError):
            self.db.persist()
        with self.assertRaises(StorageError):
            self.db.inspect(section="storage")
        self.assertEqual(len(self.reopened()), 2)
        self.db.close()
        self.assertEqual(len(self.reopened()), 2)

    def test_shared_readers_and_upgrade(self):
        other = Session(self.db)
        for s in [self.s, other]:
            s.execute("BEGIN").unwrap()
            s.execute("SELECT * FROM t").unwrap()
        locks = self.db.transactions.inspect()["locks"]["table:t"]
        self.assertEqual(len(locks["holders"]), 2)
        other.execute("COMMIT").unwrap()
        self.run_sql("UPDATE t SET v='hidden'")
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(other.execute, "SELECT * FROM t")
            deadline = time.monotonic() + 1
            while not self.db.transactions.inspect()["waits"] and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertFalse(pending.done())
            self.run_sql("ROLLBACK")
            self.assertEqual(pending.result(timeout=2).unwrap()[0]["v"], "one")
        self.assertFalse(self.db.transactions.inspect()["waits"])

    def test_stale_handle(self):
        other = Session(Database(self.path))
        self.run_sql("DELETE FROM t")
        self.assertFalse(other.execute("UPDATE t SET v='obsolete'").is_ok)
        self.assertEqual(self.reopened(), [])

    def test_page_and_slot_inspection(self):
        info = self.db.inspect(section="storage")
        self.assertEqual(info["physical_pages"] * PAGE_SIZE, Path(self.path).stat().st_size)
        page = info["tables"]["t"]["pages"][0]
        self.assertEqual(page["used_bytes"] + page["free_bytes"], PAGE_SIZE)
        self.assertEqual(page["slots"][0]["rid"], 1)
        self.assertEqual(info["wal"]["last_append_sequence"][-1]["type"], "COMMIT")
        pm = PageManager(self.path + ".pages")
        pm.write_page(0, b"A" * PAGE_SIZE)
        pm.write_page(0, b"B" * PAGE_SIZE)
        self.assertEqual(pm.read_page(0), b"B" * PAGE_SIZE)

    def test_wal_tail_and_checksum(self):
        wal = WriteAheadLog(self.path + ".log")
        wal.append(7, PAGE_IMAGE, b"ok")
        wal.append(7, COMMIT, b"")
        wal.append(7, BEGIN, b"")
        wal.append(7, PAGE_IMAGE, b"incomplete")
        path = Path(wal.path)
        raw = path.read_bytes()
        path.write_bytes(raw[:-2])
        self.assertEqual(wal.recover(), [(7, b"ok")])
        path.write_bytes(raw[:-1] + b"!")
        with self.assertRaises(RecoveryError):
            wal.recover()

    def test_labs(self):
        demo = lock_lab()
        self.assertTrue(demo["waiting"]["waits"])
        self.assertTrue(demo["resolved"]["deadlock"])
        self.assertEqual(demo["resolved"]["locks"], {})
        self.assertEqual([r["examined"] for r in benchmark(100)], [100, 1, 100, 10])

    def test_studio_tabs_and_switch(self):
        state = WebState(self.path)
        self.addCleanup(state.cleanup, True)
        a = state.request("sessions", {})["session"]
        b = state.request("sessions", {})["session"]

        def query(key, sql):
            return state.request("query", dict(session=key, sql=sql))

        self.assertTrue(query(a, "BEGIN")["transaction"])
        self.assertIsNone(query(b, "SELECT * FROM t")["transaction"])
        query(a, "DELETE FROM t")
        state.request("close", dict(session=a))
        self.assertEqual(len(query(b, "SELECT * FROM t")["rows"]), 2)
        result = query(b, "SELECT v FROM t WHERE id=0")
        self.assertEqual(result["columns"], ["v"])
        self.assertEqual(result["trace"][0]["detail"], result["sql"])
        new = state.request("create", dict(database="empty"))["session"]
        self.assertEqual(query(new, "SHOW TABLES")["rows"], [])
        for name in ["../bad", "/tmp/db", "empty", "", 42]:
            with self.assertRaises(ValueError):
                state.request("create", dict(database=name))

    def test_http_validation(self):
        state = WebState(self.path)
        self.addCleanup(state.cleanup, True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        for data in [b"[", b"[]", b'{"sql":5}']:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(base + "/api/query", data, timeout=2)
            self.assertEqual(caught.exception.code, 400)
            self.assertFalse(json.load(caught.exception)["ok"])
        for asset in ("/", "/studio.js", "/studio.css"):
            with urllib.request.urlopen(base + asset, timeout=2) as response:
                self.assertGreater(len(response.read()), 100)
