"""Phase 2 measurements: join algorithms, grouping and sorting.

Run:  PYTHONPATH=src python benchmarks/benchmark_phase2.py
Numbers depend on the machine; they show the *shape* of the difference
(hash join grows like n + m, nested loop like n * m).
"""

from __future__ import annotations

import time

from mini_rdbms.integration.database import Database
from mini_rdbms.integration.session import Session


def build(rows: int) -> Session:
    database = Database()
    session = Session(database)
    # no PRIMARY KEY: storage.insert checks keys with a full scan, which would
    # make loading 10,000 rows slow (same choice as benchmarks/benchmark.py)
    session.execute("CREATE TABLE dept (id INT, name TEXT)")
    session.execute("CREATE TABLE emp (id INT, dept_id INT, salary INT)")
    for number in range(rows):
        database.storage.insert("dept", {"id": number, "name": f"d{number}"})
        database.storage.insert("emp", {"id": number, "dept_id": number, "salary": 1000 + number % 97})
    return session


def timed(session: Session, sql: str) -> tuple[float, int]:
    start = time.perf_counter()
    result = session.execute(sql)
    elapsed = (time.perf_counter() - start) * 1000
    if not result.is_ok:
        raise SystemExit(f"{sql}: {result.error}")
    return elapsed, len(result.value)


def main() -> None:
    hash_sql = "SELECT e.id FROM emp e JOIN dept d ON e.dept_id = d.id"
    # the same join written without "=" so the engine must use a nested loop
    loop_sql = "SELECT e.id FROM emp e JOIN dept d ON e.dept_id >= d.id AND e.dept_id <= d.id"
    for rows in (250, 500, 1000):
        session = build(rows)
        hash_ms, hash_rows = timed(session, hash_sql)
        loop_ms, loop_rows = timed(session, loop_sql)
        assert hash_rows == loop_rows == rows
        print(f"join {rows}x{rows}: hash_join_ms={hash_ms:.2f}; nested_loop_ms={loop_ms:.2f}; rows={rows}")
    session = build(10_000)
    for label, sql in (
        ("group_by_97_groups", "SELECT salary, COUNT(*) FROM emp GROUP BY salary"),
        ("order_by_limit_10", "SELECT id FROM emp ORDER BY salary DESC, id LIMIT 10"),
        ("where_or_in", "SELECT id FROM emp WHERE salary IN (1001, 1002) OR id < 50"),
    ):
        elapsed, count = timed(session, sql)
        print(f"{label} (10000 rows): {elapsed:.2f} ms; result_rows={count}")


if __name__ == "__main__":
    main()
