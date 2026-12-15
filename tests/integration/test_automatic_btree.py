import unittest

from mini_rdbms.integration.database import Database
from mini_rdbms.integration.session import Session


class AutomaticBTreeTest(unittest.TestCase):
    def test_comparator_uses_explicit_ordered_index(self) -> None:
        session = Session(Database())
        session.execute("CREATE TABLE menu_items (item_name TEXT, price INT)")
        session.execute(
            "INSERT INTO menu_items VALUES ('Tea', 100), ('Cake', 150), ('Soup', 80)"
        )
        rows = session.execute(
            "SELECT item_name FROM menu_items WHERE price >= 100"
        ).unwrap()
        self.assertEqual(
            {row["item_name"] for row in rows},
            {"Tea", "Cake"},
        )
        self.assertEqual(session.database.catalog.indexes(), ())
        session.execute("CREATE INDEX prices ON menu_items (price) USING BTREE").unwrap()
        plan = session.execute(
            "EXPLAIN SELECT item_name FROM menu_items WHERE price >= 100"
        ).unwrap()["plan"]
        self.assertEqual(plan["access_path"], "BTREE_RANGE")


if __name__ == "__main__":
    unittest.main()
