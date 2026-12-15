# Viva guide

## Follow a query

Try `EXPLAIN ANALYZE SELECT name FROM members WHERE score >= 80 ORDER BY name` after the demo.

1. Session passes SQL to StatementExecutor. Lexer recognizes strings, identifiers, keywords and operators with source positions. Recursive descent gives multiplication higher precedence than addition and AND higher precedence than OR. Parser builds dataclasses. SemanticAnalyzer resolves column references in Scope and rejects ambiguous names and invalid aggregate use.
2. The executor obtains a transaction, a shared schema lock and shared table access for this read. The catalog supplies types. With an explicit scores B+ tree, Planner picks BTREE_RANGE. Executor.candidate_ids follows the leaf chain starting at the lower bound. The engine fetches matching RIDs, rechecks the predicate, projects names and sorts. Plain EXPLAIN stops at description. ANALYZE returns measurements.
3. E3 releases implicit locks at completion. Inside BEGIN locks remain until COMMIT, END or ROLLBACK. The heap supplies decoded records. A read does not publish an image.

## Questions to rehearse

**Why keep the full WHERE expression?** An index on score can eliminate low scores, but a second condition on team still needs checking. Taking one side of an OR could exclude valid rows, so only safe conjuncts qualify.

**Why two indexes?** A hash table gives average constant-time equality access plus the cost of copying matching RIDs. Ordered B+ tree lookup descends through separator keys in logarithmic height. Leaves store key-to-RID sets and a next link, so a range continues across adjacent leaves. Inserts split overflowing nodes. Deletes borrow or merge. Sorting candidate RIDs adds work. The internal primary-key map enforces constraints independently of SQL access paths.

**What happens with NULL?** Ordinary comparisons with NULL are UNKNOWN. WHERE keeps only TRUE. IS NULL tests absence directly. COUNT(*) counts rows while COUNT(column) skips NULL. A left join supplies NULLs for missing right-side columns.

**How does a join work?** An equality between the two sides lets hash_join group right rows by key and probe with each left row. Expected work is proportional to input plus candidate matches. Residual predicates still apply. A non-equality uses nested_loop_join and may compare every pair. group_rows collects equal grouping keys. HAVING filters completed groups.

**What if a write fails?** A transaction stores inverse operations. An insert undoes by deleting its RID. A delete restores the row with its RID. An update restores the previous value. Undo runs backwards so repeated edits unwind correctly. Indexes rebuild from restored heaps. Even validation errors abort an open transaction.

**How can a deadlock occur?** A holds table one and needs two. B holds two and needs one. WaitForGraph traverses outgoing edges. Encountering an ancestor on the current search stack reveals the cycle. The highest ID loses. The lab uses an in-memory database so two writers can acquire different table locks.

**Why is a RID different from an offset?** A growing row can move. A logical RID resolves to a page and slot. Compaction changes offsets in the directory. The index still refers to the RID. A heap page ID belongs to a table. It is not a file page number.

**Why undo and redo?** Undo repairs live uncommitted changes. WAL redo repairs interruption after a committed image was logged but before publication finished. CRC32 checks individual payloads. SHA-256 checks the complete database payload. The file format and checkpoint ordering are in [storage format](storage_format.md).

**What would you improve next?** Incremental dirty-page checkpoints, bounded server-side result streaming and better statistics could reduce costs. Each requires new correctness tests. Current tests demonstrate specific cases, not a proof of serializability or full ACID compliance.
