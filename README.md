# Mini RDBMS Rebuild

A relational database engine built from scratch in pure Python (standard library only): SQL lexer, parser, semantic checks, query planner, indexes, transactions, locking, binary storage, WAL and recovery. No SQLite, no ORM, no parser library.

> College mini-project, not a production database. Readable algorithms and explicit data flow over completeness.

---

## 1. Quick start

**Requirements:** Python 3.10+ (project metadata). Validated on Python 3.9.6.

Run everything from inside `MiniRDBMS_Rebuild/`.

### 1.1 Setup

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --editable .
```

**Windows (PowerShell)**

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --editable .
```

If PowerShell blocks activation, run this once in the same window and activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

**Windows (Command Prompt)**

```bat
py -m venv .venv
.venv\Scripts\activate.bat
python -m pip install --editable .
```

### 1.2 Run the app

After installation, from any directory:

```bash
minirdb          # interactive CLI shell
minirdb-web      # local web GUI
```

Without installation, from the project directory:

| Action | macOS / Linux | Windows |
|---|---|---|
| CLI shell | `python3 main.py` | `python main.py` |
| Web GUI | `python3 web.py` | `python web.py` |

Web GUI opens at <http://127.0.0.1:8000> (SQL execution, `EXPLAIN`, transaction buttons, result tables, schema and index views, same database file as the CLI).

### 1.3 Run SQL scripts and demos

These work the same on every OS (use `python3` on macOS/Linux if `python` is not available):

```bash
python main.py --database data/minirdb.db examples/demo.sql
python main.py --database data/phase2_demo.db examples/phase2_demo.sql
python examples/transaction_demo.py
```

The default database file is `data/minirdb.db`. Use `--database` to pick another path.

### 1.4 Run tests (122 tests)

**macOS / Linux**

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

**Windows (PowerShell)**

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

**Windows (Command Prompt)**

```bat
set PYTHONPATH=src
python -m unittest discover -s tests -v
```

### 1.5 Run benchmarks

**macOS / Linux**

```bash
PYTHONPATH=src python benchmarks/benchmark.py
PYTHONPATH=src python benchmarks/benchmark_phase2.py
```

**Windows (PowerShell)**

```powershell
$env:PYTHONPATH = "src"
python benchmarks/benchmark.py
python benchmarks/benchmark_phase2.py
```

**Windows (Command Prompt)**

```bat
set PYTHONPATH=src
python benchmarks/benchmark.py
python benchmarks/benchmark_phase2.py
```

`benchmark.py` inserts 10,000 rows and times indexed lookup vs full scan. `benchmark_phase2.py` compares hash join vs nested-loop join and times GROUP BY, ORDER BY + LIMIT, and OR/IN filters. Results depend on hardware, Python version and workload.

---

## 2. Problem statement

Database systems combine language processing, data structures, storage management, integrity rules and concurrency control. This project implements a small integrated system that demonstrates all of these in a form that can be inspected and explained in a project review.

## 3. Objectives

- Accept a documented SQL subset.
- Tokenize and parse SQL into an abstract syntax tree.
- Validate statements against catalog metadata.
- Select full-scan or indexed access paths.
- Enforce basic type and key constraints.
- Support transactions, rollback, locking and deadlock detection.
- Store records using binary encodings and slotted pages.
- Persist database state and recover committed WAL images.
- Provide tests, demonstrations and repeatable benchmarks.
- Phase 2: run a complete single-statement query language (expressions, joins, grouping, aggregates, sorting, limits) on the same binary storage.

## 4. Technology stack

- Python 3.10 or newer
- Standard library only: `dataclasses`, `enum`, `struct`, `threading`, `argparse`, `unittest`
- No SQLite, SQLAlchemy, ORM, pickle, JSON database files or parser library

## 5. Architecture

```text
SQL text
  -> Lexer
  -> recursive-descent Parser
  -> AST
  -> SemanticAnalyzer + Catalog (+ Scope for names)
  -> Planner (index or full scan for the FROM table)
  -> QueryEngine pipeline (Phase 2): scan -> join -> filter -> group
     -> having -> project -> sort -> distinct -> limit
  -> StorageEngine / IndexManager
  -> Result
```

`Database` owns the shared catalog, storage, index, WAL and transaction components. Each `Session` owns its transaction state and statement executor. See `docs/architecture.md` for the data flow.

## 6. Four primary engines

| Engine | Where | What it does |
|---|---|---|
| **E1 Query parsing** | `parser/` | Lexer with source positions, recursive-descent parser producing AST dataclasses, semantic validation of names, types and constraints. |
| **E2 Query optimization** | `optimizer/` | Planner picks full scan, hash lookup, B+Tree equality or B+Tree range. Executor fetches candidates and evaluates every remaining predicate. |
| **E3 Transactions and concurrency** | `transactions/` | Transaction state, reverse-order undo, shared/exclusive table locks, `Condition` waiting, wait-for graph cycle detection. |
| **E4 Storage and integrity** | `storage/` | Schema-driven binary records, fixed and slotted pages, heap files, catalog, binary DB image, WAL. Validates types, NULLability and primary-key uniqueness before writes. |

