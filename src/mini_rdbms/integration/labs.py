"""Isolated experiments using the same SQL interface as Studio."""

from concurrent.futures import ThreadPoolExecutor
from statistics import median
from time import perf_counter, sleep, monotonic

from .database import Database
from .session import Session


def benchmark(size):
    if type(size) is not int or not 10 <= size <= 10000:
        raise ValueError("choose 10 to 10000 rows")
    s = Session(Database())
    s.execute("CREATE TABLE samples (k INT)").unwrap()
    s.execute("INSERT INTO samples VALUES " + ",".join(f"({i})" for i in range(size))).unwrap()
    results = []
    for predicate, kind in [(f"k = {size//2}", "HASH"), (f"k >= {size-size//10}", "BTREE")]:
        expected = None
        for indexed in (False, True):
            build = None
            if indexed:
                start = perf_counter()
                s.execute(f"CREATE INDEX sample_idx ON samples (k) USING {kind}").unwrap()
                build = (perf_counter() - start) * 1000
            times = []
            for _ in range(5):
                rows = s.execute("SELECT * FROM samples WHERE " + predicate).unwrap()
                if expected is not None and rows != expected:
                    raise ValueError("strategy results differ")
                expected = rows
                metrics = s.executor.metrics
                times.append(metrics["duration_ms"])
            results.append(
                dict(
                    predicate=predicate,
                    path=metrics["access_path"],
                    examined=metrics["rows_examined"],
                    returned=len(rows),
                    median_ms=round(median(times), 4),
                    build_ms=round(build, 4) if indexed else None,
                )
            )
        s.execute("DROP INDEX sample_idx").unwrap()
    return results


def lock_lab():
    db = Database()
    a, b = Session(db), Session(db)
    for name in ("one", "two"):
        a.execute(f"CREATE TABLE {name} (v INT)").unwrap()
    for session, name in [(a, "one"), (b, "two")]:
        session.execute("BEGIN").unwrap()
        session.execute(f"INSERT INTO {name} VALUES (1)").unwrap()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(a.execute, "INSERT INTO two VALUES (2)")
        deadline = monotonic() + 2
        while not db.transactions.inspect()["waits"] and monotonic() < deadline:
            sleep(0.005)
        waiting = db.transactions.inspect()
        victim = pool.submit(b.execute, "INSERT INTO one VALUES (2)").result(timeout=5)
        first.result(timeout=5).unwrap()
        a.execute("COMMIT").unwrap()
        return dict(waiting=waiting, error=str(victim.error), resolved=db.transactions.inspect())
