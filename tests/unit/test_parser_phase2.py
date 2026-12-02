import unittest

from mini_rdbms.common.errors import SyntaxError
from mini_rdbms.parser.ast_nodes import (
    Between,
    BinaryOp,
    ColumnRef,
    FunctionCall,
    InList,
    IsNull,
    Like,
    Literal,
    SelectStatement,
    Star,
    UnaryOp,
    UpdateStatement,
)
from mini_rdbms.parser.lexer import Lexer
from mini_rdbms.parser.parser import Parser


def parse(sql: str):
    return Parser(Lexer(sql).tokenize()).parse()


def where(sql: str):
    statement = parse(f"SELECT * FROM t WHERE {sql}")
    return statement.where


class ParserPhase2Test(unittest.TestCase):
    def test_simple_select_keeps_phase1_shape(self) -> None:
        statement = parse("SELECT name, age FROM students WHERE age >= 18 AND id = 5")
        self.assertEqual(statement.columns, ("name", "age"))
        self.assertEqual(statement.items, ())
        self.assertIsNone(statement.where)
        self.assertEqual(len(statement.conditions), 2)

    def test_and_binds_tighter_than_or(self) -> None:
        expression = where("a = 1 OR b = 2 AND c = 3")
        self.assertEqual(expression.operator, "OR")
        self.assertEqual(expression.right.operator, "AND")

    def test_multiplication_binds_tighter_than_addition(self) -> None:
        statement = parse("SELECT 1 + 2 * 3 AS x FROM t")
        expression = statement.items[0].expression
        self.assertEqual(expression, BinaryOp("+", Literal(1), BinaryOp("*", Literal(2), Literal(3))))

    def test_special_predicates(self) -> None:
        self.assertIsInstance(where("a IS NOT NULL"), IsNull)
        self.assertTrue(where("a IS NOT NULL").negated)
        self.assertIsInstance(where("a NOT IN (1, 2)"), InList)
        self.assertIsInstance(where("a BETWEEN 1 AND 5"), Between)
        self.assertIsInstance(where("name LIKE 'A%'"), Like)
        self.assertIsInstance(where("NOT a = 1"), UnaryOp)

    def test_or_keeps_full_where_and_no_index_conditions(self) -> None:
        statement = parse("SELECT * FROM t WHERE a = 1 OR b = 2")
        self.assertEqual(statement.conditions, ())
        self.assertIsNotNone(statement.where)

    def test_mixed_where_keeps_index_condition_and_full_where(self) -> None:
        statement = parse("SELECT * FROM t WHERE a = 1 AND (b = 2 OR c = 3)")
        self.assertEqual(statement.conditions[0].column, "a")
        self.assertIsNotNone(statement.where)

    def test_full_select_clauses(self) -> None:
        statement = parse(
            "SELECT DISTINCT d.name AS dept, COUNT(*) n FROM emp e "
            "LEFT JOIN dept d ON e.dept_id = d.id WHERE e.salary > 1000 "
            "GROUP BY d.name HAVING COUNT(*) > 1 ORDER BY n DESC, dept LIMIT 5 OFFSET 2"
        )
        self.assertIsInstance(statement, SelectStatement)
        self.assertTrue(statement.distinct)
        self.assertEqual(statement.table_alias, "e")
        self.assertEqual(statement.joins[0].kind, "LEFT")
        self.assertEqual(statement.items[0].alias, "dept")
        self.assertEqual(statement.items[1].expression, FunctionCall("COUNT", (), star=True))
        self.assertEqual(statement.group_by, (ColumnRef("name", "d"),))
        self.assertTrue(statement.order_by[0].descending)
        self.assertEqual((statement.limit, statement.offset), (5, 2))
        self.assertEqual(statement.columns, ("dept", "n"))

    def test_qualified_star(self) -> None:
        statement = parse("SELECT e.* FROM emp e")
        self.assertEqual(statement.items[0].expression, Star("e"))

    def test_update_with_expression(self) -> None:
        statement = parse("UPDATE emp SET salary = salary + 1000 WHERE id = 1")
        self.assertIsInstance(statement, UpdateStatement)
        self.assertEqual(statement.assignments, ())
        self.assertEqual(statement.set_expressions[0][0], "salary")
        self.assertEqual(statement.conditions[0].value, 1)

    def test_update_with_literals_keeps_phase1_shape(self) -> None:
        statement = parse("UPDATE emp SET salary = 5, name = 'x'")
        self.assertEqual(statement.assignments, (("salary", 5), ("name", "x")))

    def test_negative_numbers(self) -> None:
        self.assertEqual(parse("INSERT INTO t VALUES (-5, -2.5)").values, ((-5, -2.5),))
        self.assertEqual(parse("SELECT * FROM t WHERE a > -5").conditions[0].value, -5)

    def test_count_distinct(self) -> None:
        call = parse("SELECT COUNT(DISTINCT dept) FROM t").items[0].expression
        self.assertTrue(call.distinct)

    def test_syntax_errors_have_positions(self) -> None:
        for sql in ("SELECT name FROM t WHERE", "SELECT name FROM t GROUP name", "SELECT FROM t",
                    "SELECT a FROM t LIMIT x", "SELECT a FROM t WHERE a NOT 5"):
            with self.assertRaises(SyntaxError, msg=sql) as raised:
                parse(sql)
            self.assertIsNotNone(raised.exception.position)


if __name__ == "__main__":
    unittest.main()
