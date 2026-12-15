# Mini RDBMS

**Mini Relational Database Management System with Query Processing, Transaction Management and Physical Storage Support**

A SQL result hides the decisions that produced it. This undergraduate project lets you follow a statement from source text to record locations, compare access paths, and watch two transactions contend for locks. The engine, CLI and localhost server use the Python standard library. The browser uses HTML, CSS and vanilla JavaScript.

## Run on localhost

Open a terminal in the Mini-RDBMS folder and run one command with Python 3.10+ on macOS or Linux.

```sh
python3 web.py
```

Open [http://localhost:8765/](http://localhost:8765/). No pip install, virtual environment or test run is required. Keep the terminal open while using the app. Press Ctrl+C to stop it.

The default database is **data/minirdb.db** under the current working directory. Start in the same folder each time to reopen it. Use one application at a time per database file.

For the optional command-line shell, run `python3 main.py --database data/exercise.db`. Enter SQL on one line and type EXIT to quit. For the demo use a fresh database with `python3 main.py --database data/demo.db examples/phase3_demo.sql`.

Script files support multiline SQL. Commands on one interactive line can contain several statements. The first error stops a batch. Earlier commits remain. Use a new database for demos. The historical Phase 2 script drops its own example tables.

## SQL workspace

![Mini RDBMS pastel SQL workspace and four engine walkthrough cards](docs/web-preview.png)

- Use **Create demo data** for students or **Create company data** for the JOIN examples. Each browser tab has a separate session on the default database.
- **Run SQL** runs one statement or a script. Begin, Commit, End and Rollback use the same session. The Database sidebar refreshes after SQL.
- Use **Explain** on a single SELECT or type EXPLAIN and click **Run SQL**. The original Engine walkthrough cards automatically replay parsing, transaction locks, optimizer selection and storage access. Plain EXPLAIN plans only. Type EXPLAIN ANALYZE SELECT to see measured fetches and rows.
- The database manager, detailed inspection and labs remain available through the [local API](docs/architecture.md). Choose an existing database or + New database… in the Database dropdown. Finish active transactions before switching. End commits like Commit.
- [Five-minute walkthrough](docs/demo.md) · [Viva guide](docs/viva_guide.md) · [Decisions and tests](docs/phase3_implementation.md) · [Recovery audit](docs/repository_audit.md)

## SQL surface

See the [grammar](docs/sql_grammar.ebnf). Identifiers are case-sensitive. Quote strings with single quotes and double an embedded quote. Line and block comments are accepted.

```sql
CREATE TABLE IF NOT EXISTS scores (id INT PRIMARY KEY, mark FLOAT, note TEXT);
INSERT INTO scores VALUES (1, 8.5, 'one; two'), (2, 6, NULL);
CREATE INDEX marks ON scores (mark) USING BTREE;
BEGIN;
UPDATE scores SET mark = mark + 1 WHERE id = 2;
END;
EXPLAIN ANALYZE SELECT * FROM scores WHERE mark >= 8 ORDER BY mark;
```

The dialect includes INT, FLOAT, TEXT, BOOL, NOT NULL, one primary key, nullable non-key ALTER TABLE ADD COLUMN, DROP TABLE/INDEX with optional IF EXISTS, CREATE INDEX USING HASH or BTREE, SHOW TABLES, DESCRIBE, SHOW INDEXES [FROM table], multi-row INSERT, UPDATE, DELETE and SELECT. Queries support arithmetic, comparisons, Boolean expressions, IS NULL, IN, BETWEEN, LIKE, DISTINCT, INNER/LEFT/CROSS joins, GROUP BY, HAVING, COUNT/SUM/AVG/MIN/MAX, ORDER BY and LIMIT with OFFSET.

## Architecture and source map

| Directory under src/mini_rdbms | Responsibility |
| --- | --- |
| parser, common | E1 scans positioned tokens, builds typed syntax trees and resolves names and types against catalog metadata. |
| optimizer, query | E2 chooses explicit hash equality, B+ equality, B+ range or a scan. It rechecks the full predicate. An equijoin can use hashing, other joins use nested loops. |
| transactions | E3 tracks transaction state, S/X locks, reverse undo and a wait-for graph. |
| storage | E4 owns the catalog, binary codec, heap, slotted pages, physical file and WAL. |
| integration, execution | Database shares engines across sessions. StatementExecutor coordinates validation, locking, execution and commit. Manager and labs support the local API. |
| main.py, web.py, static | CLI, HTTP adapter and pastel web interface. |

The root also contains tests/unit, tests/integration, examples, benchmarks and docs. [API and architecture](docs/architecture.md) describes the session routes.

### Transaction and persistence boundaries

BEGIN enters ACTIVE. COMMIT, END or END TRANSACTION commits. ROLLBACK aborts. Both routes return to IDLE. Any SQL error during an explicit transaction aborts all of it, including syntax and validation errors. Nested BEGIN and transactional DDL are rejected. Standalone writes auto-commit. Readers take shared table locks. Writers lock before reading candidates. Locks last to transaction end, with a three-second conflict timeout and youngest-cycle-member victim selection. A condition serializes statement work per database and releases its guard when waiting. Durable databases allow one writer because a commit serializes the entire image. Other processes can hold stale snapshots. A file lock and version check reject conflicting or stale publication. Reopen stale handles.

A 4096-byte superblock stores a SHA-256 digest of the binary payload. Logical heap pages contain a header, slot directory and schema-encoded rows. Stable logical record IDs map to page and slot. Each commit syncs a temporary image, appends and syncs WAL page images and COMMIT, then atomically replaces the database and syncs its directory before clearing the log. Opening validates and replays committed images. [Storage details](docs/storage_format.md)

## Measurements and limits

The isolated lab inserts keys 0 through 999 and compares identical predicates before and after each index. Five timed SQL executions include parsing through statement completion. Each result is checked for equality. One Python 3.12 Linux run produced these medians in milliseconds. Construction includes CREATE INDEX and is excluded from query times.

| Predicate | Path | Rows examined | Rows returned | Median ms | Build ms |
| --- | --- | ---: | ---: | ---: | ---: |
| k = 500 | Scan | 1000 | 1 | 2.2095 | — |
| k = 500 | Hash | 1 | 1 | 0.1313 | 1.4074 |
| k >= 900 | Scan | 1000 | 100 | 1.8837 | — |
| k >= 900 | B+ range | 100 | 100 | 0.4456 | 3.3452 |

Timings vary with hardware, load and selectivity. The planner uses fixed priorities and rough estimates. No automatic secondary indexes are created. Full-image writes, in-memory results and index rebuilding on reopen suit small datasets. Records must fit one heap page. No foreign keys, subqueries, savepoints, MVCC or transactional DDL. This is a local educational tool without authentication, production isolation guarantees or full ARIES recovery. Keep it on localhost.
