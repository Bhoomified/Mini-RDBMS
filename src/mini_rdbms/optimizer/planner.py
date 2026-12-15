"""Simple rule-based access-path planner."""

from __future__ import annotations

from mini_rdbms.parser.ast_nodes import Condition, SelectStatement

from .query_plan import AccessPath, QueryPlan


class Planner:
    """Choose an available index for a single-table WHERE predicate."""

    def __init__(self, catalog, storage=None, index_manager=None) -> None:
        self.catalog = catalog
        self.storage = storage
        self.index_manager = index_manager

    def plan(self, statement: SelectStatement) -> QueryPlan:
        indexes = [index for index in self.catalog.list_indexes() if index.table_name == statement.table]
        count = self.storage.row_count(statement.table) if self.storage else None
        choices = []
        for condition in statement.conditions:
            if condition.value is None:
                continue
            for index in indexes:
                if index.column_name != condition.column:
                    continue
                if condition.operator == "=":
                    hashed = index.index_type == "HASH"
                    path = AccessPath.HASH_LOOKUP if hashed else AccessPath.BTREE_LOOKUP
                    priority = 0 if hashed else 1
                    reason = f"{index.index_type} supports equality on {condition.column}"
                elif index.index_type == "BTREE" and condition.operator in {"<", "<=", ">", ">="}:
                    path, priority = AccessPath.BTREE_RANGE, 2
                    reason = f"ordered keys support {condition.column} {condition.operator}"
                else:
                    continue
                estimate = None
                if count is not None:
                    estimate = (count + 2) // 3 if priority == 2 else (count + 9) // 10
                    if (
                        priority < 2
                        and self.catalog.get_table(statement.table)
                        .get_column(condition.column)
                        .primary_key
                    ):
                        estimate = min(count, 1)
                choices.append(
                    (priority, QueryPlan(path, statement.table, index.name, reason, condition, estimate))
                )
        if choices:
            return min(choices, key=lambda pair: pair[0])[1]
        return QueryPlan(
            AccessPath.FULL_SCAN,
            statement.table,
            None,
            "no applicable index for the predicate",
            None,
            count,
        )
