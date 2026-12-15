# Execution and local API

CLI and HTTP call Session.execute or Session.batch. Each Session owns a StatementExecutor and its transaction reference. A Database owns shared engines. The parser builds a statement, then the executor takes schema and table locks before catalog checks and row access. The query engine evaluates expressions and returns column metadata separately from rows. Writes register undo and update indexes. Commit publishes only for mutations. See [implementation decisions](phase3_implementation.md).

## Studio HTTP contract

POST JSON objects to /api/ followed by a route below. Create a tab with sessions and supply its returned session string on later calls. Requests without a session use the legacy default connection. Each tab has a request mutex. The registry mutex only protects tab lookup and changes. Inactive non-default sessions are reclaimed on requests after 30 minutes. Closing rolls back. A switch opens the target session then closes the prior one.

| Route | Input and output |
| --- | --- |
| databases | Available names and default |
| create, sessions | database name, returns new session on a new or existing file respectively |
| close | Release tab and roll back pending work |
| query, batch | sql string. Batch returns results through first error and completed count |
| table, plan | table identifier for SELECT *, or sql for EXPLAIN |
| schema, indexes | Column/index metadata or index nodes |
| status, transactions, locks, waits | Current session state plus shared transaction snapshot |
| storage, pages, wal | Same storage snapshot with file, heap and WAL details |
| demo2, benchmark, lab | Company sample, isolated size of 10–10000 rows, or isolated deadlock |

Read-only inspection routes also accept GET with session in the query string. Query outcomes include ok, sql, statement, value, rows, columns, affected, trace, metrics, state, transaction and error. Positions are relative to the individual trimmed SQL statement. Invalid requests and failed SQL return HTTP 400. The body limit is 1 MB. Tabs share one process-local handle per name. The default handle stays open until shutdown. A closed or stale default handle requires a server restart.

E1 and E2 are statement snapshots. E3, E4 and index views read current state. Pending heap changes are visible only to their owner through inspection. Physical file size tracks the published file. Lock state and transaction events are shared for teaching.
