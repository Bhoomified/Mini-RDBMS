import unittest

from mini_rdbms.common.types import ColumnSchema, DataType, TableSchema
from mini_rdbms.parser.ast_nodes import (
    Between,
    BinaryOp,
    ColumnRef,
    FunctionCall,
    InList,
    IsNull,
    Like,
    Literal,
    UnaryOp,
)
from mini_rdbms.parser.scope import Scope
from mini_rdbms.query.evaluator import Evaluator, sql_round

C = ColumnRef
L = Literal


def evaluator() -> Evaluator:
    scope = Scope()
    scope.add("e", TableSchema("employees", (
        ColumnSchema("name", DataType.TEXT),
        ColumnSchema("salary", DataType.INT),
        ColumnSchema("bonus", DataType.INT),
    )))
    return Evaluator(scope)


ROW = {"e.name": "Asha", "e.salary": 85000, "e.bonus": None}


class EvaluatorTest(unittest.TestCase):
    def run_expression(self, expression):
        return evaluator().evaluate(expression, ROW)

    def test_arithmetic_and_qualified_names(self) -> None:
        self.assertEqual(self.run_expression(BinaryOp("+", C("salary", "e"), L(1000))), 86000)
        self.assertEqual(self.run_expression(BinaryOp("/", L(7), L(2))), 3.5)
        self.assertEqual(self.run_expression(BinaryOp("%", L(7), L(2))), 1)
        self.assertIsNone(self.run_expression(BinaryOp("/", L(1), L(0))))

    def test_null_comparison_is_unknown(self) -> None:
        self.assertIsNone(self.run_expression(BinaryOp(">", C("bonus"), L(0))))
        self.assertIsNone(self.run_expression(BinaryOp("=", C("bonus"), L(None))))
        self.assertTrue(self.run_expression(IsNull(C("bonus"))))
        self.assertFalse(self.run_expression(IsNull(C("bonus"), negated=True)))

    def test_three_valued_and_or_not(self) -> None:
        unknown = BinaryOp(">", C("bonus"), L(0))
        self.assertFalse(self.run_expression(BinaryOp("AND", unknown, L(False))))
        self.assertTrue(self.run_expression(BinaryOp("OR", unknown, L(True))))
        self.assertIsNone(self.run_expression(BinaryOp("OR", unknown, L(False))))
        self.assertIsNone(self.run_expression(UnaryOp("NOT", unknown)))

    def test_in_between_like(self) -> None:
        self.assertTrue(self.run_expression(InList(C("name"), (L("Ravi"), L("Asha")))))
        self.assertIsNone(self.run_expression(InList(C("name"), (L("Ravi"), L(None)))))
        self.assertIsNone(self.run_expression(InList(C("name"), (L("Ravi"), L(None)), negated=True)))
        self.assertTrue(self.run_expression(Between(C("salary"), L(80000), L(90000))))
        self.assertTrue(self.run_expression(Like(C("name"), L("A%"))))
        self.assertTrue(self.run_expression(Like(C("name"), L("_sh_"))))
        self.assertFalse(self.run_expression(Like(C("name"), L("a%"))))  # case-sensitive

    def test_scalar_functions(self) -> None:
        self.assertEqual(self.run_expression(FunctionCall("UPPER", (C("name"),))), "ASHA")
        self.assertEqual(self.run_expression(FunctionCall("LENGTH", (C("name"),))), 4)
        self.assertEqual(self.run_expression(FunctionCall("COALESCE", (C("bonus"), L(0)))), 0)
        self.assertEqual(sql_round(2.5), 3)
        self.assertEqual(sql_round(-2.5), -3)
        self.assertEqual(sql_round(3.14159, 2), 3.14)

    def test_aggregate_value_comes_from_group(self) -> None:
        total = FunctionCall("SUM", (C("salary"),))
        self.assertEqual(evaluator().evaluate(total, ROW, {total: 160000}), 160000)


if __name__ == "__main__":
    unittest.main()
