"""Query engine: runs a SELECT through a pipeline of relational operators.

The logical order of a SELECT is not the order it is written in:

    1 FROM / JOIN   collect rows (index candidates when the planner can)
    2 WHERE         keep rows where the condition is TRUE
    3 GROUP BY      make groups and compute aggregates
    4 HAVING        keep groups where the condition is TRUE
    5 SELECT        compute output columns (and ORDER BY keys)
    6 ORDER BY      sort
    7 DISTINCT      drop repeated output rows
    8 LIMIT/OFFSET  cut the list

Every step is recorded in `steps` so EXPLAIN and the web trace can show it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from mini_rdbms.common.errors import SemanticError
from mini_rdbms.optimizer.executor import Executor
from mini_rdbms.optimizer.planner import Planner
from mini_rdbms.parser.ast_nodes import (
    BinaryOp,
    ColumnRef,
    Literal,
    SelectStatement,
    Star,
    TableRef,
    conjuncts,
    contains_aggregate,
    is_aggregate,
    select_items_of,
    walk,
    where_of,
)
from mini_rdbms.parser.ast_printer import display_name, to_sql
from mini_rdbms.parser.scope import Scope

from .evaluator import Evaluator, is_true
from .operators import (
    compute_aggregate,
    distinct_rows,
    group_rows,
    hash_join,
    nested_loop_join,
    null_row,
    sort_rows,
)


def sql_text(expression) -> str:
    """SQL text of an expression without the outermost brackets (for messages)."""
    text = to_sql(expression)
    return text[1:-1] if text.startswith("(") and text.endswith(")") else text


@dataclass
class PipelineStep:
    """One operator in the pipeline and how many rows it produced."""

    operator: str
    detail: str
    rows: int | None = None
    right_rows: int | None = None

    def __str__(self) -> str:
        suffix = "" if self.rows is None else f" -> {self.rows} row(s)"
        return f"{self.operator}: {self.detail}{suffix}"


@dataclass
class QueryResult:
    rows: list[dict]
    columns: list[str]
    steps: list[PipelineStep] = field(default_factory=list)


def is_grouped(statement: SelectStatement) -> bool:
    """A query is grouped when it has GROUP BY or uses an aggregate anywhere."""
    if statement.group_by:
        return True
    expressions = [item.expression for item in select_items_of(statement)]
    expressions += [item.expression for item in statement.order_by]
    if statement.having is not None:
        expressions.append(statement.having)
    return any(contains_aggregate(expression) for expression in expressions)


def build_scope(catalog, statement: SelectStatement) -> Scope:
    """Scope with the FROM table and every JOIN table."""
    scope = Scope()
    for reference in [TableRef(statement.table, statement.table_alias)] + [j.table for j in statement.joins]:
        schema = catalog.get_table(reference.name)
        if schema is None:
            raise SemanticError(f"unknown table {reference.name!r}", context="table")
        scope.add(reference.label, schema)
    return scope


class QueryEngine:
    """Execute a validated SelectStatement over the shared database parts."""

    def __init__(self, catalog, storage, indexes) -> None:
        self.catalog = catalog
        self.storage = storage
        self.indexes = indexes

    # ------------------------------------------------------------------ run
    def run(self, statement: SelectStatement) -> QueryResult:
        scope = build_scope(self.catalog, statement)
        evaluator = Evaluator(scope)
        steps: list[PipelineStep] = []

        rows = self._scan_base(statement, steps)
        for join in statement.joins:
            rows = self._join(rows, join, scope, evaluator, steps)

        where = where_of(statement)
        if where is not None:
            rows = [row for row in rows if is_true(evaluator.evaluate(where, row))]
            steps.append(PipelineStep("FILTER", f"WHERE {sql_text(where)}", len(rows)))

        contexts = self._group(statement, rows, scope, evaluator, steps)
        output, columns = self._project(statement, contexts, scope, evaluator, steps)
        return QueryResult(output, columns, steps)

    # ------------------------------------------------------------------ EXPLAIN
    def describe(self, statement: SelectStatement) -> list[str]:
        """The pipeline EXPLAIN prints. Nothing is executed or changed."""
        scope = build_scope(self.catalog, statement)
        label = statement.table_alias or statement.table
        access = SelectStatement(statement.table, ("*",), statement.conditions)
        plan = Planner(self.catalog, self.storage, self.indexes).plan(access)
        index = f" using {plan.index_name}" if plan.index_name else ""
        named = statement.table if label == statement.table else f"{statement.table} AS {label}"
        lines = [f"SCAN {named}: {plan.access_path.value}{index}"]
        for join in statement.joins:
            keys = self._equi_join_keys(join.condition, join.table.label, scope)
            if keys is not None:
                how = (
                    f"HASH JOIN (ON has the equality {to_sql(keys[0])} = {to_sql(keys[1])}: "
                    f"build a hash table on {join.table.label}, probe it once per row)"
                )
            else:
                how = "NESTED LOOP JOIN (no equality between the two sides: compare every pair)"
            lines.append(f"{join.kind} JOIN {join.table.name} AS {join.table.label}: {how}")
        where = where_of(statement)
        if where is not None:
            lines.append(f"FILTER: keep rows where {sql_text(where)} is TRUE")
        if is_grouped(statement):
            keys = ", ".join(sql_text(expression) for expression in statement.group_by) or "(whole table)"
            lines.append(f"GROUP BY {keys}: hash grouping, then compute the aggregates")
            if statement.having is not None:
                lines.append(f"HAVING: keep groups where {sql_text(statement.having)} is TRUE")
        lines.append("PROJECT: " + ", ".join(
            sql_text(item.expression) + (f" AS {item.alias}" if item.alias else "")
            for item in select_items_of(statement)
        ))
        if statement.order_by:
            lines.append("SORT: ORDER BY " + ", ".join(
                sql_text(item.expression) + (" DESC" if item.descending else "")
                for item in statement.order_by
            ))
        if statement.distinct:
            lines.append("DISTINCT: remove repeated rows")
        if statement.limit is not None or statement.offset is not None:
            lines.append(f"LIMIT {statement.limit} OFFSET {statement.offset or 0}")
        return [f"{number}. {line}" for number, line in enumerate(lines, start=1)]

    # ----------------------------------------------------------- 1 FROM
    def _scan_base(self, statement: SelectStatement, steps) -> list[dict]:
        label = statement.table_alias or statement.table
        access = SelectStatement(statement.table, ("*",), statement.conditions)
        plan = Planner(self.catalog, self.storage, self.indexes).plan(access)
        self.plan = plan
        candidates = Executor(self.storage, self.indexes).candidate_ids(access, plan)
        if candidates is None:
            records = self.storage.scan(statement.table)
            how = "FULL_SCAN"
        else:
            records = (
                (record_id, self.storage.fetch(statement.table, record_id))
                for record_id in sorted(candidates)
            )
            how = f"{plan.access_path.value} via {plan.index_name}"
        rows = [
            {f"{label}.{column}": value for column, value in row.items()}
            for _record_id, row in records
            if row is not None
        ]
        named = statement.table if label == statement.table else f"{statement.table} AS {label}"
        steps.append(PipelineStep("SCAN", f"{named} ({how})", len(rows)))
        return rows

    # ----------------------------------------------------------- JOIN
    def _join(self, left_rows, join, scope: Scope, evaluator: Evaluator, steps) -> list[dict]:
        label = join.table.label
        right_rows = [
            {f"{label}.{column}": value for column, value in row.items()}
            for _record_id, row in self.storage.scan(join.table.name)
        ]
        right_nulls = null_row(scope.columns(label))
        left_join = join.kind == "LEFT"
        key_pair = self._equi_join_keys(join.condition, label, scope)
        if key_pair is not None:
            left_key, right_key = key_pair
            rows = hash_join(
                left_rows, right_rows, left_key, right_key, join.condition, evaluator, left_join, right_nulls
            )
            how = f"HASH JOIN on {to_sql(left_key)} = {to_sql(right_key)} (built {len(right_rows)}-row hash table)"
        else:
            rows = nested_loop_join(left_rows, right_rows, join.condition, evaluator, left_join, right_nulls)
            on = "no condition" if join.condition is None else f"ON {display_name(join.condition)}"
            how = f"NESTED LOOP JOIN, {on} ({len(left_rows)} x {len(right_rows)} comparisons)"
        steps.append(PipelineStep(f"{join.kind} JOIN", f"{join.table.name} AS {label}: {how}", len(rows), len(right_rows)))
        return rows

    @staticmethod
    def _equi_join_keys(condition, new_label: str, scope: Scope):
        """Find "old_side = new_side" inside ON; return (left_key, right_key)."""
        def labels(expression) -> set:
            return {
                scope.resolve(node)[0] for node in walk(expression) if isinstance(node, ColumnRef)
            }

        for part in conjuncts(condition):
            if not (isinstance(part, BinaryOp) and part.operator == "="):
                continue
            left, right = labels(part.left), labels(part.right)
            if left and right and new_label not in left and right == {new_label}:
                return part.left, part.right
            if left and right and new_label not in right and left == {new_label}:
                return part.right, part.left
        return None

    # ----------------------------------------------------------- 3 GROUP BY + 4 HAVING
    def _group(self, statement, rows, scope: Scope, evaluator: Evaluator, steps):
        """Return a list of (row, aggregates) contexts for the SELECT step."""
        if not is_grouped(statement):
            return [(row, None) for row in rows]
        calls = []
        sources = [item.expression for item in select_items_of(statement)]
        sources += [item.expression for item in statement.order_by]
        if statement.having is not None:
            sources.append(statement.having)
        for expression in sources:
            for node in walk(expression):
                if is_aggregate(node) and node not in calls:
                    calls.append(node)
        groups = group_rows(rows, statement.group_by, evaluator)
        if not statement.group_by and not groups:
            groups = {(): []}  # SELECT COUNT(*) FROM empty_table still returns one row
        contexts = []
        for members in groups.values():
            representative = members[0] if members else null_row(scope.columns())
            aggregates = {call: compute_aggregate(call, members, evaluator) for call in calls}
            contexts.append((representative, aggregates))
        keys = ", ".join(sql_text(expression) for expression in statement.group_by) or "(whole table)"
        names = ", ".join(to_sql(call) for call in calls) or "none"
        steps.append(PipelineStep("GROUP BY", f"{keys}; hash grouping; aggregates: {names}", len(contexts)))
        if statement.having is not None:
            contexts = [
                (row, aggregates) for row, aggregates in contexts
                if is_true(evaluator.evaluate(statement.having, row, aggregates))
            ]
            steps.append(PipelineStep("HAVING", sql_text(statement.having), len(contexts)))
        return contexts

    # ----------------------------------------------------------- 5..8
    def _project(self, statement, contexts, scope: Scope, evaluator: Evaluator, steps):
        outputs = []  # (name, kind, payload)
        used: set = set()
        for item in select_items_of(statement):
            if isinstance(item.expression, Star):
                for label, column in scope.columns(item.expression.table):
                    name = column.name if column.name not in used else f"{label}.{column.name}"
                    outputs.append((name, ColumnRef(column.name, label)))
                    used.add(name)
                continue
            name = item.alias or display_name(item.expression)
            base, suffix = name, 2
            while name in used:
                name, suffix = f"{base}_{suffix}", suffix + 1
            outputs.append((name, item.expression))
            used.add(name)
        columns = [name for name, _expression in outputs]
        aliases = {item.alias: item.alias for item in select_items_of(statement) if item.alias}

        entries = []
        for row, aggregates in contexts:
            values = {name: evaluator.evaluate(expression, row, aggregates) for name, expression in outputs}
            keys = tuple(self._order_key(item.expression, values, columns, aliases, row, aggregates, evaluator)
                         for item in statement.order_by)
            entries.append((values, keys))
        steps.append(PipelineStep("PROJECT", ", ".join(columns), len(entries)))

        if statement.order_by:
            entries = sort_rows(entries, [item.descending for item in statement.order_by])
            order = ", ".join(
                sql_text(item.expression) + (" DESC" if item.descending else "") for item in statement.order_by
            )
            steps.append(PipelineStep("SORT", f"ORDER BY {order}", len(entries)))
        rows = [values for values, _keys in entries]
        if statement.distinct:
            rows = distinct_rows(rows)
            steps.append(PipelineStep("DISTINCT", "remove repeated rows", len(rows)))
        if statement.limit is not None or statement.offset is not None:
            start = statement.offset or 0
            stop = None if statement.limit is None else start + statement.limit
            rows = rows[start:stop]
            steps.append(PipelineStep("LIMIT", f"LIMIT {statement.limit} OFFSET {start}", len(rows)))
        return rows, columns

    @staticmethod
    def _order_key(expression, values, columns, aliases, row, aggregates, evaluator: Evaluator):
        if isinstance(expression, Literal) and type(expression.value) is int:
            return values[columns[expression.value - 1]]  # ORDER BY 2 = second output column
        if isinstance(expression, ColumnRef) and expression.table is None and expression.name in aliases:
            return values[expression.name]  # ORDER BY an AS name
        return evaluator.evaluate(expression, row, aggregates)
