# Five-minute demonstration

1. **0:00–1:00** Start minirdb-web. Create a fresh database with + Database. Paste [phase3_demo.sql](../examples/phase3_demo.sql) and click Run script. All 20 statements should finish. The semicolon in Asha's name survives.
2. **1:00–2:00** Choose the last SELECT. Inspect E1 tokens and AST, then E2. The left join groups three members into two teams. Robotics has two people and a mean of 87.5. Compare statements 8 and 12 for the same score predicate before and after the B+ tree.
3. **2:00–3:00** Expand members, browse it and inspect Indexes. Open E4 and choose a members page. Identify a RID and its slot offset, then compare heap pages with whole-file physical pages. Inspect the last WAL sequence.
4. **3:00–4:00** In a new tab run the script below. E3 shows the table X lock and an undo entry. In another tab try SELECT * FROM members. The read waits and times out after three seconds. Return to the writer and click Rollback. Rerun the read. Meera has 85. Run Two-session deadlock to show the separate wait graph and victim.
5. **4:00–5:00** Run Index benchmark with 1000 rows. Compare examined rows and median times for each matching predicate. Restart the server from the same directory, select the same database and browse members. All three rows remain. To repeat the script, use a new name.

```sql
BEGIN;
UPDATE members SET score = 0 WHERE id = 2;
```
