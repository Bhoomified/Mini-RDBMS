import unittest

from mini_rdbms.integration.database import Database
from mini_rdbms.integration.session import Session


def session() -> Session:
    s = Session(Database())
    s.execute("CREATE TABLE dept (id INT PRIMARY KEY, name TEXT)")
    s.execute("CREATE TABLE emp (id INT PRIMARY KEY, name TEXT, dept_id INT, salary INT)")
    s.execute("INSERT INTO dept VALUES (1, 'AI')")
    s.execute("INSERT INTO emp VALUES (1, 'Asha', 1, 85000)")
    return s


class ExplainPhase2Test(unittest.TestCase):
    def test_explain_lists_the_pipeline_in_logical_order(self) -> None:
        details = session().execute(
            "EXPLAIN SELECT d.name, COUNT(*) AS n FROM emp e JOIN dept d ON e.dept_id = d.id "
            "WHERE e.salary > 1000 GROUP BY d.name HAVING COUNT(*) > 0 ORDER BY n DESC LIMIT 3"
        ).unwrap()
        steps = details["pipeline"]
        names = [step.split(". ", 1)[1].split()[0] for step in steps]
        self.assertEqual(names, ["SCAN", "INNER", "FILTER:", "GROUP", "HAVING:", "PROJECT:", "SORT:", "LIMIT"])
        self.assertIn("HASH JOIN", steps[1])

    def test_explain_reports_nested_loop_without_equality(self) -> None:
        details = session().execute(
            "EXPLAIN SELECT e.name FROM emp e JOIN dept d ON e.dept_id > d.id"
        ).unwrap()
        self.assertIn("NESTED LOOP", details["pipeline"][1])

    def test_explain_does_not_change_data_or_create_indexes(self) -> None:
        s = session()
        s.execute("EXPLAIN SELECT * FROM emp WHERE salary > 5")
        self.assertEqual(s.database.catalog.list_indexes(), ())

    def test_trace_shows_operator_row_counts(self) -> None:
        s = session()
        s.execute("SELECT name FROM emp WHERE salary > 1000 ORDER BY name")
        stages = [item["stage"] for item in s.executor.last_trace if item["engine"] == "E2"]
        self.assertIn("scan", stages)
        self.assertIn("filter", stages)
        self.assertIn("sort", stages)


if __name__ == "__main__":
    unittest.main()
