"""SQL statement execution over the shared engine components."""

from __future__ import annotations

from copy import copy
from dataclasses import asdict
from time import perf_counter

from mini_rdbms.common.errors import (
    ErrorPosition,
    TransactionError,
    MiniRdbmsError,
    SemanticError,
    StorageError,
)
from mini_rdbms.common.result import Result
from mini_rdbms.common.types import ColumnSchema, IndexSchema, TableSchema
from mini_rdbms.parser.ast_nodes import (
    CatalogStatement,
    CreateIndexStatement,
    CreateTableStatement,
    DeleteStatement,
    DropStatement,
    ExplainStatement,
    InsertStatement,
    SelectStatement,
    TransactionStatement,
    UpdateStatement,
)
from mini_rdbms.parser.ast_nodes import set_items_of, where_of
from mini_rdbms.parser.ast_printer import format_ast
from mini_rdbms.parser.lexer import Lexer
from mini_rdbms.parser.parser import Parser
from mini_rdbms.parser.scope import Scope
from mini_rdbms.parser.semantic import SemanticAnalyzer
from mini_rdbms.optimizer.executor import Executor
from mini_rdbms.optimizer.planner import Planner
from mini_rdbms.query.engine import QueryEngine
from mini_rdbms.query.evaluator import Evaluator, is_true


