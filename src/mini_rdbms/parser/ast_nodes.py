"""AST nodes produced by the recursive-descent SQL parser.

Phase 1 nodes (Condition, the statements) keep their original fields, so
older code keeps working. Phase 2 adds expression nodes and new optional
fields with defaults; the helper functions at the end convert the Phase 1
shape into the Phase 2 shape when a later stage needs it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Union

from mini_rdbms.common.types import DataType, Value


# --------------------------------------------------------------------------
# Phase 1 nodes
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Condition:
    """One comparison in a WHERE clause (column operator literal)."""

    column: str
    operator: str
    value: Value


@dataclass(frozen=True)
class ColumnDefinition:
    """A column declaration in CREATE TABLE."""

    name: str
    data_type: DataType
    nullable: bool = True
    primary_key: bool = False


# --------------------------------------------------------------------------
# Phase 2 expression nodes
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Literal:
    """A constant such as 42, 4.5, 'AI', TRUE or NULL (None)."""

    value: Value


@dataclass(frozen=True)
class ColumnRef:
    """A column name, optionally qualified: salary or e.salary."""

    name: str
    table: str | None = None


@dataclass(frozen=True)
class Star:
    """The * in SELECT * or SELECT e.*."""

    table: str | None = None


@dataclass(frozen=True)
class UnaryOp:
    """NOT x or -x."""

    operator: str
    operand: "Expression"


@dataclass(frozen=True)
class BinaryOp:
    """left operator right, for OR AND = != <> < <= > >= + - * / %."""

    operator: str
    left: "Expression"
    right: "Expression"


@dataclass(frozen=True)
class IsNull:
    """x IS NULL or x IS NOT NULL."""

    operand: "Expression"
    negated: bool = False


@dataclass(frozen=True)
class InList:
    """x IN (a, b, c) or x NOT IN (...)."""

    operand: "Expression"
    items: tuple["Expression", ...]
    negated: bool = False


@dataclass(frozen=True)
class Between:
    """x BETWEEN low AND high (both ends included)."""

    operand: "Expression"
    low: "Expression"
    high: "Expression"
    negated: bool = False


@dataclass(frozen=True)
class Like:
    """x LIKE 'A%' where % is any text and _ is one character."""

    operand: "Expression"
    pattern: "Expression"
    negated: bool = False


@dataclass(frozen=True)
class FunctionCall:
    """COUNT(*), COUNT(DISTINCT x), SUM(x), UPPER(name), ROUND(x, 2) ..."""

    name: str
    arguments: tuple["Expression", ...] = ()
    distinct: bool = False
    star: bool = False


Expression = Union[
    Literal, ColumnRef, Star, UnaryOp, BinaryOp, IsNull, InList, Between, Like, FunctionCall
]

AGGREGATE_FUNCTIONS = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX"})
SCALAR_FUNCTIONS = frozenset({"UPPER", "LOWER", "LENGTH", "ABS", "ROUND", "COALESCE"})
COMPARISON_OPERATORS = frozenset({"=", "!=", "<>", "<", "<=", ">", ">="})
ARITHMETIC_OPERATORS = frozenset({"+", "-", "*", "/", "%"})


@dataclass(frozen=True)
class SelectItem:
    """One entry of the SELECT list: an expression and an optional AS name."""

    expression: Expression
    alias: str | None = None


@dataclass(frozen=True)
class TableRef:
    """A table in FROM or JOIN with an optional alias: employees e."""

    name: str
    alias: str | None = None

    @property
    def label(self) -> str:
        """The name other clauses use to refer to this table."""
        return self.alias or self.name


@dataclass(frozen=True)
class JoinClause:
    """INNER / LEFT / CROSS JOIN table ON condition."""

    kind: str
    table: TableRef
    condition: Expression | None = None


@dataclass(frozen=True)
class OrderItem:
    """One ORDER BY key."""

    expression: Expression
    descending: bool = False


# --------------------------------------------------------------------------
# Statements (Phase 1 fields first, Phase 2 fields have defaults)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CreateTableStatement:
    """CREATE TABLE statement."""

    table: str
    columns: tuple[ColumnDefinition, ...]
    if_not_exists: bool = False


@dataclass(frozen=True)
class CreateIndexStatement:
    """CREATE INDEX statement."""

    name: str
    table: str
    column: str
    index_type: str = "HASH"


@dataclass(frozen=True)
class InsertStatement:
    """INSERT INTO statement with one or more value tuples."""

    table: str
    columns: tuple[str, ...] | None
    values: tuple[tuple[Value, ...], ...]


@dataclass(frozen=True)
class SelectStatement:
    """SELECT statement.

    Phase 1 fields: table, columns (output names) and conditions (simple
    "column op literal" tests the planner can answer with an index).
    Phase 2 fields hold the full query; empty values mean "not used".
    """

    table: str
    columns: tuple[str, ...]
    conditions: tuple[Condition, ...] = ()
    items: tuple[SelectItem, ...] = ()
    where: Expression | None = None
    distinct: bool = False
    table_alias: str | None = None
    joins: tuple[JoinClause, ...] = ()
    group_by: tuple[Expression, ...] = ()
    having: Expression | None = None
    order_by: tuple[OrderItem, ...] = ()
    limit: int | None = None
    offset: int | None = None


@dataclass(frozen=True)
class UpdateStatement:
    """UPDATE statement.

    assignments keeps the Phase 1 shape (column, literal). set_expressions
    holds Phase 2 assignments such as salary = salary + 1000.
    """

    table: str
    assignments: tuple[tuple[str, Value], ...]
    conditions: tuple[Condition, ...] = ()
    set_expressions: tuple[tuple[str, Expression], ...] = ()
    where: Expression | None = None


@dataclass(frozen=True)
class DeleteStatement:
    """DELETE FROM statement."""

    table: str
    conditions: tuple[Condition, ...] = ()
    where: Expression | None = None


@dataclass(frozen=True)
class DropStatement:
    """DROP TABLE [IF EXISTS] name or DROP INDEX [IF EXISTS] name."""

    kind: str
    name: str
    if_exists: bool = False


@dataclass(frozen=True)
class TransactionStatement:
    """BEGIN, COMMIT, or ROLLBACK statement."""

    action: str


@dataclass(frozen=True)
class CatalogStatement:
    action: str
    table: str | None = None
    column: ColumnDefinition | None = None


Statement = Union[
    CatalogStatement,
    CreateTableStatement,
    CreateIndexStatement,
    InsertStatement,
    SelectStatement,
    UpdateStatement,
    DeleteStatement,
    DropStatement,
    TransactionStatement,
]


@dataclass(frozen=True)
class ExplainStatement:
    """EXPLAIN wrapper around a supported statement."""

    statement: Statement
    analyze: bool = False


# --------------------------------------------------------------------------
# Helpers used by the semantic checker, planner and query engine
# --------------------------------------------------------------------------


def condition_to_expression(condition: Condition) -> Expression:
    """Turn a Phase 1 Condition into the equivalent Phase 2 expression."""
    return BinaryOp(condition.operator, ColumnRef(condition.column), Literal(condition.value))


def where_of(statement) -> Expression | None:
    """Full WHERE expression of a SELECT/UPDATE/DELETE (either phase's shape)."""
    if statement.where is not None:
        return statement.where
    expression = None
    for condition in statement.conditions:
        part = condition_to_expression(condition)
        expression = part if expression is None else BinaryOp("AND", expression, part)
    return expression


def select_items_of(statement: SelectStatement) -> tuple[SelectItem, ...]:
    """SELECT list as SelectItems, also for statements built the Phase 1 way."""
    if statement.items:
        return statement.items
    if statement.columns == ("*",):
        return (SelectItem(Star()),)
    return tuple(SelectItem(ColumnRef(name)) for name in statement.columns)


def set_items_of(statement: UpdateStatement) -> tuple[tuple[str, Expression], ...]:
    """SET list as (column, expression) pairs for either phase's shape."""
    if statement.set_expressions:
        return statement.set_expressions
    return tuple((name, Literal(value)) for name, value in statement.assignments)


def children(expression) -> tuple:
    """Direct sub-expressions of a node (used to walk the tree)."""
    if isinstance(expression, (UnaryOp, IsNull)):
        return (expression.operand,)
    if isinstance(expression, BinaryOp):
        return (expression.left, expression.right)
    if isinstance(expression, InList):
        return (expression.operand, *expression.items)
    if isinstance(expression, Between):
        return (expression.operand, expression.low, expression.high)
    if isinstance(expression, Like):
        return (expression.operand, expression.pattern)
    if isinstance(expression, FunctionCall):
        return expression.arguments
    return ()


def walk(expression) -> Iterator:
    """Yield a node and every node below it (depth first)."""
    yield expression
    for child in children(expression):
        yield from walk(child)


def is_aggregate(expression) -> bool:
    return isinstance(expression, FunctionCall) and expression.name in AGGREGATE_FUNCTIONS


def contains_aggregate(expression) -> bool:
    return expression is not None and any(is_aggregate(node) for node in walk(expression))


def conjuncts(expression) -> list:
    """Split a AND b AND c into [a, b, c]."""
    if expression is None:
        return []
    if isinstance(expression, BinaryOp) and expression.operator == "AND":
        return conjuncts(expression.left) + conjuncts(expression.right)
    return [expression]


_FLIPPED = {"=": "=", "!=": "!=", "<>": "<>", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


def sargable_conditions(expression, labels: set[str]) -> tuple[Condition, ...]:
    """Pick the AND-ed "column op literal" tests an index can answer.

    Only top-level conjuncts are used: if c1 AND c2 must be true, every row
    matching it also matches c1, so an index on c1 gives a safe candidate set.
    The full WHERE expression is still checked on every candidate row.
    """
    found = []
    for part in conjuncts(expression):
        if not isinstance(part, BinaryOp) or part.operator not in COMPARISON_OPERATORS:
            continue
        left, right, operator = part.left, part.right, part.operator
        if isinstance(left, Literal) and isinstance(right, ColumnRef):
            left, right, operator = right, left, _FLIPPED[operator]
        if not (isinstance(left, ColumnRef) and isinstance(right, Literal)):
            continue
        if right.value is None or (left.table is not None and left.table not in labels):
            continue
        found.append(Condition(left.name, operator, right.value))
    return tuple(found)
