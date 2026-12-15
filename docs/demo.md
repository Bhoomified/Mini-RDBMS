# Five-minute demonstration

1. **0:00–1:00** Start minirdb-web from an empty working directory. Open http://127.0.0.1:8765 and choose Create demo data. Select adults returns Alice. Check the students schema.
2. **1:00–2:00** Click Explain. Follow the moving marker through the original Engine walkthrough. The transaction manager checks locks before the optimizer chooses the scan. Storage reports no row reads for plain EXPLAIN.
3. **2:00–3:00** Paste the script below and click Run SQL. The optimizer selects the ages index. ANALYZE reports actual record fetches.
4. **3:00–4:00** Click Begin. Run UPDATE students SET age = 21 WHERE id = 1, then Rollback. Select adults shows Alice at age 20. Open another browser tab for an independent session.
5. **4:00–5:00** Choose Create company data then Explain a JOIN. Identify the join strategy and grouping stages. Click JOIN to see the actual rows.

```sql
CREATE INDEX ages ON students (age) USING BTREE;
EXPLAIN ANALYZE SELECT * FROM students WHERE age >= 18;
```

For the longer CLI demonstration, run [phase3_demo.sql](../examples/phase3_demo.sql) against a fresh database. Robotics has two people and a mean of 87.5 after the commit and rollback.
