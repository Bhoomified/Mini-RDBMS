"""Relational operators used by the query engine.

Each function takes rows (dictionaries keyed by "label.column") and returns
new rows. They are small on purpose so each one can be explained alone:

    nested_loop_join   compare every left row with every right row   O(n*m)
    hash_join          bucket right rows by key, then probe          O(n+m)
    group_rows         put rows with equal GROUP BY values together  O(n)
    compute_aggregate  COUNT / SUM / AVG / MIN / MAX of one group
    sort_rows          ORDER BY with several keys, NULLs first in ASC
    distinct_rows      drop repeated output rows, keep the first
"""

from __future__ import annotations

from mini_rdbms.common.types import Value
from mini_rdbms.parser.ast_nodes import FunctionCall

from .evaluator import Evaluator, is_true


def null_row(labels_and_columns) -> dict:
    """A row whose columns are all NULL (used by LEFT JOIN and empty groups)."""
    return {f"{label}.{column.name}": None for label, column in labels_and_columns}


def nested_loop_join(left_rows, right_rows, condition, evaluator: Evaluator, left_join: bool, right_nulls: dict):
    """For every left row try every right row; keep pairs where ON is TRUE."""
    output = []
    for left in left_rows:
        matched = False
        for right in right_rows:
            combined = {**left, **right}
            if condition is None or is_true(evaluator.evaluate(condition, combined)):
                output.append(combined)
                matched = True
        if left_join and not matched:
            output.append({**left, **right_nulls})
    return output


def hash_join(left_rows, right_rows, left_key, right_key, condition, evaluator: Evaluator, left_join: bool, right_nulls: dict):
    """Equality join in two phases.

    Build: put every right row in a dictionary bucket under its key value.
    Probe: for each left row, look up only the bucket with the same key.
    NULL keys never match, exactly like NULL = NULL is not TRUE.
    """
    buckets: dict = {}
    for right in right_rows:
        key = evaluator.evaluate(right_key, right)
        if key is not None:
            buckets.setdefault(key, []).append(right)
    output = []
    for left in left_rows:
        key = evaluator.evaluate(left_key, left)
        matched = False
        for right in buckets.get(key, []) if key is not None else []:
            combined = {**left, **right}
            # the full ON condition is still checked (it may contain more than the key)
            if is_true(evaluator.evaluate(condition, combined)):
                output.append(combined)
                matched = True
        if left_join and not matched:
            output.append({**left, **right_nulls})
    return output


def group_rows(rows, group_by, evaluator: Evaluator) -> dict:
    """Map each distinct tuple of GROUP BY values to the rows that have it."""
    groups: dict = {}
    for row in rows:
        key = tuple(evaluator.evaluate(expression, row) for expression in group_by)
        groups.setdefault(key, []).append(row)
    return groups


def compute_aggregate(call: FunctionCall, rows, evaluator: Evaluator) -> Value:
    """Value of one aggregate over the rows of one group. NULLs are ignored."""
    if call.star:
        return len(rows)  # COUNT(*) counts rows, NULL or not
    values = [evaluator.evaluate(call.arguments[0], row) for row in rows]
    values = [value for value in values if value is not None]
    if call.distinct:
        unique = []
        for value in values:
            if value not in unique:
                unique.append(value)
        values = unique
    if call.name == "COUNT":
        return len(values)
    if not values:
        return None  # SUM/AVG/MIN/MAX of nothing is NULL
    if call.name == "SUM":
        return sum(values)
    if call.name == "AVG":
        return sum(values) / len(values)
    if call.name == "MIN":
        return min(values)
    if call.name == "MAX":
        return max(values)
    raise ValueError(f"unknown aggregate {call.name}")


def sort_rows(entries, directions):
    """Sort (output_row, sort_keys) pairs.

    One stable sort per key, starting with the last key, gives the same
    result as sorting by all keys at once. NULLs come first for ASC and
    last for DESC.
    """
    ordered = list(entries)
    for position in reversed(range(len(directions))):
        descending = directions[position]
        ordered.sort(
            key=lambda entry: (entry[1][position] is not None, entry[1][position])
            if entry[1][position] is not None else (False, 0),
            reverse=descending,
        )
    return ordered


def distinct_rows(rows):
    """Keep the first copy of every distinct output row."""
    seen = set()
    output = []
    for row in rows:
        marker = tuple(row.values())
        if marker not in seen:
            seen.add(marker)
            output.append(row)
    return output