## 7. Project structure

```text
MiniRDBMS_Rebuild/
├── src/mini_rdbms/
│   ├── common/          # Errors, Result, shared types and protocols
│   ├── parser/          # Tokens, lexer, grammar, AST, parser, semantics
│   ├── storage/         # Codec, pages, heap, catalog, WAL, persistence
│   ├── optimizer/       # Hash index, B+Tree, planner, executor
│   ├── transactions/    # Undo, locks, wait-for graph, manager
│   ├── query/           # Phase 2: evaluator, operators, query engine
│   ├── execution/       # SQL statement executor
│   └── integration/     # Database and Session
├── tests/
│   ├── unit/
│   └── integration/
├── docs/
├── benchmarks/
├── examples/
├── data/
├── pyproject.toml
└── main.py
```

## 8. Supported SQL grammar

```sql
CREATE TABLE table_name (
    column_name INT|FLOAT|TEXT|BOOL [NOT NULL] [PRIMARY KEY],
    ...
);

CREATE INDEX index_name ON table_name (column_name)
    [USING HASH|BTREE];

INSERT INTO table_name [(column, ...)]
    VALUES (value, ...), (value, ...);

SELECT [DISTINCT] *|expression [AS name], ...
    FROM table [alias]
    [[INNER] JOIN | LEFT [OUTER] JOIN table [alias] ON condition | CROSS JOIN table] ...
    [WHERE condition]
    [GROUP BY expression, ...]
    [HAVING condition]
    [ORDER BY expression [ASC|DESC], ...]
    [LIMIT n [OFFSET m]];

UPDATE table_name SET column = expression [, ...]
    [WHERE condition];

DELETE FROM table_name
    [WHERE condition];

DROP TABLE [IF EXISTS] table_name;
DROP INDEX [IF EXISTS] index_name;

BEGIN [TRANSACTION];
COMMIT;
ROLLBACK;
EXPLAIN statement;
```

**Expressions and conditions (Phase 2):**

- Logic: `AND`, `OR`, `NOT`
- Comparison: `=`, `!=`, `<>`, `<`, `<=`, `>`, `>=`
- Arithmetic: `+ - * / %`
- Predicates: `IS [NOT] NULL`, `[NOT] IN (...)`, `[NOT] BETWEEN ... AND ...`, `[NOT] LIKE` (`%` any text, `_` one char, case-sensitive)
- Qualified names such as `e.salary`
- Aggregates: `COUNT(*)`, `COUNT([DISTINCT] x)`, `SUM`, `AVG`, `MIN`, `MAX`
- Scalar functions: `UPPER`, `LOWER`, `LENGTH`, `ABS`, `ROUND`, `COALESCE`
- Literals: integers (also negative), floats, strings, `NULL`, `TRUE`, `FALSE`

Authoritative grammar: `docs/sql_grammar.ebnf`. Phase 2 details: `docs/phase2_query_engine.md`.

**Not supported:** subqueries, `UNION`, views, `RIGHT`/`FULL` joins, window functions, `INSERT ... SELECT`, `CAST`, date types, multi-column keys.

## 9. Lexer, parser and AST

The lexer scans left to right with anchored regular expressions (identifiers, numbers, strings with doubled-quote escaping, operators, punctuation, comments). Bad characters and unterminated strings raise position-aware `LexicalError`s. The parser is handwritten recursive descent, one method per major grammar rule, and builds typed dataclasses rather than passing raw SQL around.

```sql
SELECT name FROM students WHERE age >= 18 AND id = 5;
```

```text
SelectStatement(
  table="students",
  columns=("name",),
  conditions=(
    Condition(column="age", operator=">=", value=18),
    Condition(column="id", operator="=", value=5),
  ),
)
```

Phase 2 keeps the full expression tree, e.g. `WHERE salary > 70000 OR name LIKE 'A%'`:

```text
BinaryOp("OR",
  BinaryOp(">", ColumnRef("salary"), Literal(70000)),
  Like(ColumnRef("name"), Literal("A%")))
```

`EXPLAIN` prints the tokens, AST, semantic result, chosen access plan and (Phase 2) the full operator pipeline.

## 10. Indexing and access paths

- **B+Tree:** bounded internal nodes, linked leaves, duplicate-key RID sets, splits, deletion with redistribution and merging, root shrinking. Equality descends root to leaf; ranges walk linked leaves.
- **Hash index:** dictionary of value to RID set, equality only.
- **Full scan:** always available, visits every record, preserves stable order.
- **Indexed lookup:** index produces candidate RIDs, then the executor still evaluates all residual conditions, so an index never changes query results. `UPDATE` and `DELETE` use the same mechanism.
- Index definitions are persisted and rebuilt when the database reopens.

