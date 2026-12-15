"""Recursive-descent parser for the supported SQL grammar.

One method per grammar rule (see grammar.py). Phase 2 adds expressions with
operator precedence, SELECT clauses (DISTINCT, JOIN, GROUP BY, HAVING,
ORDER BY, LIMIT/OFFSET) and expressions in UPDATE SET and every WHERE.

Precedence, from weakest to strongest binding, is the order of the methods:
    OR  ->  AND  ->  NOT  ->  comparison / IS / IN / BETWEEN / LIKE
        ->  + -  ->  * / %  ->  unary -  ->  literal, column, function, ( )
so "a OR b AND c" is a OR (b AND c) and "1 + 2 * 3" is 1 + (2 * 3).
"""

from __future__ import annotations

from collections.abc import Sequence

from mini_rdbms.common.errors import ErrorPosition, SyntaxError
from mini_rdbms.common.types import DataType, Value

from .ast_nodes import (
    COMPARISON_OPERATORS,
    Between,
    BinaryOp,
    ColumnDefinition,
    ColumnRef,
    CatalogStatement,
    CreateIndexStatement,
    CreateTableStatement,
    DeleteStatement,
    DropStatement,
    ExplainStatement,
    FunctionCall,
    InList,
    InsertStatement,
    IsNull,
    JoinClause,
    Like,
    Literal,
    OrderItem,
    SelectItem,
    SelectStatement,
    Star,
    Statement,
    TableRef,
    TransactionStatement,
    UnaryOp,
    UpdateStatement,
    sargable_conditions,
    where_of,
)
from .ast_printer import display_name
from .tokens import Token, TokenType


