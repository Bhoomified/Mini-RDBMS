"""Name scope of one query: which table labels and columns are visible.

FROM employees e JOIN departments d ... creates the scope
    e -> employees schema,  d -> departments schema
and lets the checker and the query engine answer "what does name mean?".
"""

from __future__ import annotations

from mini_rdbms.common.errors import SemanticError
from mini_rdbms.common.types import ColumnSchema, TableSchema

from .ast_nodes import ColumnRef


class Scope:
    """Map table labels (alias or table name) to schemas and resolve columns."""

    def __init__(self) -> None:
        self.tables: dict[str, TableSchema] = {}
        self._keys: dict[ColumnRef, str] = {}

    def add(self, label: str, schema: TableSchema) -> None:
        if label in self.tables:
            raise SemanticError(
                f"table name {label!r} is used twice in FROM/JOIN; give one an alias"
            )
        self.tables[label] = schema

    def resolve(self, reference: ColumnRef) -> tuple[str, ColumnSchema]:
        """Return (label, column) for a column reference or raise SemanticError."""
        if reference.table is not None:
            schema = self.tables.get(reference.table)
            if schema is None:
                raise SemanticError(f"unknown table or alias {reference.table!r}")
            column = schema.get_column(reference.name)
            if column is None:
                raise SemanticError(
                    f"unknown column {reference.name!r}", context=f"table {reference.table!r}"
                )
            return reference.table, column
        matches = [
            (label, schema.get_column(reference.name))
            for label, schema in self.tables.items()
            if schema.has_column(reference.name)
        ]
        if not matches:
            tables = ", ".join(repr(label) for label in self.tables)
            raise SemanticError(f"unknown column {reference.name!r}", context=f"table {tables}")
        if len(matches) > 1:
            options = " or ".join(f"{label}.{reference.name}" for label, _column in matches)
            raise SemanticError(f"column {reference.name!r} is ambiguous; write {options}")
        return matches[0]

    def key(self, reference: ColumnRef) -> str:
        """The row-dictionary key "label.column" for a reference (cached)."""
        key = self._keys.get(reference)
        if key is None:
            label, column = self.resolve(reference)
            key = f"{label}.{column.name}"
            self._keys[reference] = key
        return key

    def columns(self, label: str | None = None) -> list[tuple[str, ColumnSchema]]:
        """Columns that * (or label.*) expands to, in table order."""
        if label is not None:
            if label not in self.tables:
                raise SemanticError(f"unknown table or alias {label!r}")
            return [(label, column) for column in self.tables[label].columns]
        return [
            (table_label, column)
            for table_label, schema in self.tables.items()
            for column in schema.columns
        ]
