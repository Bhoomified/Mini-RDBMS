> Historical project notes. For the current behavior see [Phase 3](phase3_implementation.md).

# Phase 2: query language and query engine

Phase 1 ran single-table statements whose WHERE clause was a list of
`column operator value` tests joined by `AND`. Phase 2 turns that into a
complete single-statement query language while keeping the same storage,
the same binary `.db` file format and the same transaction engine.

## 1. What changed, engine by engine

| Engine | Phase 2 change | Files |
|---|---|---|
| E1 Parsing | new keywords and `.` token; expression grammar with precedence; full SELECT clauses; SET expressions; DROP; scope-aware semantic checks, type checking and the GROUP BY rule | `parser/keywords.py`, `tokens.py`, `lexer.py`, `ast_nodes.py`, `parser.py`, `grammar.py`, `scope.py`, `semantic.py` |
| E2 Optimization | expression evaluator; relational operators; query engine pipeline; hash-join vs nested-loop choice; EXPLAIN pipeline | `query/evaluator.py`, `query/operators.py`, `query/engine.py`, `execution/statement_executor.py` |
| E3 Transactions | locks for every table a query reads, taken in alphabetical order; lock-table snapshot; narrated demo | `execution/statement_executor.py`, `transactions/lock_manager.py`, `transactions/wait_for_graph.py`, `examples/transaction_demo.py` |
| E4 Storage | unchanged `.db` format; DROP TABLE removes a heap; index fixes for NULL keys and new rows | `storage/storage_engine.py`, `storage/catalog.py`, `optimizer/index_manager.py`, `optimizer/hash_index.py` |

## 2. Grammar and precedence

The grammar is in `docs/sql_grammar.ebnf` (the same text as
`parser/grammar.py`). Expressions are parsed by one method per precedence
level, weakest first:

```text
OR  <  AND  <  NOT  <  comparison / IS / IN / BETWEEN / LIKE  <  + -  <  * / %  <  unary -  <  primary
```

Because `_parse_and` is called from inside `_parse_or`, the tree for
`a = 1 OR b = 2 AND c = 3` is `OR(a = 1, AND(b = 2, c = 3))`.

## 3. Backward compatibility of the AST

`SelectStatement`, `UpdateStatement` and `DeleteStatement` keep their Phase 1
fields (`columns`, `conditions`, `assignments`). Phase 2 fields have empty
defaults. For a simple query the parser still produces the Phase 1 shape, so
the planner, the automatic indexes and the old tests behave as before. The
helpers `where_of`, `select_items_of` and `set_items_of` convert either
shape into expressions for the new engine.

`conditions` now means "AND-ed `column op literal` tests that an index can
answer". `sargable_conditions` extracts them from the top level of the WHERE
expression. When they do not describe the whole WHERE (for example because of
an `OR`), the full expression is kept in `where` and checked on every
candidate row, so an index can never change a result.

## 4. Semantic checks

`Scope` maps each table label (alias or table name) to its schema. A column
is resolved by its qualifier, or by searching all labels: no match is an
"unknown column" error, two matches is an "ambiguous" error. The checker
computes a type for every expression and rejects, for example, `'abc' + 1`,
`WHERE salary` (not a condition) and `SUM(name)`.

Aggregates are allowed only in SELECT, HAVING and ORDER BY. In a grouped
query every plain column must be a GROUP BY expression or be inside an
aggregate. Columns are compared after rewriting them to `label.column`, so
`GROUP BY dept_id` accepts `SELECT e.dept_id`.

## 5. Three-valued logic

`NULL` is `None`. A comparison with a NULL operand is UNKNOWN (`None`), not
false. `AND` returns FALSE if either side is FALSE, `OR` returns TRUE if
either side is TRUE, otherwise UNKNOWN wins. WHERE, ON and HAVING keep a row
only when the result is exactly TRUE. Consequences:

* `WHERE x = NULL` returns no rows; use `WHERE x IS NULL`.
* `WHERE x != 1` does not return rows where x is NULL.
* `5 NOT IN (1, NULL)` is UNKNOWN.

Phase 1 compared NULL with Python `==`, so `x = NULL` used to match NULL rows.

## 6. Query engine pipeline

`QueryEngine.run` executes a SELECT in logical order and records a
`PipelineStep` with the row count after each operator:

1. **SCAN** the FROM table: index candidates from the Phase 1 planner when a
   `conditions` entry matches an index, otherwise a full scan.
2. **JOIN** each joined table. If `ON` contains `left_side = right_side`
   where one side uses only the tables joined so far and the other only the
   new table, the engine uses a **hash join**: build a dictionary of the new
   table's rows by key, then probe it once per left row (about n + m work).
   Otherwise it uses a **nested loop** (n x m comparisons). `LEFT JOIN`
   adds a NULL-filled right side when nothing matched.
3. **FILTER** with the full WHERE expression.
4. **GROUP BY**: rows with equal key tuples go into one bucket of a
   dictionary; each aggregate is computed per bucket. Without GROUP BY an
   aggregate query has one group, even for an empty table (`COUNT(*)` = 0).
5. **HAVING** keeps groups where the condition is TRUE.
6. **PROJECT** computes the output columns and the ORDER BY keys. ORDER BY may
   use an expression, an `AS` name or a position (`ORDER BY 2`).
7. **SORT** with one stable sort per key from the last key to the first.
   NULLs come first in ascending order and last in descending order.
8. **DISTINCT** keeps the first copy of each output row; **LIMIT/OFFSET**
   slices the list.

`EXPLAIN SELECT ...` returns the same pipeline as text without running it.

## 7. UPDATE and DELETE

Both use the evaluator for WHERE. `SET` expressions are computed from the old
row, so `SET a = b, b = a` swaps the two values. Assigning a FLOAT expression
to an INT column is a semantic error; `ROUND(x)` returns an INT.

## 8. Transactions and concurrency (E3) in Phase 2

* A SELECT inside `BEGIN` takes a shared lock on every table it reads, in
  alphabetical order. A fixed lock order is the "resource ordering" way to
  prevent circular waits between two statements.
* Writes still take an exclusive table lock and an exclusive row lock.
* Waiting uses `threading.Condition`; the wait-for graph detects cycles and
  the youngest transaction (largest id) is rolled back as the victim.
* `examples/transaction_demo.py` prints the lock table and the wait-for graph
  while these situations happen.

## 9. Phase 1 bugs fixed while starting Phase 2

| Bug | Effect in Phase 1 | Fix |
|---|---|---|
| `HashIndex` had no `delete` | DELETE crashed with AttributeError once a hash index existed, after the row was already removed and with the transaction left open | `HashIndex.delete`; undo is recorded right after each storage change; unexpected errors roll back |
| INSERT did not update indexes | rows inserted after an index existed were invisible to indexed lookups | `IndexManager.insert_row` called from INSERT |
| NULL in a range predicate | `age >= 18` raised TypeError when a row had NULL age; NULL keys crashed the B+Tree | NULL-safe comparison; NULL keys are not stored in the B+Tree |
| INSERT with a column list | rows missed the unlisted columns and were rejected by the codec | unlisted columns are set to NULL |
| EXPLAIN tokens | a comment before EXPLAIN produced wrong tokens | tokens are taken after the EXPLAIN keyword |

## 10. Limitations

Subqueries, UNION, views, RIGHT/FULL joins, window functions,
INSERT ... SELECT, CAST, dates and composite keys are not supported.
Intermediate rows are kept in memory. Joined tables are always scanned; only
the FROM table can use an index. LIKE is case-sensitive.