class Parser:
    """Parse a sequence of lexer tokens into a typed AST."""

    def __init__(self, tokens: Sequence[Token]) -> None:
        self.tokens = list(tokens)
        self._index = 0

    def parse(self) -> Statement | ExplainStatement:
        """Parse one statement and require end-of-input."""
        statement = self.parse_statement()
        self._match(TokenType.SEMICOLON)
        if self._current().token_type is not TokenType.EOF:
            self._raise("unexpected text after the end of the statement")
        return statement

    def parse_statement(self) -> Statement | ExplainStatement:
        """Dispatch to the parser for the current statement keyword."""
        keyword = self._keyword_value()
        if self._match_keyword("END"):
            self._match_keyword("TRANSACTION")
            return TransactionStatement("COMMIT")
        if self._match_keyword("SHOW"):
            if self._match_keyword("TABLES"):
                return CatalogStatement("TABLES")
            self._expect_keyword("INDEXES")
            table = self._expect_identifier() if self._match_keyword("FROM") or self._match_keyword("ON") else None
            return CatalogStatement("INDEXES", table)
        if self._match_keyword("DESCRIBE"):
            return CatalogStatement("DESCRIBE", self._expect_identifier())
        if self._match_keyword("ALTER"):
            self._expect_keyword("TABLE")
            name = self._expect_identifier()
            self._expect_keyword("ADD")
            self._expect_keyword("COLUMN")
            return CatalogStatement("ADD", name, self._parse_column_definition())
        parsers = {
            "CREATE": self.parse_create,
            "INSERT": self.parse_insert,
            "SELECT": self.parse_select,
            "UPDATE": self.parse_update,
            "DELETE": self.parse_delete,
            "DROP": self.parse_drop,
            "BEGIN": self.parse_begin,
            "COMMIT": self.parse_commit,
            "ROLLBACK": self.parse_rollback,
            "EXPLAIN": self.parse_explain,
        }
        parser = parsers.get(keyword)
        if parser is None:
            self._raise("expected a SQL statement")
        return parser()

    def parse_create(self) -> Statement:
        self._expect_keyword("CREATE")
        if self._match_keyword("TABLE"):
            return self._parse_create_table_body()
        if self._match_keyword("INDEX"):
            return self._parse_create_index_body()
        self._raise("expected TABLE or INDEX after CREATE")

    def parse_insert(self) -> InsertStatement:
        self._expect_keyword("INSERT")
        self._expect_keyword("INTO")
        table = self._expect_identifier()
        columns = None
        if self._match(TokenType.LPAREN):
            columns = tuple(self._parse_identifier_list())
            self._expect(TokenType.RPAREN)
        self._expect_keyword("VALUES")
        values = [self._parse_value_tuple()]
        while self._match(TokenType.COMMA):
            values.append(self._parse_value_tuple())
        return InsertStatement(table, columns, tuple(values))

    # ------------------------------------------------------------------ SELECT
    def parse_select(self) -> SelectStatement:
        """SELECT [DISTINCT] list FROM table {join} [WHERE] [GROUP BY] [HAVING] [ORDER BY] [LIMIT]."""
        self._expect_keyword("SELECT")
        distinct = self._match_keyword("DISTINCT")
        items = self._parse_select_list()
        self._expect_keyword("FROM")
        base = self._parse_table_ref()
        joins = []
        while self._keyword_value() in {"JOIN", "INNER", "LEFT", "CROSS"}:
            joins.append(self._parse_join())
        where = self.parse_expression() if self._match_keyword("WHERE") else None
        group_by: tuple = ()
        if self._match_keyword("GROUP"):
            self._expect_keyword("BY")
            group_by = tuple(self._parse_expression_list())
        having = self.parse_expression() if self._match_keyword("HAVING") else None
        order_by: tuple = ()
        if self._match_keyword("ORDER"):
            self._expect_keyword("BY")
            order_by = tuple(self._parse_order_list())
        limit = offset = None
        if self._match_keyword("LIMIT"):
            limit = self._expect(TokenType.INTEGER).value
            if self._match_keyword("OFFSET"):
                offset = self._expect(TokenType.INTEGER).value

        # Phase 1 shape for simple lists: columns=("*",) or plain column names.
        simple = all(
            isinstance(item.expression, ColumnRef) and item.expression.table is None and item.alias is None
            for item in items
        ) or (len(items) == 1 and items[0].expression == Star())
        if simple and items[0].expression == Star():
            columns, kept_items = ("*",), ()
        elif simple:
            columns, kept_items = tuple(item.expression.name for item in items), ()
        else:
            columns = tuple(
                "*" if isinstance(item.expression, Star) else item.alias or display_name(item.expression)
                for item in items
            )
            kept_items = tuple(items)
        conditions, where = self._split_where(base.name, base.alias, where, bool(joins))
        return SelectStatement(
            base.name,
            columns,
            conditions,
            items=kept_items,
            where=where,
            distinct=distinct,
            table_alias=base.alias,
            joins=tuple(joins),
            group_by=group_by,
            having=having,
            order_by=order_by,
            limit=limit,
            offset=offset,
        )

    def _parse_select_list(self) -> list[SelectItem]:
        items = [self._parse_select_item()]
        while self._match(TokenType.COMMA):
            items.append(self._parse_select_item())
        return items

    def _parse_select_item(self) -> SelectItem:
        if self._match_operator("*"):
            return SelectItem(Star())
        token, following = self._current(), self._peek(1)
        if (
            token.token_type is TokenType.IDENTIFIER
            and following.token_type is TokenType.DOT
            and self._peek(2).token_type is TokenType.OPERATOR
            and self._peek(2).value == "*"
        ):
            self._index += 3
            return SelectItem(Star(token.value))
        expression = self.parse_expression()
        alias = None
        if self._match_keyword("AS"):
            alias = self._expect_identifier()
        elif self._current().token_type is TokenType.IDENTIFIER:
            alias = self._expect_identifier()  # SELECT salary pay  (AS is optional)
        return SelectItem(expression, alias)

    def _parse_table_ref(self) -> TableRef:
        name = self._expect_identifier()
        alias = None
        if self._match_keyword("AS"):
            alias = self._expect_identifier()
        elif self._current().token_type is TokenType.IDENTIFIER:
            alias = self._expect_identifier()
        return TableRef(name, alias)

    def _parse_join(self) -> JoinClause:
        if self._match_keyword("CROSS"):
            self._expect_keyword("JOIN")
            return JoinClause("CROSS", self._parse_table_ref(), None)
        kind = "INNER"
        if self._match_keyword("LEFT"):
            kind = "LEFT"
            self._match_keyword("OUTER")
        else:
            self._match_keyword("INNER")
        self._expect_keyword("JOIN")
        table = self._parse_table_ref()
        self._expect_keyword("ON")
        return JoinClause(kind, table, self.parse_expression())

    def _parse_order_list(self) -> list[OrderItem]:
        items = []
        while True:
            expression = self.parse_expression()
            descending = False
            if self._match_keyword("DESC"):
                descending = True
            else:
                self._match_keyword("ASC")
            items.append(OrderItem(expression, descending))
            if not self._match(TokenType.COMMA):
                return items

    @staticmethod
    def _split_where(table: str, alias: str | None, where, has_joins: bool):
        """Return (conditions, where) for SELECT/UPDATE/DELETE.

        conditions are the simple tests the planner may answer with an index.
        If they describe the whole WHERE exactly, where is dropped (Phase 1
        shape); otherwise the full expression is kept and checked per row.
        """
        if where is None:
            return (), None
        if has_joins:
            return (), where
        labels = {table} | ({alias} if alias else set())
        conditions = sargable_conditions(where, labels)
        rebuilt = where_of(SelectStatement(table, ("*",), conditions))
        return conditions, (None if rebuilt == where else where)

    # ------------------------------------------------------------------ UPDATE / DELETE
    def parse_update(self) -> UpdateStatement:
        self._expect_keyword("UPDATE")
        table = self._expect_identifier()
        self._expect_keyword("SET")
        assignments = [self._parse_assignment()]
        while self._match(TokenType.COMMA):
            assignments.append(self._parse_assignment())
        where = self.parse_expression() if self._match_keyword("WHERE") else None
        conditions, where = self._split_where(table, None, where, False)
        if all(isinstance(expression, Literal) for _name, expression in assignments):
            literal = tuple((name, expression.value) for name, expression in assignments)
            return UpdateStatement(table, literal, conditions, where=where)
        return UpdateStatement(table, (), conditions, set_expressions=tuple(assignments), where=where)

    def parse_delete(self) -> DeleteStatement:
        self._expect_keyword("DELETE")
        self._expect_keyword("FROM")
        table = self._expect_identifier()
        where = self.parse_expression() if self._match_keyword("WHERE") else None
        conditions, where = self._split_where(table, None, where, False)
        return DeleteStatement(table, conditions, where)

    def parse_drop(self) -> DropStatement:
        self._expect_keyword("DROP")
        kind = self._expect_keyword_value("TABLE", "INDEX")
        if_exists = False
        if self._match_keyword("IF"):
            self._expect_keyword("EXISTS")
            if_exists = True
        return DropStatement(kind, self._expect_identifier(), if_exists)

    def parse_begin(self) -> TransactionStatement:
        self._expect_keyword("BEGIN")
        self._match_keyword("TRANSACTION")
        return TransactionStatement("BEGIN")

    def parse_commit(self) -> TransactionStatement:
        self._expect_keyword("COMMIT")
        return TransactionStatement("COMMIT")

    def parse_rollback(self) -> TransactionStatement:
        self._expect_keyword("ROLLBACK")
        return TransactionStatement("ROLLBACK")

    def parse_explain(self) -> ExplainStatement:
        self._expect_keyword("EXPLAIN")
        analyze = self._match_keyword("ANALYZE")
        if analyze and self._keyword_value() != "SELECT":
            self._raise("EXPLAIN ANALYZE requires SELECT")
        return ExplainStatement(self.parse_statement(), analyze)

    # ------------------------------------------------------------------ expressions
    def parse_expression(self):
        """expression = or-expression"""
        return self._parse_or()

    def _parse_or(self):
        expression = self._parse_and()
        while self._match_keyword("OR"):
            expression = BinaryOp("OR", expression, self._parse_and())
        return expression

    def _parse_and(self):
        expression = self._parse_not()
        while self._match_keyword("AND"):
            expression = BinaryOp("AND", expression, self._parse_not())
        return expression

    def _parse_not(self):
        if self._match_keyword("NOT"):
            return UnaryOp("NOT", self._parse_not())
        return self._parse_predicate()

    def _parse_predicate(self):
        """additive followed by an optional comparison, IS, IN, BETWEEN or LIKE."""
        left = self._parse_additive()
        token = self._current()
        if token.token_type is TokenType.OPERATOR and token.value in COMPARISON_OPERATORS:
            self._index += 1
            return BinaryOp(token.value, left, self._parse_additive())
        if self._match_keyword("IS"):
            negated = self._match_keyword("NOT")
            self._expect_keyword("NULL")
            return IsNull(left, negated)
        negated = False
        if self._keyword_value() == "NOT" and self._peek(1).value in {"IN", "BETWEEN", "LIKE"}:
            self._index += 1
            negated = True
        if self._match_keyword("IN"):
            self._expect(TokenType.LPAREN)
            items = tuple(self._parse_expression_list())
            self._expect(TokenType.RPAREN)
            return InList(left, items, negated)
        if self._match_keyword("BETWEEN"):
            low = self._parse_additive()
            self._expect_keyword("AND")
            return Between(left, low, self._parse_additive(), negated)
        if self._match_keyword("LIKE"):
            return Like(left, self._parse_additive(), negated)
        if negated:
            self._raise("expected IN, BETWEEN or LIKE after NOT")
        return left

    def _parse_additive(self):
        expression = self._parse_multiplicative()
        while True:
            operator = self._match_operator_value("+", "-")
            if operator is None:
                return expression
            expression = BinaryOp(operator, expression, self._parse_multiplicative())

    def _parse_multiplicative(self):
        expression = self._parse_unary()
        while True:
            operator = self._match_operator_value("*", "/", "%")
            if operator is None:
                return expression
            expression = BinaryOp(operator, expression, self._parse_unary())

    def _parse_unary(self):
        if self._match_operator("-"):
            operand = self._parse_unary()
            if isinstance(operand, Literal) and type(operand.value) in {int, float}:
                return Literal(-operand.value)  # fold -5 into one literal
            return UnaryOp("-", operand)
        return self._parse_primary()

    def _parse_primary(self):
        token = self._current()
        if token.token_type is TokenType.LPAREN:
            self._index += 1
            expression = self.parse_expression()
            self._expect(TokenType.RPAREN)
            return expression
        if token.token_type is TokenType.IDENTIFIER:
            if self._peek(1).token_type is TokenType.LPAREN:
                return self._parse_function_call()
            self._index += 1
            if self._match(TokenType.DOT):
                return ColumnRef(self._expect_identifier(), token.value)
            return ColumnRef(token.value)
        if token.token_type in {TokenType.INTEGER, TokenType.FLOAT, TokenType.STRING} or (
            token.token_type is TokenType.KEYWORD and token.value in {"NULL", "TRUE", "FALSE"}
        ):
            return Literal(self._parse_value())
        self._raise("expected a value, column name, function call or (")

    def _parse_function_call(self) -> FunctionCall:
        name = self._expect_identifier().upper()
        self._expect(TokenType.LPAREN)
        if self._match_operator("*"):
            self._expect(TokenType.RPAREN)
            return FunctionCall(name, (), star=True)
        distinct = self._match_keyword("DISTINCT")
        arguments: tuple = ()
        if self._current().token_type is not TokenType.RPAREN:
            arguments = tuple(self._parse_expression_list())
        self._expect(TokenType.RPAREN)
        return FunctionCall(name, arguments, distinct)

    def _parse_expression_list(self) -> list:
        expressions = [self.parse_expression()]
        while self._match(TokenType.COMMA):
            expressions.append(self.parse_expression())
        return expressions

    # ------------------------------------------------------------------ Phase 1 pieces
    def _parse_create_table_body(self) -> CreateTableStatement:
        optional = self._match_keyword("IF")
        if optional:
            self._expect_keyword("NOT")
            self._expect_keyword("EXISTS")
        table = self._expect_identifier()
        self._expect(TokenType.LPAREN)
        columns = [self._parse_column_definition()]
        while self._match(TokenType.COMMA):
            columns.append(self._parse_column_definition())
        self._expect(TokenType.RPAREN)
        return CreateTableStatement(table, tuple(columns), optional)

    def _parse_create_index_body(self) -> CreateIndexStatement:
        name = self._expect_identifier()
        self._expect_keyword("ON")
        table = self._expect_identifier()
        self._expect(TokenType.LPAREN)
        column = self._expect_identifier()
        self._expect(TokenType.RPAREN)
        index_type = "HASH"
        if self._match_keyword("USING"):
            index_type = self._expect_keyword_value("HASH", "BTREE")
        return CreateIndexStatement(name, table, column, index_type)

    def _parse_column_definition(self) -> ColumnDefinition:
        name = self._expect_identifier()
        data_type = self._parse_data_type()
        nullable = True
        primary_key = False
        if self._match_keyword("NOT"):
            self._expect_keyword("NULL")
            nullable = False
        if self._match_keyword("PRIMARY"):
            self._expect_keyword("KEY")
            primary_key = True
            nullable = False
        return ColumnDefinition(name, data_type, nullable, primary_key)

    def _parse_data_type(self) -> DataType:
        value = self._expect_keyword_value(
            "INT", "INTEGER", "FLOAT", "REAL", "TEXT", "BOOL", "BOOLEAN"
        )
        return {
            "INT": DataType.INT,
            "INTEGER": DataType.INT,
            "FLOAT": DataType.FLOAT,
            "REAL": DataType.FLOAT,
            "TEXT": DataType.TEXT,
            "BOOL": DataType.BOOL,
            "BOOLEAN": DataType.BOOL,
        }[value]

    def _parse_identifier_list(self) -> list[str]:
        identifiers = [self._expect_identifier()]
        while self._match(TokenType.COMMA):
            identifiers.append(self._expect_identifier())
        return identifiers

    def _parse_value_tuple(self) -> tuple[Value, ...]:
        self._expect(TokenType.LPAREN)
        values = [self._parse_value()]
        while self._match(TokenType.COMMA):
            values.append(self._parse_value())
        self._expect(TokenType.RPAREN)
        return tuple(values)

    def _parse_assignment(self):
        """column = expression   (Phase 2: any expression, e.g. salary + 1000)"""
        column = self._expect_identifier()
        self._expect_operator("=")
        return column, self.parse_expression()

    def _parse_value(self) -> Value:
        token = self._current()
        if token.token_type is TokenType.OPERATOR and token.value == "-":
            number = self._peek(1)
            if number.token_type in {TokenType.INTEGER, TokenType.FLOAT}:
                self._index += 2
                return -number.value  # negative literal, e.g. VALUES (-5)
        if token.token_type in {
            TokenType.INTEGER,
            TokenType.FLOAT,
            TokenType.STRING,
        }:
            self._index += 1
            return token.value
        if token.token_type is TokenType.KEYWORD and token.value == "NULL":
            self._index += 1
            return None
        if token.token_type is TokenType.KEYWORD and token.value in {"TRUE", "FALSE"}:
            self._index += 1
            return token.value == "TRUE"
        self._raise("expected a literal value")

    # ------------------------------------------------------------------ token helpers
    def _current(self) -> Token:
        return self.tokens[min(self._index, len(self.tokens) - 1)]

    def _peek(self, distance: int) -> Token:
        return self.tokens[min(self._index + distance, len(self.tokens) - 1)]

    def _keyword_value(self) -> str | None:
        token = self._current()
        # Keep Phase 3 words legal as identifiers in older schemas.
        if token.token_type == TokenType.IDENTIFIER and token.value.upper() in {
            "END", "SHOW", "TABLES", "INDEXES", "DESCRIBE", "ALTER", "ADD", "COLUMN", "ANALYZE"
        }:
            return token.value.upper()
        return token.value if token.token_type is TokenType.KEYWORD else None

    def _expect_identifier(self) -> str:
        token = self._current()
        if token.token_type is not TokenType.IDENTIFIER:
            self._raise("expected an identifier")
        self._index += 1
        return token.value

    def _expect(self, token_type: TokenType) -> Token:
        token = self._current()
        if token.token_type is not token_type:
            self._raise(f"expected {token_type.value}")
        self._index += 1
        return token

    def _expect_keyword(self, keyword: str) -> None:
        if not self._match_keyword(keyword):
            self._raise(f"expected keyword {keyword}")

    def _expect_keyword_value(self, *keywords: str) -> str:
        token = self._current()
        if token.token_type is not TokenType.KEYWORD or token.value not in keywords:
            self._raise(f"expected one of {', '.join(keywords)}")
        self._index += 1
        return token.value

    def _expect_operator(self, operator: str) -> None:
        if not self._match_operator(operator):
            self._raise(f"expected operator {operator}")

    def _expect_operator_value(self, *operators: str) -> str:
        token = self._current()
        if token.token_type is not TokenType.OPERATOR or token.value not in operators:
            self._raise(f"expected one of {', '.join(operators)}")
        self._index += 1
        return token.value

    def _match(self, token_type: TokenType) -> bool:
        if self._current().token_type is token_type:
            self._index += 1
            return True
        return False

    def _match_keyword(self, keyword: str) -> bool:
        if self._keyword_value() == keyword:
            self._index += 1
            return True
        return False

    def _match_operator(self, operator: str) -> bool:
        token = self._current()
        if token.token_type is TokenType.OPERATOR and token.value == operator:
            self._index += 1
            return True
        return False

    def _match_operator_value(self, *operators: str) -> str | None:
        token = self._current()
        if token.token_type is TokenType.OPERATOR and token.value in operators:
            self._index += 1
            return token.value
        return None

    def _raise(self, message: str) -> None:
        token = self._current()
        found = "end of input" if token.token_type is TokenType.EOF else repr(token.value)
        raise SyntaxError(
            f"{message}, found {found}",
            position=ErrorPosition(
                offset=token.offset,
                line=token.line,
                column=token.column,
            ),
        )
