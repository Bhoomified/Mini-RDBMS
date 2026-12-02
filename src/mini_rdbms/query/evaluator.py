"""Evaluate expression trees against one row, with SQL three-valued logic.

A row is a dictionary keyed by "label.column", for example
    {"e.name": "Asha", "e.salary": 85000, "d.name": "AI"}
NULL is Python None. Logic results are True, False or None (UNKNOWN):
    NULL = 5          -> None      (unknown, not False)
    None AND False    -> False     (False wins in AND)
    None OR True      -> True      (True wins in OR)
WHERE, ON and HAVING keep a row only when the result is exactly True.
"""

from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal

from mini_rdbms.common.errors import SemanticError
from mini_rdbms.common.types import Value
from mini_rdbms.parser.ast_nodes import (
    AGGREGATE_FUNCTIONS,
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


def is_true(value: Value) -> bool:
    """Filters keep a row only for TRUE; FALSE and UNKNOWN (None) drop it."""
    return value is True


def logical_not(value: Value) -> Value:
    return None if value is None else not value


def logical_and(left: Value, right: Value) -> Value:
    if left is False or right is False:
        return False
    if left is None or right is None:
        return None
    return True


def logical_or(left: Value, right: Value) -> Value:
    if left is True or right is True:
        return True
    if left is None or right is None:
        return None
    return False


_COMPARE = {
    "=": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<>": lambda a, b: a != b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
}


def compare(operator: str, left: Value, right: Value) -> Value:
    """Comparison where any NULL operand gives UNKNOWN (None)."""
    if left is None or right is None:
        return None
    return _COMPARE[operator](left, right)


def arithmetic(operator: str, left: Value, right: Value) -> Value:
    """+ - * / % with NULL propagation; division or modulo by zero gives NULL."""
    if left is None or right is None:
        return None
    if operator == "+":
        return left + right
    if operator == "-":
        return left - right
    if operator == "*":
        return left * right
    if operator == "/":
        return None if right == 0 else left / right
    if operator == "%":
        if right == 0:
            return None
        result = math.fmod(left, right)  # the sign follows the left side, as in SQL
        return int(result) if isinstance(left, int) and isinstance(right, int) else result
    raise SemanticError(f"unsupported operator {operator}")


def like_to_regex(pattern: str) -> re.Pattern:
    """'A%' -> ^A.*$ ; '_b%' -> ^.b.*$ (other characters match themselves)."""
    parts = []
    for character in pattern:
        if character == "%":
            parts.append(".*")
        elif character == "_":
            parts.append(".")
        else:
            parts.append(re.escape(character))
    return re.compile("".join(parts), re.DOTALL)


def sql_round(value: Value, digits: Value = None) -> Value:
    """ROUND(x) -> INT, ROUND(x, n) -> FLOAT; halves round away from zero."""
    if value is None:
        return None
    if digits is None:
        return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    quantum = Decimal(1).scaleb(-int(digits))
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


class Evaluator:
    """Compute the value of an expression for one row."""

    def __init__(self, scope: Scope) -> None:
        self.scope = scope
        self._patterns: dict[str, re.Pattern] = {}

    def evaluate(self, expression, row: dict, aggregates: dict | None = None) -> Value:
        """Return the value of expression for row.

        aggregates maps an aggregate FunctionCall node to its value for the
        current group; the GROUP BY operator fills it in.
        """
        if isinstance(expression, Literal):
            return expression.value
        if isinstance(expression, ColumnRef):
            return row[self.scope.key(expression)]
        if isinstance(expression, UnaryOp):
            value = self.evaluate(expression.operand, row, aggregates)
            if expression.operator == "NOT":
                return logical_not(value)
            return None if value is None else -value
        if isinstance(expression, BinaryOp):
            return self._binary(expression, row, aggregates)
        if isinstance(expression, IsNull):
            result = self.evaluate(expression.operand, row, aggregates) is None
            return not result if expression.negated else result
        if isinstance(expression, InList):
            return self._in_list(expression, row, aggregates)
        if isinstance(expression, Between):
            value = self.evaluate(expression.operand, row, aggregates)
            low = self.evaluate(expression.low, row, aggregates)
            high = self.evaluate(expression.high, row, aggregates)
            result = logical_and(compare(">=", value, low), compare("<=", value, high))
            return logical_not(result) if expression.negated else result
        if isinstance(expression, Like):
            value = self.evaluate(expression.operand, row, aggregates)
            pattern = self.evaluate(expression.pattern, row, aggregates)
            if value is None or pattern is None:
                return None
            regex = self._patterns.get(pattern)
            if regex is None:
                regex = self._patterns[pattern] = like_to_regex(pattern)
            result = regex.fullmatch(value) is not None
            return not result if expression.negated else result
        if isinstance(expression, FunctionCall):
            return self._function(expression, row, aggregates)
        raise SemanticError(f"cannot evaluate {type(expression).__name__}")

    def _binary(self, expression: BinaryOp, row: dict, aggregates) -> Value:
        operator = expression.operator
        left = self.evaluate(expression.left, row, aggregates)
        if operator == "AND":
            if left is False:
                return False  # short circuit: the right side cannot change the answer
            return logical_and(left, self.evaluate(expression.right, row, aggregates))
        if operator == "OR":
            if left is True:
                return True
            return logical_or(left, self.evaluate(expression.right, row, aggregates))
        right = self.evaluate(expression.right, row, aggregates)
        if operator in _COMPARE:
            return compare(operator, left, right)
        return arithmetic(operator, left, right)

    def _in_list(self, expression: InList, row: dict, aggregates) -> Value:
        value = self.evaluate(expression.operand, row, aggregates)
        if value is None:
            return None
        saw_null = False
        result: Value = False
        for item in expression.items:
            candidate = self.evaluate(item, row, aggregates)
            if candidate is None:
                saw_null = True
            elif candidate == value:
                result = True
                break
        if result is False and saw_null:
            result = None  # 5 IN (1, NULL) is unknown: the NULL might have been 5
        return logical_not(result) if expression.negated else result

    def _function(self, call: FunctionCall, row: dict, aggregates) -> Value:
        if call.name in AGGREGATE_FUNCTIONS:
            if aggregates is None or call not in aggregates:
                raise SemanticError(f"aggregate {call.name} is only allowed with grouped rows")
            return aggregates[call]
        values = [self.evaluate(argument, row, aggregates) for argument in call.arguments]
        name = call.name
        if name == "COALESCE":
            return next((value for value in values if value is not None), None)
        first = values[0] if values else None
        if name == "ROUND":
            return sql_round(first, values[1] if len(values) > 1 else None)
        if first is None:
            return None
        if name == "UPPER":
            return first.upper()
        if name == "LOWER":
            return first.lower()
        if name == "LENGTH":
            return len(first)
        if name == "ABS":
            return abs(first)
        raise SemanticError(f"unknown function {name}")