class StatementExecutor:
    """Execute parsed statements and expose expected errors as Results."""

    def __init__(self, database) -> None:
        self.database = database
        self.transaction = None
        self.last_trace: list[dict[str, str]] = []

    def execute(self, sql: str) -> Result:
        with self.database.transactions.guard:
            start = perf_counter()
            self.metrics = {}
            self.columns = []
            self.last_trace = [dict(engine="E1", stage="sql", detail=sql)]
            self.statement_type = None
            try:
                return self._run(sql)
            finally:
                self.metrics["duration_ms"] = (perf_counter() - start) * 1000

    def _run(self, sql):
        db = self.database
        manager = db.transactions
        snapshot = None
        try:
            if db.closed:
                raise StorageError("database closed, reopen to recover")
            tokens = Lexer(sql).tokenize()
            self.last_trace.append(dict(engine="E1", stage="tokens", detail=" ".join(map(str, tokens))))
            statement = Parser(tokens).parse()
            self.statement_type = type(statement).__name__
            self.last_trace.append(dict(engine="E1", stage="ast", detail=format_ast(statement)))
            if isinstance(statement, TransactionStatement):
                tx = self.transaction
                value = self._transaction(statement.action)
                self.last_trace.append(
                    dict(
                        engine="E3",
                        stage=statement.action,
                        detail=str((tx or self.transaction).transaction_id),
                    )
                )
                return Result.ok(value)

            ddl = isinstance(statement, (CreateTableStatement, CreateIndexStatement, DropStatement)) or (
                isinstance(statement, CatalogStatement) and statement.action == "ADD"
            )
            write = isinstance(statement, (InsertStatement, UpdateStatement, DeleteStatement))
            auto = self.transaction is None
            if ddl and not auto:
                raise TransactionError("DDL is not allowed inside a transaction")
            if auto:
                self.transaction = manager.begin()
            tx = self.transaction
            locks = manager.lock_manager
            # Condition.wait releases the entire reentrant guard while blocked.
            if ddl:
                locks.acquire_exclusive(tx, "schema")
            else:
                locks.acquire_shared(tx, "schema")
            if write:
                if db.path:
                    locks.acquire_exclusive(tx, "writer")
                self._lock_write(statement.table)
            target = statement.statement if isinstance(statement, ExplainStatement) else statement
            if isinstance(target, SelectStatement):
                for table in sorted({target.table, *(j.table.name for j in target.joins)}):
                    self._lock_read(table)
            validation = SemanticAnalyzer(db.catalog).validate(statement)
            if not validation.is_ok:
                error = validation.error
                # Attach a position only when one identifier uniquely matches the diagnostic.
                matches = [
                    t
                    for t in tokens
                    if t.token_type.value == "IDENTIFIER" and repr(t.value) in error.message
                ]
                if len(matches) == 1:
                    t = matches[0]
                    raise SemanticError(
                        error.message,
                        context=error.context,
                        position=ErrorPosition(t.offset, t.line, t.column),
                    )
                raise error
            self.last_trace.append(dict(engine="E1", stage="semantic", detail="valid"))
            self.last_trace.append(
                dict(engine="E3", stage="locks", detail=f"T{tx.transaction_id} {sorted(tx.locks)}")
            )
            if ddl:
                snapshot = tuple(self._snapshot(obj) for obj in (db.catalog, db.storage, db.indexes))
            before = db.storage.fetch_count()
            value = self._execute(statement, sql)
            if not ddl:
                self.metrics["record_fetches"] = db.storage.fetch_count() - before
            if write or ddl:
                self.last_trace.append(dict(engine="E4", stage="mutation", detail=str(value)))
            if auto:
                if ddl or write:
                    db.persist(owner=tx)
                    if db.path:
                        self.last_trace.append(
                            dict(engine="E4", stage="checkpoint", detail=f"T{tx.transaction_id}")
                        )
                manager.commit(tx)
                self.transaction = None
            return Result.ok(value)
        except Exception as error:
            if snapshot:
                db.catalog, db.storage, db.indexes = snapshot
            if self.transaction is not None:
                self._rollback()
            if not isinstance(error, MiniRdbmsError):
                error = StorageError(f"execution failed: {error}")
            self.last_trace.append(
                dict(
                    engine="E1" if error.category in ("syntax", "semantic", "lexical") else "execution",
                    stage=error.category + "-error",
                    detail=str(error),
                )
            )
            return Result.fail(error)

    @staticmethod
    def _snapshot(component):
        # DDL replaces registry entries. Existing heaps and linked trees stay untouched.
        snapshot = copy(component)
        for key, value in vars(component).items():
            if isinstance(value, dict):
                setattr(snapshot, key, value.copy())
        return snapshot

    def _rollback(self):
        tx = self.transaction
        self.transaction = None
        self.database.transactions.rollback(tx)

    def _execute(self, statement, source_sql: str = ""):
        if isinstance(statement, ExplainStatement):
            details = {
                "tokens": self._tokens_after_explain(source_sql),
                "ast": format_ast(statement.statement),
                "semantic": "valid",
            }
            if isinstance(statement.statement, SelectStatement):
                details["pipeline"] = QueryEngine(
                    self.database.catalog,
                    self.database.storage,
                    self.database.indexes,
                ).describe(statement.statement)
                plan = Planner(
                    self.database.catalog,
                    self.database.storage,
                    self.database.indexes,
                ).plan(statement.statement)
                details["plan"] = {
                    "access_path": plan.access_path.value,
                    "index": plan.index_name,
                    "reason": plan.reason,
                }
                details["plan"]["estimated_candidates"] = plan.estimated_candidates
                if statement.analyze:
                    self._select(statement.statement)
                    self.columns = []
                    details["actual"] = self.metrics
            return details
        if isinstance(statement, CatalogStatement):
            catalog = self.database.catalog
            if statement.action == "TABLES":
                self.columns = ["name"]
                return [{"name": t.name} for t in catalog.list_tables()]
            if statement.action == "INDEXES":
                self.columns = list(IndexSchema.__annotations__)
                return [
                    asdict(i)
                    for i in catalog.indexes()
                    if not statement.table or i.table_name == statement.table
                ]
            schema = catalog.get_table(statement.table)
            if statement.action == "DESCRIBE":
                self.columns = list(ColumnSchema.__annotations__)
                return [asdict(c) for c in schema.columns]
            c = statement.column
            updated = TableSchema(schema.name, (*schema.columns, ColumnSchema(c.name, c.data_type)))
            self.database.storage.add_column(updated)
            catalog.replace_schema(updated)
            return {"affected": 0}
        if isinstance(statement, CreateTableStatement):
            if statement.if_not_exists and self.database.catalog.get_table(statement.table):
                return {"affected": 0}
            schema = TableSchema(
                statement.table,
                tuple(
                    ColumnSchema(column.name, column.data_type, column.nullable, column.primary_key)
                    for column in statement.columns
                ),
            )
            self.database.catalog.create_table(schema)
            self.database.storage.create_table(schema)
            return {"affected": 0}
        if isinstance(statement, CreateIndexStatement):
            self.database.catalog.create_index(
                IndexSchema(statement.name, statement.table, statement.column, statement.index_type)
            )
            self.database.indexes.create(
                statement.name, statement.index_type, statement.table, statement.column
            )
            for record_id, row in self.database.storage.scan(statement.table):
                self.database.indexes.insert(statement.name, row[statement.column], record_id)
            return {"affected": 0}
        if isinstance(statement, DropStatement):
            return self._drop(statement)
        if isinstance(statement, TransactionStatement):
            return self._transaction(statement.action)
        if isinstance(statement, InsertStatement):
            return self._insert(statement)
        if isinstance(statement, SelectStatement):
            return self._select(statement)
        if isinstance(statement, UpdateStatement):
            return self._update(statement)
        if isinstance(statement, DeleteStatement):
            return self._delete(statement)
        raise SemanticError("unsupported statement")

    @staticmethod
    def _tokens_after_explain(source_sql: str) -> list[str]:
        """Tokens of the statement inside EXPLAIN (comments before it are skipped)."""
        tokens = Lexer(source_sql).tokenize()
        start = next(
            (
                index + 1
                for index, token in enumerate(tokens)
                if token.token_type.value == "KEYWORD" and token.value == "EXPLAIN"
            ),
            0,
        )
        return [str(token) for token in tokens[start:]]

    def _drop(self, statement: DropStatement):
        exists = (
            self.database.catalog.get_table(statement.name)
            if statement.kind == "TABLE"
            else self.database.catalog.get_index(statement.name)
        )
        if exists is None:  # only reachable with IF EXISTS (the checker rejects the rest)
            return {"dropped": None}
        if statement.kind == "TABLE":
            for index in self.database.catalog.drop_table(statement.name):
                self.database.indexes.drop(index.name)
            self.database.storage.drop_table(statement.name)
        else:
            self.database.catalog.drop_index(statement.name)
            self.database.indexes.drop(statement.name)
        return {"dropped": f"{statement.kind} {statement.name}"}

    def _transaction(self, action: str):
        if action == "BEGIN":
            if self.transaction is not None:
                raise TransactionError("transaction already active")
            self.transaction = self.database.transactions.begin()
        elif not self.transaction:
            raise TransactionError(f"{action} requires an active transaction")
        elif action == "COMMIT":
            if self.transaction.write_set:
                self.database.persist(owner=self.transaction)
            self.database.transactions.commit(self.transaction)
            self.transaction = None
        else:
            self._rollback()
        return {"transaction": action}

    def _insert(self, statement: InsertStatement):
        self._lock_write(statement.table)
        schema = self.database.catalog.get_table(statement.table)
        columns = list(statement.columns or tuple(column.name for column in schema.columns))
        record_ids = []
        for values in statement.values:
            row = {column.name: None for column in schema.columns}  # unlisted columns are NULL
            row.update(zip(columns, values))
            record_id = self.database.storage.insert(statement.table, row)
            record_ids.append(record_id)
            if self.transaction:
                self.transaction.record_write(statement.table, record_id)
                self.database.transactions.undo_log(self.transaction).append(
                    lambda rid=record_id: self.database.storage.delete(statement.table, rid)
                )
            self.database.indexes.insert_row(statement.table, record_id, row)
        return {"affected": len(record_ids), "record_ids": record_ids}

    def _select(self, statement: SelectStatement):
        engine = QueryEngine(self.database.catalog, self.database.storage, self.database.indexes)
        result = engine.run(statement)
        self.columns = result.columns
        self._measure(engine.plan, result.steps[0].rows)
        self.metrics.update(rows_returned=len(result.rows), operators=[], joins=[])
        previous = result.steps[0].rows
        for step in result.steps:
            op = dict(operator=step.operator, detail=step.detail, inputs=[previous], output=step.rows)
            if step.right_rows is not None:
                op["inputs"].append(step.right_rows)
                self.metrics["rows_examined"] += step.right_rows

                self.metrics["joins"].append(step.detail)
            previous = step.rows
            self.metrics["operators"].append(op)
            self.last_trace.append({"engine": "E2", "stage": step.operator.lower(), "detail": str(step)})
        return result.rows

    def _row_filter(self, statement):
        """Return (evaluator, where) to test UPDATE/DELETE rows of one table."""
        scope = Scope()
        scope.add(statement.table, self.database.catalog.get_table(statement.table))
        return Evaluator(scope), where_of(statement)

    @staticmethod
    def _env(table: str, row: dict) -> dict:
        return {f"{table}.{column}": value for column, value in row.items()}

    def _update(self, statement):
        affected = 0
        evaluator, where = self._row_filter(statement)
        assignments = set_items_of(statement)
        records = self._records(statement)
        for record_id, row in records:
            env = self._env(statement.table, row)
            if where is None or is_true(evaluator.evaluate(where, env)):
                self._lock_write(statement.table, record_id)
                old = dict(row)
                # every SET expression sees the OLD row: SET a = b, b = a swaps them
                row.update(
                    {name: evaluator.evaluate(expression, env) for name, expression in assignments}
                )
                self.database.storage.update(statement.table, record_id, row)
                if self.transaction:
                    self.transaction.record_write(statement.table, record_id)
                    self.database.transactions.undo_log(self.transaction).append(
                        lambda rid=record_id, previous=old: self.database.storage.update(
                            statement.table, rid, previous
                        )
                    )
                self.database.indexes.update_row(statement.table, record_id, old, row)
                affected += 1
        return {"affected": affected}

    def _delete(self, statement):
        affected = 0
        evaluator, where = self._row_filter(statement)
        records = self._records(statement)
        for record_id, row in records:
            if where is None or is_true(evaluator.evaluate(where, self._env(statement.table, row))):
                self._lock_write(statement.table, record_id)
                self.database.storage.delete(statement.table, record_id)
                if self.transaction:
                    self.transaction.record_write(statement.table, record_id)
                    self.database.transactions.undo_log(self.transaction).append(
                        lambda rid=record_id, previous=dict(row): self.database.storage.insert_with_id(
                            statement.table, rid, previous
                        )
                    )
                self.database.indexes.delete_row(statement.table, record_id, row)
                affected += 1
        return {"affected": affected}

    def _lock_read(self, table: str) -> None:
        if self.transaction:
            self.database.transactions.lock_manager.acquire_shared(self.transaction, f"table:{table}")

    def _lock_write(self, table: str, record_id: int | None = None) -> None:
        if self.transaction:
            self.database.transactions.lock_manager.acquire_exclusive(
                self.transaction,
                f"table:{table}",
            )
            if record_id is not None:
                self.database.transactions.lock_manager.acquire_exclusive(
                    self.transaction, f"row:{table}:{record_id}"
                )

    def _measure(self, plan, count):
        self.metrics.update(
            access_path=plan.access_path.value,
            index=plan.index_name,
            reason=plan.reason,
            estimated_candidates=plan.estimated_candidates,
            actual_candidates=count,
            rows_examined=count,
        )

    def _records(self, statement):
        db = self.database
        plan = Planner(db.catalog, db.storage, db.indexes).plan(statement)
        ids = Executor(db.storage, db.indexes).candidate_ids(statement, plan)
        if ids is None:
            records = list(db.storage.scan(statement.table))
        else:
            records = [(rid, db.storage.fetch(statement.table, rid)) for rid in sorted(ids)]
        self._measure(plan, len(records))
        return records
