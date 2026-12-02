-- Phase 2 demo: run with
--   python main.py --database data/phase2_demo.db examples/phase2_demo.sql
-- The DROP lines make the script safe to run again on the same .db file.

DROP TABLE IF EXISTS staff;
DROP TABLE IF EXISTS departments;

CREATE TABLE departments (
    dept_id INT PRIMARY KEY,
    dept_name TEXT NOT NULL,
    budget INT
);
INSERT INTO departments VALUES
    (1, 'AI', 500000), (2, 'Systems', 300000), (3, 'Data', 250000), (4, 'Design', NULL);

CREATE TABLE staff (
    emp_id INT PRIMARY KEY,
    name TEXT NOT NULL,
    dept_id INT,
    salary INT,
    rating FLOAT,
    active BOOL
);
INSERT INTO staff VALUES
    (101, 'Asha', 1, 85000, 4.8, TRUE),
    (102, 'Rohan', 2, 72000, 4.2, TRUE),
    (103, 'Meera', 1, 92000, 4.9, TRUE),
    (104, 'Kabir', 3, 68000, 4.0, FALSE),
    (105, 'Diya', 2, 78000, 4.5, TRUE),
    (106, 'Arjun', 3, 71000, NULL, TRUE),
    (107, 'Zoya', NULL, 60000, 3.9, TRUE);

-- 1. WHERE with OR, IN, BETWEEN, LIKE, IS NULL
SELECT name, salary FROM staff WHERE dept_id IN (1, 3) OR name LIKE 'Z%';
SELECT name FROM staff WHERE salary BETWEEN 70000 AND 80000;
SELECT name FROM staff WHERE rating IS NULL;

-- 2. Expressions and aliases
SELECT name, salary + 5000 AS new_salary, UPPER(name) AS shout FROM staff WHERE active = TRUE;

-- 3. Aggregates, GROUP BY, HAVING
SELECT COUNT(*) AS people, AVG(salary) AS avg_pay, MAX(salary) AS top FROM staff;
SELECT dept_id, COUNT(*) AS people, AVG(salary) AS avg_pay
    FROM staff WHERE dept_id IS NOT NULL
    GROUP BY dept_id HAVING COUNT(*) >= 2 ORDER BY avg_pay DESC;

-- 4. JOIN (hash join) and LEFT JOIN (keeps departments without staff)
SELECT s.name, d.dept_name FROM staff s JOIN departments d ON s.dept_id = d.dept_id ORDER BY s.name;
SELECT d.dept_name, COUNT(s.emp_id) AS people, SUM(s.salary) AS payroll
    FROM departments d LEFT JOIN staff s ON d.dept_id = s.dept_id
    GROUP BY d.dept_name ORDER BY payroll DESC;

-- 5. ORDER BY + LIMIT / OFFSET: top earners, then the next two
SELECT name, salary FROM staff ORDER BY salary DESC LIMIT 3;
SELECT name, salary FROM staff ORDER BY salary DESC LIMIT 2 OFFSET 3;

-- 6. DISTINCT
SELECT DISTINCT dept_id FROM staff ORDER BY dept_id;

-- 7. EXPLAIN shows the whole pipeline (nothing runs)
EXPLAIN SELECT d.dept_name, AVG(s.salary) AS avg_pay FROM staff s
    JOIN departments d ON s.dept_id = d.dept_id
    GROUP BY d.dept_name HAVING AVG(s.salary) > 70000 ORDER BY avg_pay DESC;

-- 8. UPDATE with an expression, inside a transaction, then ROLLBACK
BEGIN;
UPDATE staff SET salary = ROUND(salary * 1.1) WHERE dept_id = 1;
SELECT name, salary FROM staff WHERE dept_id = 1;
ROLLBACK;
SELECT name, salary FROM staff WHERE dept_id = 1;

-- 9. NULL logic: "= NULL" matches nothing, IS NULL is the right test
SELECT name FROM staff WHERE dept_id = NULL;
SELECT name FROM staff WHERE dept_id IS NULL;
