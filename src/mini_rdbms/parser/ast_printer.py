"""Readable AST formatting for diagnostics and EXPLAIN output."""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from enum import Enum
from typing import Any

from .ast_nodes import (
    Between,
    BinaryOp,
    ColumnRef,
    FunctionCall,
    InList,
    IsNull,
    Like,
    Literal,
    Star,
    UnaryOp,
)


_OPTIONAL_FIELDS = {
    "items", "where", "distinct", "table_alias", "joins", "group_by", "having",
    "order_by", "limit", "offset", "set_expressions", "alias", "negated", "star",
    "table", "condition", "arguments", "if_exists", "if_not_exists", "analyze",
}


def format_ast(node: Any, indent: int = 0) -> str:
    """Format an AST dataclass as a compact, indented tree.

    Optional Phase 2 fields that are still empty (None, (), False) are left
    out, so a Phase 1 style query prints the same short tree as before.
    """
    prefix = " " * indent
    if is_dataclass(node):
        lines = [f"{prefix}{type(node).__name__}("]
        for field in fields(node):
            value = getattr(node, field.name)
            if field.name in _OPTIONAL_FIELDS and (value is None or value is False or value == ()):
                continue
            lines.append(f"{' ' * (indent + 2)}{field.name}=")
            lines.append(format_ast(value, indent + 4))
        lines.append(f"{prefix})")
        return "\n".join(lines)
    if isinstance(node, tuple):
        if not node:
            return f"{prefix}()"
        return "\n".join([f"{prefix}("] + [format_ast(item, indent + 2) for item in node] + [f"{prefix})"])
    if isinstance(node, list):
        return format_ast(tuple(node), indent)
    if isinstance(node, Enum):
        return f"{prefix}{node.value!r}"
    return f"{prefix}{node!r}"


def to_sql(expression: Any) -> str:
    """Turn an expression tree back into SQL text, e.g. for EXPLAIN."""
    if isinstance(expression, Literal):
        value = expression.value
        if value is None:
            return "NULL"
        if value is True or value is False:
            return "TRUE" if value else "FALSE"
        if isinstance(value, str):
            return "'" + value.replace("'", "''") + "'"
        return repr(value)
    if isinstance(expression, ColumnRef):
        return f"{expression.table}.{expression.name}" if expression.table else expression.name
    if isinstance(expression, Star):
        return f"{expression.table}.*" if expression.table else "*"
    if isinstance(expression, UnaryOp):
        if expression.operator == "NOT":
            return f"NOT {to_sql(expression.operand)}"
        return f"-{to_sql(expression.operand)}"
    if isinstance(expression, BinaryOp):
        return f"({to_sql(expression.left)} {expression.operator} {to_sql(expression.right)})"
    if isinstance(expression, IsNull):
        return f"{to_sql(expression.operand)} IS {'NOT ' if expression.negated else ''}NULL"
    if isinstance(expression, InList):
        items = ", ".join(to_sql(item) for item in expression.items)
        return f"{to_sql(expression.operand)} {'NOT ' if expression.negated else ''}IN ({items})"
    if isinstance(expression, Between):
        return (
            f"{to_sql(expression.operand)} {'NOT ' if expression.negated else ''}BETWEEN "
            f"{to_sql(expression.low)} AND {to_sql(expression.high)}"
        )
    if isinstance(expression, Like):
        return f"{to_sql(expression.operand)} {'NOT ' if expression.negated else ''}LIKE {to_sql(expression.pattern)}"
    if isinstance(expression, FunctionCall):
        if expression.star:
            return f"{expression.name}(*)"
        inside = ", ".join(to_sql(argument) for argument in expression.arguments)
        return f"{expression.name}({'DISTINCT ' if expression.distinct else ''}{inside})"
    return str(expression)


def display_name(expression: Any) -> str:
    """Default output column name: salary, COUNT(*), salary + 1000 ..."""
    if isinstance(expression, ColumnRef):
        return expression.name
    text = to_sql(expression)
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    return text
