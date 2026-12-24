"""Static checks on a SQL statement before it is allowed near the database.

This is the second line of defence: the executor also caps the rows, and on
SQLite runs the statement with ``PRAGMA query_only``. Neither is trusted alone.
There is no enforced statement timeout on SQLite; on Postgres the executor sets
one, and it is the only place a long statement is actually interrupted.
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
#: the body of a FROM clause, so an old-style comma join cannot hide a table
_FROM_CLAUSE = re.compile(
    r"\bfrom\b(.*?)(?=\bwhere\b|\bgroup\b|\border\b|\bhaving\b|\blimit\b|\bunion\b|\bjoin\b"
    r"|\bexcept\b|\bintersect\b|$)",
    re.IGNORECASE | re.DOTALL,
)
_CLAUSE_WORDS = frozenset({"select", "lateral", "unnest", "values", "only", "distinct"})
#: the only functions a statement may call; anything else (pg_sleep,
#: load_extension, ...) is refused rather than trusted to be harmless
_ALLOWED_FUNCTIONS = frozenset(
    {"round", "coalesce", "nullif", "upper", "lower", "count", "sum", "avg", "min", "max", "abs", "length"}
)
_FUNCTION_CALL = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(")
#: keywords that legitimately precede a parenthesis without being functions
_NOT_FUNCTIONS = frozenset(
    {"in", "exists", "case", "when", "then", "else", "end", "select", "from", "join",
     "union", "all", "distinct", "where", "and", "or", "on", "as", "between", "like", "not", "values"}
)


def _tables(sql: str) -> frozenset:
    """Every table the statement reads, including comma-joined and subquery ones."""
    found = {match.group(1).lower() for match in _TABLE_REF.finditer(sql)}
    for clause in _FROM_CLAUSE.findall(sql):
        if clause.strip().startswith("("):
            continue  # a derived table; the FROM clauses inside it are scanned on their own
        for part in clause.split(","):
            part = part.strip()
            if not part or part.startswith("("):
                continue  # a derived table; its own FROM is scanned separately
            match = _WORD.match(part)
            if match and match.group(0).lower() not in _CLAUSE_WORDS:
                found.add(match.group(0).lower())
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
