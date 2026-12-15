"""In-memory catalog interface used by semantic analysis and execution."""

from __future__ import annotations

from mini_rdbms.common.types import IndexSchema, TableSchema


class Catalog:
    """Track table and index definitions for the current database."""

    def __init__(self) -> None:
        self._tables: dict[str, TableSchema] = {}
        self._indexes: dict[str, IndexSchema] = {}

    def get_table(self, name: str) -> TableSchema | None:
        return self._tables.get(name)

    def get_index(self, name: str) -> IndexSchema | None:
        return self._indexes.get(name)

    def list_tables(self) -> tuple[TableSchema, ...]:
        return tuple(self._tables.values())

    def list_indexes(self) -> tuple[IndexSchema, ...]:
        return tuple(self._indexes.values())

    def create_table(self, schema: TableSchema) -> None:
        if schema.name in self._tables:
            raise ValueError(f"table {schema.name!r} already exists")
        self._tables[schema.name] = schema

    def replace_schema(self, schema):
        self._tables[schema.name] = schema

    def create_index(self, index: IndexSchema) -> None:
        if index.name in self._indexes:
            raise ValueError(f"index {index.name!r} already exists")
        self._indexes[index.name] = index

    def drop_table(self, name: str) -> tuple[IndexSchema, ...]:
        """Remove a table and its indexes; return the removed indexes."""
        self._tables.pop(name)
        removed = tuple(index for index in self._indexes.values() if index.table_name == name)
        for index in removed:
            del self._indexes[index.name]
        return removed

    def drop_index(self, name: str) -> IndexSchema:
        return self._indexes.pop(name)

    def indexes(self) -> tuple[IndexSchema, ...]:
        return tuple(self._indexes.values())
