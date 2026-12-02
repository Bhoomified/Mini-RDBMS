import unittest

from mini_rdbms.parser.lexer import Lexer
from mini_rdbms.parser.tokens import TokenType


def kinds(sql: str):
    return [(token.token_type, token.value) for token in Lexer(sql).tokenize()[:-1]]


class LexerPhase2Test(unittest.TestCase):
    def test_qualified_column_uses_dot_token(self) -> None:
        self.assertEqual(
            kinds("e.salary"),
            [(TokenType.IDENTIFIER, "e"), (TokenType.DOT, "."), (TokenType.IDENTIFIER, "salary")],
        )

    def test_float_is_not_split_by_dot(self) -> None:
        self.assertEqual(kinds("4.5"), [(TokenType.FLOAT, 4.5)])

    def test_phase2_keywords_are_case_insensitive(self) -> None:
        values = [value for _kind, value in kinds("group by having order desc limit join left")]
        self.assertEqual(values, ["GROUP", "BY", "HAVING", "ORDER", "DESC", "LIMIT", "JOIN", "LEFT"])

    def test_modulo_operator(self) -> None:
        self.assertEqual(kinds("id % 2"), [
            (TokenType.IDENTIFIER, "id"), (TokenType.OPERATOR, "%"), (TokenType.INTEGER, 2),
        ])

    def test_aggregate_names_stay_identifiers(self) -> None:
        # COUNT, SUM, AVG ... are function names, not reserved words.
        self.assertEqual(kinds("COUNT(*)")[0], (TokenType.IDENTIFIER, "COUNT"))


if __name__ == "__main__":
    unittest.main()
