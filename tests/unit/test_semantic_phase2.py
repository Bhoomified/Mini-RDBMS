import unittest

from mini_rdbms.common.types import ColumnSchema, DataType, TableSchema
from mini_rdbms.parser.lexer import Lexer
from mini_rdbms.parser.parser import Parser
from mini_rdbms.parser.semantic import SemanticAnalyzer


class CatalogStub:
    def __init__(self) -> None:
        self.tables = {
            "emp": TableSchema("emp", (
                ColumnSchema("id", DataType.INT, nullable=False, primary_key=True),
                ColumnSchema("name", DataType.TEXT, nullable=False),
                ColumnSchema("dept_id", DataType.INT),
                ColumnSchema("salary", DataType.INT),
                ColumnSchema("rating", DataType.FLOAT),
            )),
            "dept": TableSchema("dept", (
                ColumnSchema("id", DataType.INT, nullable=False, primary_key=True),
                ColumnSchema("name", DataType.TEXT),
            )),
        }

    def get_table(self, name):
        return self.tables.get(name)

    def get_index(self, name):
        return None

    def list_tables(self):
        return tuple(self.tables.values())


def check(sql: str):
    return SemanticAnalyzer(CatalogStub()).validate(Parser(Lexer(sql).tokenize()).parse())


class SemanticPhase2Test(unittest.TestCase):
    def assertValid(self, sql: str) -> None:
        result = check(sql)
        self.assertTrue(result.is_ok, f"{sql}: {result.error}")

    def assertInvalid(self, sql: str, words: str) -> None:
        result = check(sql)
        self.assertFalse(result.is_ok, sql)
        self.assertIn(words, str(result.error))

    def test_valid_phase2_queries(self) -> None:
        self.assertValid("SELECT dept_id, COUNT(*), AVG(salary) FROM emp GROUP BY dept_id HAVING COUNT(*) > 1")
        self.assertValid("SELECT e.name, d.name FROM emp e JOIN dept d ON e.dept_id = d.id")
        self.assertValid("SELECT UPPER(name) AS n FROM emp ORDER BY n")
        self.assertValid("SELECT dept_id, MAX(salary) AS top FROM emp GROUP BY dept_id ORDER BY top DESC")
        self.assertValid("SELECT name FROM emp WHERE rating IS NULL OR salary BETWEEN 1 AND 9")
        self.assertValid("UPDATE emp SET salary = ROUND(salary * 1.1) WHERE dept_id IN (1, 2)")
        self.assertValid("UPDATE emp SET rating = rating + 0.5")

    def test_group_by_rule(self) -> None:
        self.assertInvalid("SELECT name, COUNT(*) FROM emp GROUP BY dept_id", "must appear in GROUP BY")
        self.assertInvalid("SELECT * FROM emp GROUP BY dept_id", "SELECT *")
        self.assertValid("SELECT e.dept_id, COUNT(*) FROM emp e GROUP BY dept_id")  # same column, two spellings

    def test_aggregates_only_where_allowed(self) -> None:
        self.assertInvalid("SELECT name FROM emp WHERE COUNT(*) > 1", "use HAVING")
        self.assertInvalid("SELECT dept_id FROM emp GROUP BY COUNT(*)", "GROUP BY")
        self.assertInvalid("SELECT SUM(MAX(salary)) FROM emp", "nested")
        self.assertInvalid("UPDATE emp SET salary = MAX(salary)", "SET")

    def test_names(self) -> None:
        self.assertInvalid("SELECT name FROM emp e JOIN dept d ON e.dept_id = d.id", "ambiguous")
        self.assertInvalid("SELECT x.name FROM emp e", "unknown table or alias")
        self.assertInvalid("SELECT e.missing FROM emp e", "unknown column")
        self.assertInvalid("SELECT * FROM emp JOIN emp ON emp.id = emp.id", "used twice")

    def test_types(self) -> None:
        self.assertInvalid("SELECT name FROM emp WHERE salary", "TRUE/FALSE")
        self.assertInvalid("SELECT name FROM emp WHERE name > 5", "cannot compare")
        self.assertInvalid("SELECT name + 1 FROM emp", "needs INT or FLOAT")
        self.assertInvalid("SELECT SUM(name) FROM emp", "SUM needs")
        self.assertInvalid("SELECT name FROM emp WHERE name LIKE 5", "LIKE needs TEXT")
        self.assertInvalid("UPDATE emp SET salary = salary * 1.1", "ROUND")
        self.assertInvalid("SELECT NOPE(name) FROM emp", "unknown function")

    def test_order_by_position(self) -> None:
        self.assertValid("SELECT name, salary FROM emp ORDER BY 2 DESC")
        self.assertInvalid("SELECT name FROM emp ORDER BY 3", "position 3")


if __name__ == "__main__":
    unittest.main()
