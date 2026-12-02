"""Grammar implemented by parser.py (Phase 2: expressions and full SELECT)."""

GRAMMAR = r"""
statement       = create-table | create-index | insert | select | update
                | delete | drop | begin | commit | rollback | explain ;
create-table    = "CREATE", "TABLE", identifier, "(", column-definition,
                  { ",", column-definition }, ")" ;
column-definition = identifier, type-name, [ "NOT", "NULL" ],
                    [ "PRIMARY", "KEY" ] ;
create-index    = "CREATE", "INDEX", identifier, "ON", identifier, "(",
                  identifier, ")", [ "USING", index-type ] ;
insert          = "INSERT", "INTO", identifier, [ "(", identifier,
                  { ",", identifier }, ")" ], "VALUES", value-tuple,
                  { ",", value-tuple } ;

(* ---------- SELECT (extended in Phase 2) ---------- *)
select          = "SELECT", [ "DISTINCT" ], select-list,
                  "FROM", table-ref, { join },
                  [ where ], [ group-by ], [ having ],
                  [ order-by ], [ limit ] ;
select-list     = select-item, { ",", select-item } ;
select-item     = "*" | identifier, ".", "*"
                | expression, [ [ "AS" ], identifier ] ;
table-ref       = identifier, [ [ "AS" ], identifier ] ;
join            = [ "INNER" ], "JOIN", table-ref, "ON", expression
                | "LEFT", [ "OUTER" ], "JOIN", table-ref, "ON", expression
                | "CROSS", "JOIN", table-ref ;
where           = "WHERE", expression ;
group-by        = "GROUP", "BY", expression, { ",", expression } ;
having          = "HAVING", expression ;
order-by        = "ORDER", "BY", order-item, { ",", order-item } ;
order-item      = expression, [ "ASC" | "DESC" ] ;
limit           = "LIMIT", integer, [ "OFFSET", integer ] ;

update          = "UPDATE", identifier, "SET", assignment,
                  { ",", assignment }, [ where ] ;
delete          = "DELETE", "FROM", identifier, [ where ] ;
drop            = "DROP", ( "TABLE" | "INDEX" ), [ "IF", "EXISTS" ], identifier ;
assignment      = identifier, "=", expression ;

(* ---------- expressions (Phase 2), weakest binding first ---------- *)
expression      = or-expr ;
or-expr         = and-expr, { "OR", and-expr } ;
and-expr        = not-expr, { "AND", not-expr } ;
not-expr        = "NOT", not-expr | predicate ;
predicate       = additive, [ comparison-operator, additive
                            | "IS", [ "NOT" ], "NULL"
                            | [ "NOT" ], "IN", "(", expression,
                              { ",", expression }, ")"
                            | [ "NOT" ], "BETWEEN", additive, "AND", additive
                            | [ "NOT" ], "LIKE", additive ] ;
additive        = multiplicative, { ( "+" | "-" ), multiplicative } ;
multiplicative  = unary, { ( "*" | "/" | "%" ), unary } ;
unary           = "-", unary | primary ;
primary         = value | function-call | column-ref | "(", expression, ")" ;
function-call   = identifier, "(", [ "*" | [ "DISTINCT" ], expression,
                  { ",", expression } ], ")" ;
column-ref      = identifier, [ ".", identifier ] ;

value-tuple     = "(", value, { ",", value }, ")" ;
value           = [ "-" ], integer | [ "-" ], float | string
                | "NULL" | "TRUE" | "FALSE" ;
type-name       = "INT" | "INTEGER" | "FLOAT" | "REAL" | "TEXT"
                | "BOOL" | "BOOLEAN" ;
index-type      = "HASH" | "BTREE" ;
comparison-operator = "=" | "!=" | "<>" | "<" | "<=" | ">" | ">=" ;
identifier      = ? lexical identifier ? ;

(* function names: aggregates COUNT SUM AVG MIN MAX (only in SELECT,
   HAVING and ORDER BY); scalars UPPER LOWER LENGTH ABS ROUND COALESCE *)
"""
