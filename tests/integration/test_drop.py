import os
import tempfile
import unittest

from mini_rdbms.integration.database import Database
from mini_rdbms.integration.session import Session


class DropTest(unittest.TestCase):
    def test_drop_table_removes_it_from_the_db_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "x.db")
            session = Session(Database(path))
            session.execute("CREATE TABLE keep (id INT PRIMARY KEY)")
            session.execute("CREATE TABLE temp (id INT PRIMARY KEY)")
            session.execute("INSERT INTO temp VALUES (1)")
            session.execute("SELECT * FROM temp WHERE id = 1")  # creates an automatic index
            self.assertEqual(session.execute("DROP TABLE temp").unwrap(), {"dropped": "TABLE temp"})
            self.assertFalse(session.execute("SELECT * FROM temp").is_ok)
            self.assertEqual(session.database.catalog.list_indexes(), ())
            reopened = Database(path)
            self.assertEqual([table.name for table in reopened.catalog.list_tables()], ["keep"])
            # the name can be used again
            self.assertTrue(session.execute("CREATE TABLE temp (id INT PRIMARY KEY, note TEXT)").is_ok)

    def test_drop_index_falls_back_to_scan(self) -> None:
        session = Session(Database())
        session.execute("CREATE TABLE t (id INT PRIMARY KEY, v INT)")
        session.execute("CREATE INDEX t_v ON t (v) USING BTREE")
        self.assertTrue(session.execute("DROP INDEX t_v").is_ok)
        self.assertFalse(session.execute("DROP INDEX t_v").is_ok)
        self.assertIsNone(session.database.indexes.get("t_v"))

    def test_drop_if_exists_skips_missing_names(self) -> None:
        session = Session(Database())
        self.assertFalse(session.execute("DROP TABLE nothing").is_ok)
        self.assertEqual(session.execute("DROP TABLE IF EXISTS nothing").unwrap(), {"dropped": None})
        self.assertTrue(session.execute("DROP INDEX IF EXISTS nothing").is_ok)

    def test_drop_is_refused_inside_a_transaction(self) -> None:
        session = Session(Database())
        session.execute("CREATE TABLE t (id INT PRIMARY KEY)")
        session.execute("BEGIN")
        result = session.execute("DROP TABLE t")
        self.assertFalse(result.is_ok)
        self.assertIn("not allowed inside a transaction", str(result.error))


if __name__ == "__main__":
    unittest.main()
