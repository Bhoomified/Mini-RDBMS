"""Catalog-based semantic validation for parsed SQL statements.

The parser only checks the *shape* of a statement. This checker asks
"does it make sense?" before any data is touched:

* every table, alias and column exists, and no column name is ambiguous
* every expression has a sensible type (no 'abc' + 1, WHERE must be TRUE/FALSE)
* aggregates (COUNT, SUM ...) appear only in SELECT, HAVING and ORDER BY
* in a grouped query every plain column is in GROUP BY or inside an aggregate
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass, replace

from mini_rdbms.common.errors import SemanticError
from mini_rdbms.common.result import Result
from mini_rdbms.common.types import Catalog, ColumnSchema, DataType, TableSchema, Value

from .ast_nodes import (
    AGGREGATE_FUNCTIONS,
    ARITHMETIC_OPERATORS,
    COMPARISON_OPERATORS,
    SCALAR_FUNCTIONS,
    Between,
    BinaryOp,
    ColumnRef,
    CatalogStatement,
    CreateIndexStatement,
    CreateTableStatement,
    DeleteStatement,
    DropStatement,
    ExplainStatement,
    FunctionCall,
    InList,
    InsertStatement,
    IsNull,
    Like,
    Literal,
    SelectStatement,
    Star,
    Statement,
    TransactionStatement,
    UnaryOp,
    UpdateStatement,
    children,
    contains_aggregate,
    is_aggregate,
    select_items_of,
    set_items_of,
    where_of,
)
from .ast_printer import to_sql
from .scope import Scope

NUMERIC = {DataType.INT, DataType.FLOAT}


class SemanticAnalyzer:
    """Validate AST nodes against read-only catalog metadata."""

    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog

    def validate(self, statement: Statement | ExplainStatement) -> Result[None]:
        """Return success or the first semantic error found."""
        try:
            self._validate(statement)
        except SemanticError as error:
            return Result.fail(error)
        return Result.ok(None)

    def _validate(self, statement: Statement | ExplainStatement) -> None:
        if isinstance(statement, ExplainStatement):
            self._validate(statement.statement)
        elif isinstance(statement, CreateTableStatement):
            self._validate_create_table(statement)
            if not statement.if_not_exists and self.catalog.get_table(statement.table):
                raise SemanticError(f"table {statement.table} already exists")
        elif isinstance(statement, CatalogStatement):
            if statement.table:
                schema = self._table(statement.table)
                if statement.column:
                    if schema.has_column(statement.column.name):
                        raise SemanticError("duplicate column")
                    if statement.column.primary_key or not statement.column.nullable:
                        raise SemanticError("ADD COLUMN supports nullable non-key fields only")
        elif isinstance(statement, CreateIndexStatement):
            self._validate_create_index(statement)
        elif isinstance(statement, InsertStatement):
            self._validate_insert(statement)
        elif isinstance(statement, SelectStatement):
            self._validate_select(statement)
        elif isinstance(statement, UpdateStatement):
            self._validate_update(statement)
        elif isinstance(statement, DeleteStatement):
            self._validate_delete(statement)
        elif isinstance(statement, DropStatement):
            if statement.if_exists:
                return  # nothing to check: a missing name is simply skipped
            if statement.kind == "TABLE":
                self._table(statement.name)
            elif self.catalog.get_index(statement.name) is None:
                raise SemanticError(f"unknown index {statement.name!r}", context="index")
        elif isinstance(statement, TransactionStatement):
            return

    # ------------------------------------------------------------------ Phase 1 statements
    def _validate_create_table(self, statement: CreateTableStatement) -> None:
        names = [column.name for column in statement.columns]
        self._require_unique(names, "column definition")
        primary_keys = [column for column in statement.columns if column.primary_key]
        if len(primary_keys) > 1:
            raise SemanticError("a table can have only one primary key")

    def _validate_create_index(self, statement: CreateIndexStatement) -> None:
        table = self._table(statement.table)
        self._column(table, statement.column)
        if self.catalog.get_index(statement.name):
            raise SemanticError(f"index {statement.name!r} already exists")
        if statement.index_type not in {"HASH", "BTREE"}:
            raise SemanticError(f"unsupported index type {statement.index_type}")

    def _validate_insert(self, statement: InsertStatement) -> None:
        table = self._table(statement.table)
        columns = list(statement.columns or tuple(column.name for column in table.columns))
        self._require_unique(columns, "INSERT column")
        schema_columns = [self._column(table, name) for name in columns]
        for field in table.columns:
            if not field.nullable and field.name not in columns:
                raise SemanticError(f"missing required column {field.name!r}")
        for values in statement.values:
            if len(values) != len(schema_columns):
                raise SemanticError("INSERT value count does not match column count")
            for value, column in zip(values, schema_columns):
                self._validate_value_type(value, column)

    # ------------------------------------------------------------------ SELECT
    def _validate_select(self, statement: SelectStatement) -> None:
        scope = Scope()
        scope.add(statement.table_alias or statement.table, self._table(statement.table))
        for join in statement.joins:
            scope.add(join.table.label, self._table(join.table.name))
            if join.condition is not None:
                # ON may use only the tables joined so far (scope grows left to right)
                self._no_aggregate(join.condition, "JOIN ... ON")
                self._require_boolean(join.condition, scope, "JOIN ... ON")

        where = where_of(statement)
        if where is not None:
            self._no_aggregate(where, "WHERE", hint="use HAVING to filter groups")
            self._require_boolean(where, scope, "WHERE")

        items = select_items_of(statement)
        output_count = 0
        aliases = set()
        for item in items:
            if isinstance(item.expression, Star):
                output_count += len(scope.columns(item.expression.table))
            else:
                self._type(item.expression, scope, aggregates=True)
                output_count += 1
            if item.alias:
                if item.alias in aliases:
                    raise SemanticError(f"duplicate output alias {item.alias!r}")
                aliases.add(item.alias)

        for expression in statement.group_by:
            self._no_aggregate(expression, "GROUP BY")
            self._type(expression, scope)
        if statement.having is not None:
            self._require_boolean(statement.having, scope, "HAVING", aggregates=True)

        order_expressions = []
        for item in statement.order_by:
            expression = item.expression
            if isinstance(expression, Literal) and type(expression.value) is int:
                if not 1 <= expression.value <= output_count:
                    raise SemanticError(
                        f"ORDER BY position {expression.value} is not in the select list (1..{output_count})"
                    )
                continue
            if isinstance(expression, ColumnRef) and expression.table is None and expression.name in aliases:
                continue  # ORDER BY an AS name
            self._type(expression, scope, aggregates=True)
            order_expressions.append(expression)

        grouped = bool(statement.group_by) or any(
            contains_aggregate(expression)
            for expression in [item.expression for item in items]
            + order_expressions
            + ([statement.having] if statement.having is not None else [])
        )
        if grouped:
            keys = {self._normalize(expression, scope) for expression in statement.group_by}
            for item in items:
                if isinstance(item.expression, Star):
                    raise SemanticError("SELECT * cannot be used with GROUP BY or aggregates; list the columns")
                self._check_grouped(item.expression, keys, scope)
            if statement.having is not None:
                self._check_grouped(statement.having, keys, scope)
            for expression in order_expressions:
                self._check_grouped(expression, keys, scope)

    # ------------------------------------------------------------------ UPDATE / DELETE
    def _validate_update(self, statement: UpdateStatement) -> None:
        table = self._table(statement.table)
        scope = Scope()
        scope.add(statement.table, table)
        assignments = set_items_of(statement)
        self._require_unique([name for name, _ in assignments], "SET column")
        for name, expression in assignments:
            column = self._column(table, name)
            self._no_aggregate(expression, "UPDATE ... SET")
            if isinstance(expression, Literal):
                self._validate_value_type(expression.value, column)
                continue
            value_type = self._type(expression, scope)
            if value_type is not None and not self._assignable(value_type, column.data_type):
                hint = " (use ROUND(...) to get a whole number)" if column.data_type is DataType.INT else ""
                raise SemanticError(
                    f"expression {to_sql(expression)} has type {value_type.value}, "
                    f"column {name!r} is {column.data_type.value}{hint}"
                )
        self._validate_conditions(table, scope, statement)

    def _validate_delete(self, statement: DeleteStatement) -> None:
        table = self._table(statement.table)
        scope = Scope()
        scope.add(statement.table, table)
        self._validate_conditions(table, scope, statement)

    def _validate_conditions(self, table: TableSchema, scope: Scope, statement) -> None:
        where = where_of(statement)
        if where is not None:
            self._no_aggregate(where, "WHERE")
            self._require_boolean(where, scope, "WHERE")

    # ------------------------------------------------------------------ type checking
    def _type(self, expression, scope: Scope, aggregates: bool = False) -> DataType | None:
        """Return the type of an expression (None means the NULL literal)."""
        if isinstance(expression, Literal):
            value = expression.value
            if value is None:
                return None
            if type(value) is bool:
                return DataType.BOOL
            if type(value) is int:
                return DataType.INT
            if type(value) is float:
                return DataType.FLOAT
            return DataType.TEXT
        if isinstance(expression, ColumnRef):
            return scope.resolve(expression)[1].data_type
        if isinstance(expression, Star):
            raise SemanticError("* can only be used as SELECT * or COUNT(*)")
        if isinstance(expression, UnaryOp):
            operand = self._type(expression.operand, scope, aggregates)
            if expression.operator == "NOT":
                self._expect_type(operand, {DataType.BOOL}, "NOT")
                return DataType.BOOL
            self._expect_type(operand, NUMERIC, "unary -")
            return operand
        if isinstance(expression, BinaryOp):
            return self._binary_type(expression, scope, aggregates)
        if isinstance(expression, IsNull):
            self._type(expression.operand, scope, aggregates)
            return DataType.BOOL
        if isinstance(expression, InList):
            operand = self._type(expression.operand, scope, aggregates)
            for item in expression.items:
                self._compatible(operand, self._type(item, scope, aggregates), "IN", expression)
            return DataType.BOOL
        if isinstance(expression, Between):
            operand = self._type(expression.operand, scope, aggregates)
            self._compatible(operand, self._type(expression.low, scope, aggregates), "BETWEEN", expression)
            self._compatible(operand, self._type(expression.high, scope, aggregates), "BETWEEN", expression)
            return DataType.BOOL
        if isinstance(expression, Like):
            self._expect_type(self._type(expression.operand, scope, aggregates), {DataType.TEXT}, "LIKE")
            self._expect_type(self._type(expression.pattern, scope, aggregates), {DataType.TEXT}, "LIKE")
            return DataType.BOOL
        if isinstance(expression, FunctionCall):
            return self._function_type(expression, scope, aggregates)
        raise SemanticError(f"unsupported expression {type(expression).__name__}")

    def _binary_type(self, expression: BinaryOp, scope: Scope, aggregates: bool) -> DataType | None:
        operator = expression.operator
        left = self._type(expression.left, scope, aggregates)
        right = self._type(expression.right, scope, aggregates)
        if operator in {"AND", "OR"}:
            self._expect_type(left, {DataType.BOOL}, operator)
            self._expect_type(right, {DataType.BOOL}, operator)
            return DataType.BOOL
        if operator in COMPARISON_OPERATORS:
            self._compatible(left, right, operator, expression)
            return DataType.BOOL
        if operator in ARITHMETIC_OPERATORS:
            self._expect_type(left, NUMERIC, operator)
            self._expect_type(right, NUMERIC, operator)
            if operator == "/":
                return DataType.FLOAT
            if left is None or right is None:
                return left or right
            return DataType.INT if left is right is DataType.INT else DataType.FLOAT
        raise SemanticError(f"unsupported operator {operator}")

    def _function_type(self, call: FunctionCall, scope: Scope, aggregates: bool) -> DataType | None:
        name = call.name
        if name in AGGREGATE_FUNCTIONS:
            if not aggregates:
                raise SemanticError(f"aggregate {name} is not allowed here")
            if call.star:
                if name != "COUNT":
                    raise SemanticError(f"{name}(*) is not valid; only COUNT(*) is")
                return DataType.INT
            if len(call.arguments) != 1:
                raise SemanticError(f"{name} takes exactly one argument")
            if contains_aggregate(call.arguments[0]):
                raise SemanticError("aggregates cannot be nested, e.g. SUM(COUNT(x))")
            argument = self._type(call.arguments[0], scope)
            if name == "COUNT":
                return DataType.INT
            if name in {"SUM", "AVG"}:
                self._expect_type(argument, NUMERIC, name)
                return DataType.FLOAT if name == "AVG" or argument is DataType.FLOAT else DataType.INT
            return argument  # MIN / MAX keep the argument type
        if name not in SCALAR_FUNCTIONS:
            known = ", ".join(sorted(AGGREGATE_FUNCTIONS | SCALAR_FUNCTIONS))
            raise SemanticError(f"unknown function {name}; available: {known}")
        if call.distinct or call.star:
            raise SemanticError(f"DISTINCT and * are only allowed inside aggregates, not {name}")
        types = [self._type(argument, scope, aggregates) for argument in call.arguments]
        expected = {"UPPER": 1, "LOWER": 1, "LENGTH": 1, "ABS": 1}
        if name in expected and len(types) != expected[name]:
            raise SemanticError(f"{name} takes exactly one argument")
        if name in {"UPPER", "LOWER"}:
            self._expect_type(types[0], {DataType.TEXT}, name)
            return DataType.TEXT
        if name == "LENGTH":
            self._expect_type(types[0], {DataType.TEXT}, name)
            return DataType.INT
        if name == "ABS":
            self._expect_type(types[0], NUMERIC, name)
            return types[0]
        if name == "ROUND":
            if len(types) not in {1, 2}:
                raise SemanticError("ROUND takes one or two arguments")
            self._expect_type(types[0], NUMERIC, name)
            if len(types) == 2:
                self._expect_type(types[1], {DataType.INT}, "ROUND digits")
                return DataType.FLOAT
            return DataType.INT
        # COALESCE
        if not types:
            raise SemanticError("COALESCE needs at least one argument")
        known_types = [value for value in types if value is not None]
        for value in known_types[1:]:
            self._compatible(known_types[0], value, "COALESCE", call)
        return known_types[0] if known_types else None

    def _require_boolean(self, expression, scope: Scope, clause: str, aggregates: bool = False) -> None:
        value_type = self._type(expression, scope, aggregates)
        if value_type not in {DataType.BOOL, None}:
            raise SemanticError(
                f"{clause} needs a TRUE/FALSE condition, but {to_sql(expression)} is {value_type.value}"
            )

    @staticmethod
    def _expect_type(actual, allowed: set, where: str) -> None:
        if actual is not None and actual not in allowed:
            order = [DataType.INT, DataType.FLOAT, DataType.TEXT, DataType.BOOL]
            names = " or ".join(value.value for value in order if value in allowed)
            raise SemanticError(f"{where} needs {names}, got {actual.value}")

    @staticmethod
    def _compatible(left, right, where: str, expression) -> None:
        if left is None or right is None or left is right or {left, right} <= NUMERIC:
            return
        raise SemanticError(
            f"cannot compare {left.value} with {right.value} in {where}",
            context=to_sql(expression),
        )

    @staticmethod
    def _assignable(value_type: DataType, column_type: DataType) -> bool:
        if column_type is DataType.FLOAT:
            return value_type in NUMERIC
        return value_type is column_type

    # ------------------------------------------------------------------ aggregates and GROUP BY
    @staticmethod
    def _no_aggregate(expression, clause: str, hint: str = "") -> None:
        if contains_aggregate(expression):
            raise SemanticError(
                f"aggregate functions are not allowed in {clause}" + (f"; {hint}" if hint else "")
            )

    def _normalize(self, expression, scope: Scope):
        """Rewrite every column as label.column so name and e.name compare equal."""
        if isinstance(expression, ColumnRef):
            label, column = scope.resolve(expression)
            return ColumnRef(column.name, label)
        if not is_dataclass(expression):
            return expression
        changes = {}
        for field in fields(expression):
            value = getattr(expression, field.name)
            if is_dataclass(value):
                changes[field.name] = self._normalize(value, scope)
            elif isinstance(value, tuple):
                changes[field.name] = tuple(
                    self._normalize(item, scope) if is_dataclass(item) else item for item in value
                )
        return replace(expression, **changes)

    def _check_grouped(self, expression, keys: set, scope: Scope) -> None:
        """Every plain column must be a GROUP BY key or sit inside an aggregate."""
        if self._normalize(expression, scope) in keys or is_aggregate(expression):
            return
        if isinstance(expression, ColumnRef):
            raise SemanticError(
                f"column {to_sql(expression)} must appear in GROUP BY or be used inside an "
                f"aggregate such as COUNT, SUM or MAX"
            )
        for child in children(expression):
            self._check_grouped(child, keys, scope)

    # ------------------------------------------------------------------ helpers kept from Phase 1
    def _table(self, name: str) -> TableSchema:
        table = self.catalog.get_table(name)
        if table is None:
            raise SemanticError(f"unknown table {name!r}", context="table")
        return table

    @staticmethod
    def _column(table: TableSchema, name: str) -> ColumnSchema:
        column = table.get_column(name)
        if column is None:
            raise SemanticError(
                f"unknown column {name!r}",
                context=f"table {table.name!r}",
            )
        return column

    @staticmethod
    def _require_unique(names: list[str], subject: str) -> None:
        if len(names) != len(set(names)):
            raise SemanticError(f"duplicate {subject}")

    @staticmethod
    def _validate_value_type(value: Value, column: ColumnSchema) -> None:
        if value is None:
            if not column.nullable:
                raise SemanticError(f"column {column.name!r} cannot be NULL")
            return
        compatible = {
            DataType.INT: type(value) is int,
            DataType.FLOAT: type(value) in {int, float},
            DataType.TEXT: type(value) is str,
            DataType.BOOL: type(value) is bool,
        }[column.data_type]
        if not compatible:
            raise SemanticError(
                f"value {value!r} does not match {column.data_type.value}",
                context=f"column {column.name!r}",
            )
