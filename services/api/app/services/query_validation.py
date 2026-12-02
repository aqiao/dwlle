from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SqlToken:
    value: str
    depth: int


_WRITE_KEYWORDS = {
    "ALTER",
    "CREATE",
    "DELETE",
    "DROP",
    "GRANT",
    "INSERT",
    "MERGE",
    "REVOKE",
    "TRUNCATE",
    "UPDATE",
}


def validate_workflow_sql(sql: str) -> None:
    try:
        validate_interactive_sql(sql)
        return
    except ValueError as select_error:
        message = "Workflow SQL must be a SELECT/WITH query or a single CTAS"
        try:
            tokens = _single_statement_tokens(sql)
        except ValueError as error:
            raise ValueError(message) from error
        if any(
            token.value in _WRITE_KEYWORDS - {"CREATE"} for token in tokens
        ) or not _is_ctas(tokens):
            raise ValueError(message) from select_error


def validate_interactive_sql(sql: str) -> None:
    tokens = _tokenize(sql)
    if not tokens:
        raise ValueError("SQL must not be blank")
    semicolon_count = sum(token.value == ";" for token in tokens)
    if semicolon_count > 1 or (semicolon_count == 1 and tokens[-1].value != ";"):
        raise ValueError("Only one SQL statement is allowed")
    if tokens[-1].value == ";":
        tokens = tokens[:-1]
    if not tokens:
        raise ValueError("SQL must not be blank")
    if any(token.value in _WRITE_KEYWORDS for token in tokens):
        raise ValueError("Interactive queries must be read-only")
    if tokens[0].depth != 0 or tokens[0].value not in {"SELECT", "WITH"}:
        raise ValueError("Interactive queries must start with SELECT or WITH")
    if tokens[0].value == "WITH" and not any(
        token.depth == 0 and token.value == "SELECT" for token in tokens[1:]
    ):
        raise ValueError("WITH queries must end in a SELECT statement")


def _single_statement_tokens(sql: str) -> list[SqlToken]:
    tokens = _tokenize(sql)
    if not tokens:
        raise ValueError("SQL must not be blank")
    semicolon_count = sum(token.value == ";" for token in tokens)
    if semicolon_count > 1 or (semicolon_count == 1 and tokens[-1].value != ";"):
        raise ValueError("Only one SQL statement is allowed")
    if tokens[-1].value == ";":
        tokens = tokens[:-1]
    if not tokens:
        raise ValueError("SQL must not be blank")
    return tokens


def _is_ctas(tokens: list[SqlToken]) -> bool:
    if len(tokens) < 5 or [token.value for token in tokens[:2]] != ["CREATE", "TABLE"]:
        return False
    if tokens[0].depth != 0 or tokens[1].depth != 0:
        return False
    as_index = next(
        (
            index
            for index, token in enumerate(tokens[2:], start=2)
            if token.depth == 0 and token.value == "AS"
        ),
        None,
    )
    return as_index is not None and any(
        token.value == "SELECT" for token in tokens[as_index + 1 :]
    )


def _tokenize(sql: str) -> list[SqlToken]:
    tokens: list[SqlToken] = []
    index = 0
    depth = 0
    while index < len(sql):
        char = sql[index]
        if char.isspace():
            index += 1
            continue
        if sql.startswith("--", index):
            newline = sql.find("\n", index + 2)
            index = len(sql) if newline == -1 else newline + 1
            continue
        if sql.startswith("/*", index):
            index = _skip_block_comment(sql, index)
            continue
        if char in {"'", '"'}:
            index = _skip_quoted(sql, index, char)
            continue
        if char == "(":
            depth += 1
            tokens.append(SqlToken(char, depth))
            index += 1
            continue
        if char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("Unbalanced SQL parentheses")
            tokens.append(SqlToken(char, depth))
            index += 1
            continue
        if char == ";":
            tokens.append(SqlToken(char, depth))
            index += 1
            continue
        if char.isalpha() or char == "_":
            end = index + 1
            while end < len(sql) and (sql[end].isalnum() or sql[end] in {"_", "$"}):
                end += 1
            tokens.append(SqlToken(sql[index:end].upper(), depth))
            index = end
            continue
        index += 1
    if depth != 0:
        raise ValueError("Unbalanced SQL parentheses")
    return tokens


def _skip_block_comment(sql: str, start: int) -> int:
    index = start + 2
    depth = 1
    while index < len(sql):
        if sql.startswith("/*", index):
            depth += 1
            index += 2
        elif sql.startswith("*/", index):
            depth -= 1
            index += 2
            if depth == 0:
                return index
        else:
            index += 1
    raise ValueError("Unterminated SQL comment")


def _skip_quoted(sql: str, start: int, quote: str) -> int:
    index = start + 1
    while index < len(sql):
        if sql[index] == quote:
            if index + 1 < len(sql) and sql[index + 1] == quote:
                index += 2
                continue
            return index + 1
        index += 1
    raise ValueError("Unterminated SQL string or quoted identifier")