## 11. Transactions and locking

- `BEGIN` starts a transaction; writes register undo callbacks.
- `COMMIT` releases locks and persists the image (durable databases).
- `ROLLBACK` runs undo callbacks in reverse order and releases locks. Indexes are rebuilt from restored rows.
- Standalone DML runs in an automatic transaction, so a failed statement leaves no partial writes. Multi-row inserts prevalidate primary-key conflicts. An error inside an explicit transaction rolls back the whole transaction.
- A session closing with an open transaction rolls it back.
- **Locks:** shared and exclusive table locks via `threading.Lock` and `Condition` (waiters sleep, no busy-loop). Row updates/deletes also take an exclusive row lock. Shared-to-exclusive upgrade works when no other reader holds the resource.
- **Deadlocks:** wait-for graph cycle detection. The largest transaction ID becomes the victim, is rolled back outside the condition lock, and waiters are woken.

## 12. Storage, WAL and recovery

- **Pages:** `PageManager` reads and writes exactly 4096-byte pages. The file starts with a page-framed superblock (payload length + checksum), followed by payload pages holding each table's schema, slotted-page images, RID-to-page/slot maps and index definitions.
- **Slotted pages:** header, slot directory at the front, record data packed from the end. Deleted slots are reused; updates can relocate a record while keeping its logical RID.
- **Heap file:** allocates slotted pages on insert, keeps the RID-to-location map, scans in RID order.
- **Record encoding (`RecordCodec`):** NULL bitmap followed by typed values using `struct` and UTF-8.
  - `INT`: signed 64-bit
  - `FLOAT`: 64-bit float
  - `BOOL`: one byte
  - `TEXT`: 32-bit byte length + UTF-8 bytes
  - Invalid types, bad NULLs, malformed records and trailing bytes are rejected.
- **WAL:** binary records with magic value, transaction ID, type (`BEGIN`, `PAGE_IMAGE`, `COMMIT`), page ID, payload length, payload and CRC32. Commit appends each page as an image, writes a commit record, flushes the WAL, then applies pages through `PageManager`. Startup replays the last committed image if the swap was interrupted. Tests cover committed, uncommitted and subprocess-exit recovery.

This is a simplified redo mechanism, not full ARIES. There is no checkpointing or page replacement policy.

## 13. Error handling

Expected failures use the hierarchy in `common/errors.py`: lexical, syntax, semantic, constraint, storage, transaction, deadlock and recovery errors. Integration boundaries return `Result` objects holding either a value or a domain error.

## 14. Test coverage

The 122 tests cover common contracts, lexer errors and positions, parser ASTs, semantic validation, record encoding, pages, heap relocation, hash indexes, B+Tree splits and ranges, transactions, locking, persistence, WAL recovery, indexed execution, the CLI, and in Phase 2 the expression evaluator, three-valued logic, joins, grouping, aggregates, sorting, EXPLAIN pipelines, DROP, the web API and the transaction demo.

## 15. Implementation status

Implemented and tested:

- SQL lexer, parser, AST, grammar and semantic validation
- Binary records, fixed pages, slotted pages, heap relocation
- Hash indexes and node-based B+Tree insertion/range lookup
- Query planning, indexed SELECT/UPDATE/DELETE candidates, `EXPLAIN`
- Transactions, undo logging, table locks, wait-for cycle detection
- Atomic standalone and multi-row DML, failed-transaction rollback, index restoration after rollback
- Binary persistence, index restoration, WAL commits and recovery
- Interactive and script-based CLI
- Phase 2: expressions with three-valued NULL logic; `OR`, `NOT`, `IN`, `BETWEEN`, `LIKE`, `IS NULL`; aliases and `DISTINCT`; `INNER`, `LEFT` and `CROSS` joins with hash-join or nested-loop choice; `GROUP BY`, `HAVING` and the five aggregates; multi-key `ORDER BY`; `LIMIT`/`OFFSET`; expressions in `UPDATE ... SET`; `DROP TABLE`/`DROP INDEX`; EXPLAIN pipelines; narrated transaction demo
- Phase 2 also fixed Phase 1 bugs: DELETE on a table with a hash index, INSERT not updating existing indexes, NULL in range predicates, INSERT with a column list, and EXPLAIN tokens after a comment

## 16. Current limitations

- No cost-based optimization or selectivity modeling
- No transaction page overlays/write sets
- No buffer replacement, checkpoints or production-grade page management
- No fault injection at every filesystem write boundary
- Advanced SQL features listed as unsupported above
- Intermediate query rows are kept in memory (no spilling to disk)
- Joined tables use a full scan; only the FROM table can use an index
- Primary-key checks on INSERT still scan the table (Phase 1 behaviour)

## 17. More docs

`docs/rebuild_status.md`, `docs/architecture.md`, `docs/engine_design.md`, `docs/storage_format.md`, `docs/testing_and_performance.md`