"""Narrated demo of E3, the transaction and concurrency engine.

Run from the project folder:
    python examples/transaction_demo.py

It shows four ideas, one at a time, with a timeline:
  1. UNDO LOG  - ROLLBACK puts old values back
  2. LOCKS     - a reader must wait while a writer holds an X lock
  3. DEADLOCK  - two transactions wait for each other; one is chosen as victim
  4. ATOMICITY - an error inside BEGIN ... rolls back the whole transaction
Each "session" is like one user at a keyboard; the threads let two users act
at the same time, exactly like two people using the web GUI together.
"""

from __future__ import annotations

import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from mini_rdbms.integration.database import Database  # noqa: E402
from mini_rdbms.integration.session import Session  # noqa: E402

START = time.perf_counter()
PRINT_LOCK = threading.Lock()


def say(who: str, text: str) -> None:
    with PRINT_LOCK:
        print(f"[{time.perf_counter() - START:5.2f}s] {who:<9} {text}")


def run(session: Session, who: str, sql: str):
    say(who, f"runs   {sql}")
    result = session.execute(sql)
    if result.is_ok:
        say(who, f"result {result.value}")
    else:
        say(who, f"ERROR  {result.error.category}: {result.error}")
    return result


def show_locks(database: Database, title: str) -> None:
    snapshot = database.transactions.lock_manager.snapshot()
    with PRINT_LOCK:
        print(f"          --- lock table: {title} ---")
        if not snapshot["locks"]:
            print("          (no locks held)")
        for resource, info in snapshot["locks"].items():
            holders = ", ".join(f"T{holder}" for holder in info["holders"])
            print(f"          {resource:<22} {info['mode']}-lock held by {holders}")
        for waiter, holders in snapshot["waits"].items():
            print(f"          wait-for graph: T{waiter} -> " + ", ".join(f"T{h}" for h in holders))


def fresh_database() -> Database:
    database = Database()  # in memory: the demo never touches your .db file
    setup = Session(database)
    setup.execute("CREATE TABLE accounts (id INT PRIMARY KEY, owner TEXT, balance INT)")
    setup.execute("INSERT INTO accounts VALUES (1, 'Asha', 1000), (2, 'Ravi', 500)")
    setup.execute("CREATE TABLE audit (id INT PRIMARY KEY, note TEXT)")
    setup.execute("INSERT INTO audit VALUES (1, 'start')")
    return database


def demo_undo_log() -> None:
    print("\n=== 1. UNDO LOG: ROLLBACK puts the old values back ===")
    database = fresh_database()
    a = Session(database)
    run(a, "Session A", "BEGIN")
    run(a, "Session A", "UPDATE accounts SET balance = balance - 100 WHERE id = 1")
    undo = database.transactions.undo_log(a.executor.transaction)
    say("E3", f"undo log now holds {len(undo._entries)} entry: 'put Asha's old row (1000) back'")
    run(a, "Session A", "SELECT owner, balance FROM accounts")
    run(a, "Session A", "ROLLBACK")
    run(a, "Session A", "SELECT owner, balance FROM accounts")


def demo_reader_waits_for_writer() -> None:
    print("\n=== 2. LOCKS: a reader waits while a writer holds an exclusive lock ===")
    database = fresh_database()
    a, b = Session(database), Session(database)
    run(a, "Session A", "BEGIN")
    run(a, "Session A", "UPDATE accounts SET balance = 900 WHERE id = 1")
    show_locks(database, "A has written, not committed")

    def reader() -> None:
        run(b, "Session B", "BEGIN")
        run(b, "Session B", "SELECT owner, balance FROM accounts")  # blocks here
        run(b, "Session B", "COMMIT")

    thread = threading.Thread(target=reader)
    thread.start()
    time.sleep(0.4)
    say("E3", "B asked for a shared (S) lock; A holds X, S and X do not mix -> B sleeps")
    show_locks(database, "B is waiting")
    run(a, "Session A", "COMMIT")
    say("E3", "A's locks are released and the waiting thread is woken up")
    thread.join()
    show_locks(database, "both finished")


def demo_deadlock() -> None:
    print("\n=== 3. DEADLOCK: A waits for B and B waits for A ===")
    database = fresh_database()
    a, b = Session(database), Session(database)
    run(a, "Session A", "BEGIN")
    run(a, "Session A", "UPDATE accounts SET balance = 800 WHERE id = 1")
    run(b, "Session B", "BEGIN")
    run(b, "Session B", "UPDATE audit SET note = 'B was here' WHERE id = 1")
    show_locks(database, "A holds accounts, B holds audit")

    thread_a = threading.Thread(target=run, args=(a, "Session A", "UPDATE audit SET note = 'A was here' WHERE id = 1"))
    thread_a.start()
    time.sleep(0.4)
    show_locks(database, "A waits for B")
    first, second = a.executor.transaction.transaction_id, b.executor.transaction.transaction_id
    say("E3", f"now B asks for accounts, which A holds: T{second} -> T{first} -> T{second} is a circle")
    run(b, "Session B", "UPDATE accounts SET balance = 0 WHERE id = 1")
    say("E3", f"the youngest transaction (largest id, T{second}) was the victim and was rolled back")
    thread_a.join()
    run(a, "Session A", "COMMIT")
    run(a, "Session A", "SELECT * FROM audit")


def demo_atomicity() -> None:
    print("\n=== 4. ATOMICITY: an error inside BEGIN undoes the whole transaction ===")
    database = fresh_database()
    a = Session(database)
    run(a, "Session A", "BEGIN")
    run(a, "Session A", "UPDATE accounts SET balance = balance - 300 WHERE id = 1")
    run(a, "Session A", "INSERT INTO accounts VALUES (2, 'Duplicate', 0)")  # primary key 2 exists
    say("E3", "the error rolled back the first UPDATE too: money is never half-moved")
    run(a, "Session A", "SELECT owner, balance FROM accounts")


if __name__ == "__main__":
    demo_undo_log()
    demo_reader_waits_for_writer()
    demo_deadlock()
    demo_atomicity()
