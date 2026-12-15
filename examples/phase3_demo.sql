-- Use a fresh database. The semicolon in the name is data.
CREATE TABLE teams (id INT PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE members (id INT PRIMARY KEY, team INT, name TEXT NOT NULL, score INT);
INSERT INTO teams VALUES (1,'Robotics'),(2,'Design');
INSERT INTO members VALUES (1,1,'Asha; lead',90),(2,1,'Meera',80),(3,2,'Rohan',70);
ALTER TABLE members ADD COLUMN note TEXT;
SHOW TABLES;
DESCRIBE members;
EXPLAIN ANALYZE SELECT name FROM members WHERE score >= 80;
CREATE INDEX scores ON members (score) USING BTREE;
CREATE INDEX people ON members (name) USING HASH;
SHOW INDEXES FROM members;
EXPLAIN ANALYZE SELECT name FROM members WHERE score >= 80;
EXPLAIN ANALYZE SELECT id FROM members WHERE name = 'Meera';
BEGIN;
UPDATE members SET score = score + 5 WHERE id = 2;
END TRANSACTION;
BEGIN;
DELETE FROM members WHERE id = 1;
ROLLBACK;
SELECT t.title, COUNT(m.id) AS people, AVG(m.score) AS mean_score
FROM teams t LEFT JOIN members m ON t.id = m.team
GROUP BY t.title ORDER BY people DESC;
