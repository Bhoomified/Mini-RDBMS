"""Local Studio HTTP adapter. Each tab serializes only its own requests."""

import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from .common.errors import MiniRdbmsError
from .integration.manager import DatabaseManager
from .integration.session import Session
from .integration.labs import benchmark, lock_lab

COMPANY_SETUP = (
    "CREATE TABLE departments (dept_id INT PRIMARY KEY, dept_name TEXT NOT NULL, budget INT)",
    "INSERT INTO departments VALUES (1, 'AI', 500000), (2, 'Systems', 300000), "
    "(3, 'Data', 250000), (4, 'Design', NULL)",
    "CREATE TABLE staff (emp_id INT PRIMARY KEY, name TEXT NOT NULL, dept_id INT, "
    "salary INT, rating FLOAT, active BOOL)",
    "INSERT INTO staff VALUES (101, 'Asha', 1, 85000, 4.8, TRUE), (102, 'Rohan', 2, 72000, 4.2, TRUE), "
    "(103, 'Meera', 1, 92000, 4.9, TRUE), (104, 'Kabir', 3, 68000, 4.0, FALSE), "
    "(105, 'Diya', 2, 78000, 4.5, TRUE), (106, 'Arjun', 3, 71000, NULL, TRUE), "
    "(107, 'Zoya', NULL, 60000, 3.9, TRUE)",
)

COMPANY_SCHEMAS = {
    "departments": (
        ("dept_id", "INT", False, True),
        ("dept_name", "TEXT", False, False),
        ("budget", "INT", True, False),
    ),
    "staff": (
        ("emp_id", "INT", False, True),
        ("name", "TEXT", False, False),
        ("dept_id", "INT", True, False),
        ("salary", "INT", True, False),
        ("rating", "FLOAT", True, False),
        ("active", "BOOL", True, False),
    ),
}


@dataclass
class Tab:
    name: str
    session: Session
    lock: threading.Lock = field(default_factory=threading.Lock)
    seen: float = field(default_factory=time.monotonic)
    closed: bool = False

    def status(self):
        tx = self.session.executor.transaction
        return dict(
            database=self.name,
            transaction=tx.transaction_id if tx else None,
            state=tx.state.value if tx else "IDLE",
        )

    def response(self, sql, result):
        executor = self.session.executor
        value = result.value
        error = result.error
        return dict(
            ok=result.is_ok,
            sql=sql,
            value=value,
            rows=value if isinstance(value, list) else [],
            columns=executor.columns,
            statement=executor.statement_type,
            affected=value.get("affected") if isinstance(value, dict) else None,
            trace=executor.last_trace,
            metrics=executor.metrics,
            **self.status(),
            error=(
                None
                if not error
                else dict(
                    category=error.category,
                    message=str(error),
                    position=asdict(error.position) if error.position else None,
                )
            ),
        )


