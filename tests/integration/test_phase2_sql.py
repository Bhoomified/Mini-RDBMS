"""End-to-end Phase 2 SQL through Session, including persistence in the .db file."""

import os
import tempfile
import unittest

from mini_rdbms.integration.database import Database
from mini_rdbms.integration.session import Session

SETUP = [
    "CREATE TABLE departments (dept_id INT PRIMARY KEY, dept_name TEXT NOT NULL, budget INT)",
    "INSERT INTO departments VALUES (1, 'AI', 500000), (2, 'Systems', 300000), "
    "(3, 'Data', 250000), (4, 'Design', NULL)",
    "CREATE TABLE employees (emp_id INT PRIMARY KEY, name TEXT NOT NULL, dept_id INT, "
    "salary INT, rating FLOAT, active BOOL)",
    "INSERT INTO employees VALUES (101, 'Asha', 1, 85000, 4.8, TRUE), (102, 'Rohan', 2, 72000, 4.2, TRUE), "
    "(103, 'Meera', 1, 92000, 4.9, TRUE), (104, 'Kabir', 3, 68000, 4.0, FALSE), "
    "(105, 'Diya', 2, 78000, 4.5, TRUE), (106, 'Arjun', 3, 71000, NULL, TRUE), "
    "(107, 'Zoya', NULL, 60000, 3.9, TRUE)",
]


def company(path=None) -> Session:
    session = Session(Database(path))
    for sql in SETUP:
        result = session.execute(sql)
        assert result.is_ok, (sql, result.error)
    return session


class Phase2SqlTest(unittest.TestCase):
    def rows(self, session: Session, sql: str):
        result = session.execute(sql)
        self.assertTrue(result.is_ok, f"{sql}: {result.error}")
        return result.value

    def test_group_by_having_order_by(self) -> None:
        rows = self.rows(company(),
            "SELECT dept_id, COUNT(*) AS staff, AVG(salary) AS avg_pay FROM employees "
            "WHERE dept_id IS NOT NULL GROUP BY dept_id HAVING COUNT(*) >= 2 ORDER BY avg_pay DESC")
        self.assertEqual(rows, [
            {"dept_id": 1, "staff": 2, "avg_pay": 88500.0},
            {"dept_id": 2, "staff": 2, "avg_pay": 75000.0},
            {"dept_id": 3, "staff": 2, "avg_pay": 69500.0},
        ])

    def test_join_with_group_by(self) -> None:
        rows = self.rows(company(),
            "SELECT d.dept_name, COUNT(e.emp_id) AS staff, SUM(e.salary) AS payroll "
            "FROM departments d LEFT JOIN employees e ON d.dept_id = e.dept_id "
            "GROUP BY d.dept_name ORDER BY d.dept_name")
        self.assertEqual(rows, [
            {"dept_name": "AI", "staff": 2, "payroll": 177000},
            {"dept_name": "Data", "staff": 2, "payroll": 139000},
            {"dept_name": "Design", "staff": 0, "payroll": None},
            {"dept_name": "Systems", "staff": 2, "payroll": 150000},
        ])

    def test_where_with_or_in_between_like(self) -> None:
        session = company()
        self.assertEqual(
            [row["name"] for row in self.rows(session,
                "SELECT name FROM employees WHERE (dept_id IN (1, 3) OR name LIKE 'Z%') "
                "AND salary BETWEEN 60000 AND 90000 ORDER BY name")],
            ["Arjun", "Asha", "Kabir", "Zoya"],
        )

    def test_three_valued_logic_drops_unknown_rows(self) -> None:
        session = company()
        self.assertEqual(self.rows(session, "SELECT name FROM employees WHERE dept_id = NULL"), [])
        names = [row["name"] for row in self.rows(session, "SELECT name FROM employees WHERE dept_id != 1")]
        self.assertNotIn("Zoya", names)  # NULL != 1 is UNKNOWN, not TRUE

    def test_top_n_with_limit_offset(self) -> None:
        rows = self.rows(company(), "SELECT name FROM employees ORDER BY salary DESC LIMIT 2 OFFSET 1")
        self.assertEqual(rows, [{"name": "Asha"}, {"name": "Diya"}])

    def test_update_with_expression_and_rollback(self) -> None:
        session = company()
        session.execute("BEGIN")
        self.assertEqual(self.rows(session,
            "UPDATE employees SET salary = salary + 1000 WHERE dept_id = 1 OR rating < 4.1"),
            {"affected": 4})
        self.assertEqual(self.rows(session, "SELECT SUM(salary) AS s FROM employees"), [{"s": 530000}])
        session.execute("ROLLBACK")
        self.assertEqual(self.rows(session, "SELECT SUM(salary) AS s FROM employees"), [{"s": 526000}])

    def test_delete_with_complex_where_uses_three_valued_logic(self) -> None:
        session = company()
        self.assertEqual(self.rows(session, "DELETE FROM employees WHERE NOT (dept_id IN (1, 2))"), {"affected": 2})
        self.assertEqual(len(self.rows(session, "SELECT * FROM employees")), 5)  # Zoya (NULL dept) stays

    def test_indexed_predicate_inside_complex_where(self) -> None:
        session = company()
        session.execute("CREATE INDEX emp_salary ON employees (salary) USING BTREE")
        rows = self.rows(session,
            "SELECT name FROM employees WHERE salary >= 78000 AND (active = TRUE OR rating > 4) ORDER BY name")
        self.assertEqual([row["name"] for row in rows], ["Asha", "Diya", "Meera"])
        self.assertIn("BTREE_RANGE", " ".join(step["detail"] for step in session.executor.last_trace))

    def test_queries_work_after_reopening_the_db_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "company.db")
            company(path)
            reopened = Session(Database(path))
            rows = self.rows(reopened,
                "SELECT d.dept_name, MAX(e.salary) AS top FROM employees e JOIN departments d "
                "ON e.dept_id = d.dept_id GROUP BY d.dept_name ORDER BY top DESC LIMIT 1")
            self.assertEqual(rows, [{"dept_name": "AI", "top": 92000}])
            with open(path, "rb") as file:
                self.assertEqual(file.read(5), b"MRDP\x01")  # still the Phase 1 binary .db format


if __name__ == "__main__":
    unittest.main()
