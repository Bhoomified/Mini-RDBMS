"""SQL keyword dictionary used by the lexer."""

KEYWORDS = {
    keyword: keyword
    for keyword in (
        # Phase 1 keywords
        "SELECT","FROM","WHERE","AND","CREATE","TABLE","INDEX","INSERT","INTO","ON",
        "VALUES","UPDATE","SET","DELETE","BEGIN","TRANSACTION",
        "COMMIT","ROLLBACK","EXPLAIN","PRIMARY","KEY","NOT","NULL",
        "INT","INTEGER","FLOAT","REAL","TEXT","BOOL","BOOLEAN","USING","HASH","BTREE","TRUE","FALSE",
        # Phase 2 keywords: boolean logic and special predicates
        "OR","IS","IN","BETWEEN","LIKE",
        # Phase 2 keywords: query clauses
        "AS","DISTINCT","GROUP","BY","HAVING","ORDER","ASC","DESC","LIMIT","OFFSET",
        # Phase 2 keywords: joins and DROP
        "JOIN","INNER","LEFT","OUTER","CROSS","DROP","IF","EXISTS",
)
}