class WebState:
    def __init__(self, path):
        path = Path(path)
        self.manager = DatabaseManager(path.parent)
        self.default = path.stem
        self.session = self.manager.open(self.default, create=not path.exists())
        self.tabs = {"default": Tab(self.default, self.session)}
        self.registry = threading.Lock()

    def close(self, key, tab):
        with self.registry:
            if self.tabs.pop(key, None) is None:
                return
            tab.closed = True
        self.manager.release(tab.name, tab.session)

    def cleanup(self, shutdown=False):
        with self.registry:
            entries = list(self.tabs.items())
        for key, tab in entries:
            if shutdown or (key != "default" and time.monotonic() - tab.seen > 1800):
                if tab.lock.acquire(blocking=shutdown):
                    try:
                        if shutdown or time.monotonic() - tab.seen > 1800:
                            self.close(key, tab)
                    finally:
                        tab.lock.release()

    def request(self, action, data):
        self.cleanup()
        if action == "databases":
            return dict(ok=True, names=self.manager.names(), default=self.default)
        if action in ("sessions", "create"):
            name = data.get("database", self.default)
            tab = Tab(name, self.manager.open(name, create=action == "create"))
            key = uuid.uuid4().hex
            with self.registry:
                self.tabs[key] = tab
            return dict(ok=True, session=key, **tab.status())
        if action == "benchmark":
            return dict(ok=True, results=benchmark(data.get("size", 1000)))
        if action == "lab":
            return dict(ok=True, results=lock_lab())
        key = data.get("session", "default")
        with self.registry:
            tab = self.tabs.get(key) if isinstance(key, str) else None
        if not tab:
            raise ValueError("unknown or expired session")
        with tab.lock:
            if tab.closed:
                raise ValueError("closed session")
            tab.seen = time.monotonic()
            s = tab.session
            db = s.database
            if action == "close" and key != "default":
                self.close(key, tab)
                return dict(ok=True)
            if action in ("status", "transactions", "locks", "waits"):
                return dict(ok=True, **tab.status(), **db.transactions.inspect())
            if action in ("schema", "indexes", "storage", "wal", "pages"):
                return dict(ok=True, **db.inspect(s.executor.transaction, action))
            if action in ("demo", "demo2"):
                with db.transactions.guard:
                    if s.executor.transaction:
                        raise ValueError("finish the transaction before loading samples")
                    if action == "demo":
                        if db.catalog.get_table("students") is None:
                            s.execute("CREATE TABLE students (id INT PRIMARY KEY, name TEXT, age INT)").unwrap()
                        rows = s.execute("SELECT COUNT(*) AS n FROM students").unwrap()[0]["n"]
                        if rows:
                            return dict(ok=True, value={"rows": rows})
                        sql = "INSERT INTO students VALUES (1, 'Alice', 20), (2, 'Bob', 17)"
                        return tab.response(sql, s.execute(sql))
                    tables = {
                        name: db.catalog.get_table(name)
                        for name in COMPANY_SCHEMAS
                    }
                    present = [name for name, schema in tables.items() if schema]
                    if present:
                        compatible = len(present) == len(COMPANY_SCHEMAS) and all(
                            tuple(
                                (column.name, column.data_type.value, column.nullable, column.primary_key)
                                for column in tables[name].columns
                            )
                            == expected
                            for name, expected in COMPANY_SCHEMAS.items()
                        )
                        if not compatible:
                            raise ValueError(
                                "company sample conflicts with existing table(s): "
                                + ", ".join(present)
                            )
                        return dict(ok=True, value={"created": "already present"})
                    for statement in COMPANY_SETUP:
                        s.execute(statement).unwrap()
                    return dict(ok=True, value={"created": "company"})
            if action not in ("query", "batch", "plan", "table"):
                raise ValueError("unknown action")
            sql = data.get("sql")
            if action == "table":
                table = data.get("table")
                if not isinstance(table, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
                    raise ValueError("invalid table")
                sql = f"SELECT * FROM {table}"
            if not isinstance(sql, str) or not sql.strip():
                raise ValueError("SQL text required")
            if action == "plan":
                sql = "EXPLAIN " + sql
            if action == "batch":
                results = [tab.response(text, result) for text, result in s.batch(sql)]
                if not results:
                    raise ValueError("no statements")
                return dict(
                    ok=results[-1]["ok"],
                    results=results,
                    completed=sum(r["ok"] for r in results),
                    **tab.status(),
                )
            return tab.response(sql, s.execute(sql))


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            assets = {
                "/": ("index.html", "text/html"),
                "/studio.js": ("studio.js", "text/javascript"),
                "/studio.css": ("studio.css", "text/css"),
            }
            if url.path in assets:
                name, mime = assets[url.path]
                self.send_body(200, (Path(__file__).parent / "static" / name).read_bytes(), mime)
            elif url.path in {
                "/api/" + a
                for a in (
                    "schema",
                    "status",
                    "databases",
                    "transactions",
                    "locks",
                    "waits",
                    "indexes",
                    "storage",
                    "wal",
                    "pages",
                )
            }:
                self.api({k: v[0] for k, v in parse_qs(url.query).items()})
            else:
                self.send_error(404)

        def do_POST(self):
            self.api(None)

        def api(self, data):
            try:
                if data is None:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= size <= 1000000:
                        raise ValueError("invalid request size")
                    if self.headers.get("Sec-Fetch-Site") == "cross-site":
                        raise ValueError("cross-site requests disabled")
                    data = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(data, dict) or not self.path.startswith("/api/"):
                    raise ValueError("expected a JSON object and API route")
                response = state.request(urlsplit(self.path).path[5:], data)
                code = 200 if response["ok"] else 400
                body = json.dumps(response, allow_nan=False).encode()
            except (ValueError, MiniRdbmsError, UnicodeError) as error:
                code = 400
                body = json.dumps(
                    dict(ok=False, error=dict(category="request", message=str(error)))
                ).encode()
            except Exception:
                code = 500
                body = b'{"ok":false,"error":{"message":"Internal server error"}}'
            self.send_body(code, body, "application/json")

        def send_body(self, code, body, mime):
            try:
                self.send_response(code)
                self.send_header("Content-Type", mime + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


def serve(host="127.0.0.1", port=8765, database_path=None):
    state = WebState(database_path or Path.cwd() / "data" / "minirdb.db")
    with ThreadingHTTPServer((host, port), make_handler(state)) as server:
        address = "localhost" if host == "127.0.0.1" else host
        print(f"Mini RDBMS — open http://{address}:{server.server_port}/ (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            state.cleanup(shutdown=True)


if __name__ == "__main__":
    serve()
