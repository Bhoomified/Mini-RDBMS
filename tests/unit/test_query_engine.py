"""Query engine tests built from AST nodes (the parser is tested separately)."""

import unittest

from mini_rdbms.integration.database import Database
from mini_rdbms.integration.session import Session
from mini_rdbms.parser.ast_nodes import (
    BinaryOp,
    ColumnRef,
    FunctionCall,
    JoinClause,
    Literal,
    OrderItem,
    SelectItem,
    SelectStatement,
    Star,
    TableRef,
)
from mini_rdbms.query.engine import QueryEngine

C = ColumnRef


def database() -> Database:
    db = Database()
    session = Session(db)
    session.execute("CREATE TABLE dept (id INT PRIMARY KEY, name TEXT)")
    session.execute("INSERT INTO dept VALUES (1, 'AI'), (2, 'Data'), (3, 'Empty')")
    session.execute("CREATE TABLE emp (id INT PRIMARY KEY, name TEXT, dept_id INT, salary INT)")
    session.execute(
        "INSERT INTO emp VALUES (1, 'Asha', 1, 85000), (2, 'Meera', 1, 92000), "
        "(3, 'Kabir', 2, 68000), (4, 'Nobody', NULL, 50000)"
    )
    return db


def run(db: Database, statement: SelectStatement):
    return QueryEngine(db.catalog, db.storage, db.indexes).run(statement)


class QueryEngineTest(unittest.TestCase):
    def test_group_by_with_count_and_avg(self) -> None:
        count = FunctionCall("COUNT", star=True)
        statement = SelectStatement(
            "emp", ("dept_id", "n", "pay"),
            items=(
                SelectItem(C("dept_id")),
                SelectItem(count, "n"),
                SelectItem(FunctionCall("AVG", (C("salary"),)), "pay"),
            ),
            group_by=(C("dept_id"),),
            having=BinaryOp(">", count, Literal(1)),
        )
        self.assertEqual(run(database(), statement).rows, [{"dept_id": 1, "n": 2, "pay": 88500.0}])

    def test_count_on_empty_input_returns_one_row(self) -> None:
        statement = SelectStatement(
            "emp", ("n",),
            items=(SelectItem(FunctionCall("COUNT", star=True), "n"),),
            where=BinaryOp(">", C("salary"), Literal(10**9)),
        )
        self.assertEqual(run(database(), statement).rows, [{"n": 0}])

    def test_inner_join_uses_hash_join(self) -> None:
        statement = SelectStatement(
            "emp", ("name", "dept"),
            items=(SelectItem(C("name", "e")), SelectItem(C("name", "d"), "dept")),
            table_alias="e",
            joins=(JoinClause("INNER", TableRef("dept", "d"), BinaryOp("=", C("dept_id", "e"), C("id", "d"))),),
            order_by=(OrderItem(C("name", "e")),),
        )
        result = run(database(), statement)
        self.assertEqual([row["dept"] for row in result.rows], ["AI", "Data", "AI"])
        self.assertIn("HASH JOIN", str(result.steps[1]))

    def test_left_join_keeps_unmatched_rows_with_nulls(self) -> None:
        statement = SelectStatement(
            "dept", ("name", "who"),
            items=(SelectItem(C("name", "d")), SelectItem(C("name", "e"), "who")),
            table_alias="d",
            joins=(JoinClause("LEFT", TableRef("emp", "e"), BinaryOp("=", C("id", "d"), C("dept_id", "e"))),),
            where=None,
        )
        rows = run(database(), statement).rows
        self.assertIn({"name": "Empty", "who": None}, rows)
        self.assertEqual(len(rows), 4)

    def test_order_by_desc_limit_offset(self) -> None:
        statement = SelectStatement(
            "emp", ("name",),
            items=(SelectItem(C("name")),),
            order_by=(OrderItem(C("salary"), descending=True),),
            limit=2, offset=1,
        )
        self.assertEqual(run(database(), statement).rows, [{"name": "Asha"}, {"name": "Kabir"}])

    def test_star_over_join_qualifies_repeated_names(self) -> None:
        statement = SelectStatement(
            "emp", ("*",), items=(SelectItem(Star()),), table_alias="e",
            joins=(JoinClause("INNER", TableRef("dept", "d"), BinaryOp("=", C("dept_id", "e"), C("id", "d"))),),
            limit=1,
        )
        self.assertEqual(list(run(database(), statement).rows[0]), ["id", "name", "dept_id", "salary", "d.id", "d.name"])

    def test_nulls_sort_first_ascending(self) -> None:
        statement = SelectStatement(
            "emp", ("dept_id",), items=(SelectItem(C("dept_id")),),
            order_by=(OrderItem(C("dept_id")),), distinct=True,
        )
        self.assertEqual([row["dept_id"] for row in run(database(), statement).rows], [None, 1, 2])


if __name__ == "__main__":
    unittest.main()
