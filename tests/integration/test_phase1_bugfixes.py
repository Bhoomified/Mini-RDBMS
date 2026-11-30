"""Regression tests for the Phase 1 bugs found while starting Phase 2."""

import unittest

from mini_rdbms.integration.database import Database
from mini_rdbms.integration.session import Session


class Phase1BugfixTest(unittest.TestCase):
    def test_delete_works_when_table_has_hash_index(self) -> None:
        # Bug 1: IndexManager.delete_row called HashIndex.delete, which did not exist.
        session = Session(Database())
        session.execute("CREATE TABLE t (id INT PRIMARY KEY, age INT)")
        session.execute("INSERT INTO t VALUES (1, 20), (2, 30)")
        session.execute("SELECT * FROM t WHERE id = 1")  # creates an automatic HASH index
        result = session.execute("DELETE FROM t WHERE id = 1")
        self.assertTrue(result.is_ok, result.error)
        self.assertEqual(result.value, {"affected": 1})
        self.assertEqual(session.execute("SELECT * FROM t").unwrap(), [{"id": 2, "age": 30}])
        self.assertIsNone(session.executor.transaction)

    def test_range_predicate_skips_null_values(self) -> None:
        # Bug 2: "age >= 18" compared None with an int and raised TypeError.
        session = Session(Database())
        session.execute("CREATE TABLE t (id INT PRIMARY KEY, age INT)")
        session.execute("INSERT INTO t VALUES (1, 20), (2, NULL), (3, 15)")
        result = session.execute("SELECT id FROM t WHERE age >= 18")
        self.assertTrue(result.is_ok, result.error)
        self.assertEqual(result.value, [{"id": 1}])

    def test_btree_index_accepts_null_rows(self) -> None:
        session = Session(Database())
        session.execute("CREATE TABLE t (id INT PRIMARY KEY, age INT)")
        session.execute("CREATE INDEX t_age ON t (age) USING BTREE")
        self.assertTrue(session.execute("INSERT INTO t VALUES (1, NULL), (2, 40)").is_ok)
        self.assertEqual(session.execute("SELECT id FROM t WHERE age > 30").unwrap(), [{"id": 2}])
        self.assertTrue(session.execute("UPDATE t SET age = 50 WHERE id = 1").is_ok)
        self.assertEqual(session.execute("SELECT id FROM t WHERE age > 45").unwrap(), [{"id": 1}])

    def test_rows_inserted_after_an_index_exists_are_found(self) -> None:
        # Bug 3: INSERT did not add new rows to existing indexes.
        session = Session(Database())
        session.execute("CREATE TABLE t (id INT PRIMARY KEY, age INT)")
        session.execute("INSERT INTO t VALUES (1, 20)")
        session.execute("SELECT * FROM t WHERE id = 1")  # automatic HASH index on id
        session.execute("INSERT INTO t VALUES (2, 30)")
        self.assertEqual(session.execute("SELECT * FROM t WHERE id = 2").unwrap(), [{"id": 2, "age": 30}])

    def test_insert_with_column_list_fills_missing_columns_with_null(self) -> None:
        # Bug 4: rows built from a column list missed the other columns.
        session = Session(Database())
        session.execute("CREATE TABLE t (id INT PRIMARY KEY, name TEXT NOT NULL, age INT)")
        self.assertTrue(session.execute("INSERT INTO t (id, name) VALUES (1, 'A')").is_ok)
        self.assertEqual(session.execute("SELECT * FROM t").unwrap(), [{"id": 1, "name": "A", "age": None}])
        self.assertFalse(session.execute("INSERT INTO t (id) VALUES (2)").is_ok)  # name is NOT NULL

    def test_unexpected_error_rolls_back_the_statement(self) -> None:
        database = Database()
        session = Session(database)
        session.execute("CREATE TABLE t (id INT PRIMARY KEY, age INT)")
        session.execute("INSERT INTO t VALUES (1, 20)")

        def broken(*_arguments):
            raise RuntimeError("simulated crash inside index maintenance")

        database.indexes.delete_row = broken
        result = session.execute("DELETE FROM t WHERE id = 1")
        self.assertFalse(result.is_ok)
        self.assertIsNone(session.executor.transaction)
        self.assertEqual(session.execute("SELECT * FROM t").unwrap(), [{"id": 1, "age": 20}])


if __name__ == "__main__":
    unittest.main()
