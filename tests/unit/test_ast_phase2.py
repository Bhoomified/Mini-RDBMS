import unittest

from mini_rdbms.parser.ast_nodes import (
    BinaryOp,
    ColumnRef,
    Condition,
    FunctionCall,
    Literal,
    SelectStatement,
    Star,
    UpdateStatement,
    contains_aggregate,
    sargable_conditions,
    select_items_of,
    set_items_of,
    where_of,
)
from mini_rdbms.parser.ast_printer import format_ast, to_sql


class AstPhase2Test(unittest.TestCase):
    def test_phase1_conditions_become_an_and_expression(self) -> None:
        statement = SelectStatement("t", ("*",), (Condition("a", "=", 1), Condition("b", ">", 2)))
        self.assertEqual(to_sql(where_of(statement)), "((a = 1) AND (b > 2))")

    def test_phase1_columns_become_select_items(self) -> None:
        self.assertEqual(select_items_of(SelectStatement("t", ("*",)))[0].expression, Star())
        self.assertEqual(select_items_of(SelectStatement("t", ("a",)))[0].expression, ColumnRef("a"))

    def test_phase1_assignments_become_literals(self) -> None:
        statement = UpdateStatement("t", (("a", 5),))
        self.assertEqual(set_items_of(statement), (("a", Literal(5)),))

    def test_sargable_conditions_only_use_top_level_and(self) -> None:
        where = BinaryOp(
            "AND",
            BinaryOp(">=", Literal(18), ColumnRef("age", "s")),
            BinaryOp("OR", BinaryOp("=", ColumnRef("a"), Literal(1)), BinaryOp("=", ColumnRef("b"), Literal(2))),
        )
        self.assertEqual(sargable_conditions(where, {"s"}), (Condition("age", "<=", 18),))

    def test_contains_aggregate(self) -> None:
        self.assertTrue(contains_aggregate(BinaryOp("+", FunctionCall("SUM", (ColumnRef("x"),)), Literal(1))))
        self.assertFalse(contains_aggregate(FunctionCall("UPPER", (ColumnRef("x"),))))

    def test_format_ast_hides_empty_phase2_fields(self) -> None:
        text = format_ast(SelectStatement("t", ("*",)))
        self.assertIn("SelectStatement(", text)
        self.assertNotIn("group_by", text)


if __name__ == "__main__":
    unittest.main()
