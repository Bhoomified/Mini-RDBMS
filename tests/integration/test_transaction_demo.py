import os
import subprocess
import sys
import unittest

from mini_rdbms.integration.database import Database


class TransactionDemoTest(unittest.TestCase):
    def test_lock_snapshot_shows_holders_and_waits(self) -> None:
        manager = Database().transactions
        first, second = manager.begin(), manager.begin()
        manager.lock_manager.acquire_exclusive(first, "table:a")
        manager.lock_manager.acquire_shared(second, "table:b")
        snapshot = manager.lock_manager.snapshot()
        self.assertEqual(snapshot["locks"]["table:a"], {"mode": "X", "holders": [first.transaction_id]})
        self.assertEqual(snapshot["locks"]["table:b"]["mode"], "S")
        self.assertEqual(snapshot["waits"], {})

    def test_narrated_demo_runs(self) -> None:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        completed = subprocess.run(
            [sys.executable, os.path.join(root, "examples", "transaction_demo.py")],
            capture_output=True, text=True, timeout=60, check=True,
        )
        self.assertIn("aborted as deadlock victim", completed.stdout)
        self.assertIn("wait-for graph", completed.stdout)


if __name__ == "__main__":
    unittest.main()
