"""Static checks on a SQL statement before it is allowed near the database.

This is the first line of defence, and it is a text scan: it gives a readable
reason for the common unsafe shapes, but a regex cannot see every table a
statement reads (a comma-joined table after a derived table whose inner
LIMIT or WHERE ends the scan region is invisible to it). It is therefore not
trusted alone. On SQLite the executor installs a ``sqlite3`` authorizer that
denies, at engine level, every read outside the permitted tables; that is
the layer that actually enforces the allowlist. On Postgres there is no
authorizer callback, so this guard, the row cap and ``statement_timeout``
are what stands. There is no enforced statement timeout on SQLite; on
Postgres the executor sets one, and it is the only place a long statement is
actually interrupted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence

from .schema import FORBIDDEN_KEYWORDS, allowed_tables

_COMMENT = re.compile(r"(--|/\*)")
_TABLE_REF = re.compile(
    r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", re.IGNORECASE
)
_WORD = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_CLAUSE_WORDS = frozenset({"select", "lateral", "unnest", "values", "only", "distinct"})
#: the only functions a statement may call; anything else (pg_sleep,
#: load_extension, ...) is refused rather than trusted to be harmless
#: shared with the executor's SQLite authorizer, so both layers allow
#: exactly the same functions
ALLOWED_FUNCTIONS = frozenset(
    {"round", "coalesce", "nullif", "upper", "lower", "count", "sum", "avg", "min", "max", "abs", "length"}
)
_ALLOWED_FUNCTIONS = ALLOWED_FUNCTIONS
_FUNCTION_CALL = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(")
#: keywords that legitimately precede a parenthesis without being functions
_NOT_FUNCTIONS = frozenset(
    {"in", "exists", "case", "when", "then", "else", "end", "select", "from", "join",
     "union", "all", "distinct", "where", "and", "or", "on", "as", "between", "like", "not", "values"}
)


def _split_top_level(clause: str):
    """Split on commas that are not nested inside parentheses."""
    parts, depth, current = [], 0, []
    for char in clause:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def _balanced(text: str):
    """(inside, rest) for text starting with '('; rest is what follows the match."""
    depth = 0
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[1:index], text[index + 1 :]
    return text[1:], ""


def _clause_tables(clause: str, found: set) -> None:
    """Collect table names from one FROM region, comma joins included.

    A parenthesised part is not automatically a derived table: SQLite and
    Postgres both accept a bare parenthesised table name, ``FROM item,
    (secret_table)``, so the parentheses are unwrapped and the name inside
    is checked like any other. Only a parenthesised SELECT is a derived
    table, and its inner FROM clauses are scanned recursively.
    """
    for part in _split_top_level(clause):
        part = part.strip()
        while part.startswith("("):
            inner, _rest = _balanced(part)
            if inner.lstrip().lower().startswith("select"):
                found.update(_tables(inner))
            else:
                _clause_tables(inner, found)
            part = ""
        if not part:
            continue
        match = _WORD.match(part)
        if match and match.group(0).lower() not in _CLAUSE_WORDS:
            found.add(match.group(0).lower())


#: FROM/JOIN followed by a parenthesised name: ``JOIN (secret_table) ON ...``
_PAREN_TABLE_REF = re.compile(
    r"\b(?:from|join)\s*\(+\s*([a-zA-Z_][a-zA-Z0-9_]*)", re.IGNORECASE
)
#: the whole FROM region, JOINs included, so a comma after a JOIN condition
#: (``FROM item JOIN warehouse ON 1=1, secret_table``) cannot hide a table
_FROM_REGION = re.compile(
    r"\bfrom\b(.*?)(?=\bwhere\b|\bgroup\b|\border\b|\bhaving\b|\blimit\b|\bunion\b"
    r"|\bexcept\b|\bintersect\b|$)",
    re.IGNORECASE | re.DOTALL,
)


def _tables(sql: str) -> frozenset:
    """Every table the statement reads, including comma-joined and subquery ones."""
    found = {match.group(1).lower() for match in _TABLE_REF.finditer(sql)}
    found.update(
        match.group(1).lower()
        for match in _PAREN_TABLE_REF.finditer(sql)
        if match.group(1).lower() not in _CLAUSE_WORDS
    )
    for region in _FROM_REGION.findall(sql):
        _clause_tables(region, found)
    return frozenset(found)


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    reason: Optional[str] = None
    tables: Sequence[str] = ()

    def as_dict(self) -> dict:
        return {"ok": self.ok, "reason": self.reason, "tables": list(self.tables)}


def check(sql: str, allowed: Optional[Sequence[str]] = None) -> GuardResult:
    """Return ok=False with a reason for anything that is not a single read."""
    if not sql or not sql.strip():
        return GuardResult(False, "the statement is empty")

    text = sql.strip()
    if _COMMENT.search(text):
        return GuardResult(False, "SQL comments are not allowed")
    if ";" in text.rstrip(";"):
        return GuardResult(False, "only one statement may be run at a time")

    cleaned = text.rstrip().rstrip(";").strip()
    first = cleaned.split(None, 1)[0].lower()
    if first != "select":
        return GuardResult(False, f"only a single SELECT statement is allowed, not {first.upper()}")

    if any(mark in text for mark in ('"', "`", "[", "]")):
        # a quoted identifier ("secret_table") is invisible to the table
        # scan below, so quoted identifiers are refused outright; the
        # planner never emits them
        return GuardResult(False, "quoted identifiers are not allowed")
    functions = {
        match.group(1).lower() for match in _FUNCTION_CALL.finditer(text)
    } - _NOT_FUNCTIONS
    unknown_functions = sorted(functions - _ALLOWED_FUNCTIONS)
    if unknown_functions:
        return GuardResult(
            False, f"the statement calls a function outside the allowlist: {', '.join(unknown_functions)}"
        )

    words = {word.lower() for word in _WORD.findall(cleaned)}
    forbidden = sorted(words & FORBIDDEN_KEYWORDS)
    if forbidden:
        return GuardResult(False, f"the statement uses a forbidden keyword: {', '.join(forbidden)}")

    if re.search(r"\bselect\s+\*", cleaned, re.IGNORECASE):
        return GuardResult(False, "SELECT * is not allowed; name the columns you need")

    tables = tuple(sorted(_tables(cleaned)))
    unknown = [table for table in tables if table not in allowed_tables()]
    if unknown:
        return GuardResult(False, f"the statement reads outside the allowed schema: {', '.join(unknown)}")
    if allowed is not None:
        not_permitted = [table for table in tables if table not in set(allowed)]
        if not_permitted:
            return GuardResult(False, f"table not permitted for this question: {', '.join(not_permitted)}")

    if not tables:
        return GuardResult(False, "the statement does not read from a known table")

    return GuardResult(True, None, tables)
