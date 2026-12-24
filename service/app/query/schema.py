"""The only tables and columns a query may touch.

Both sets are read out of the SQLAlchemy metadata, so the allowlist cannot drift
from the schema: adding a table to ``app.models`` adds it here, and nothing that
is not a mapped column can ever be selected.
"""
from __future__ import annotations

from typing import Dict, FrozenSet

from .. import models

#: tables a question may read, and the columns it may see
_ALLOWED: FrozenSet[str] = frozenset(models.Base.metadata.tables)

_COLUMNS: Dict[str, FrozenSet[str]] = {
    name: frozenset(column.name for column in table.columns)
    for name, table in models.Base.metadata.tables.items()
}

#: words that must never appear in a statement we are willing to run
FORBIDDEN_KEYWORDS: FrozenSet[str] = frozenset(
    {
        "insert",
        "update",
        "delete",
        "drop",
        "alter",
        "create",
        "replace",
        "truncate",
        "grant",
        "revoke",
        "attach",
        "detach",
        "pragma",
        "vacuum",
        "reindex",
        "copy",
        "call",
        "merge",
        "execute",
        "into",
        "commit",
        "rollback",
        "begin",
        "savepoint",
    }
)


def allowed_tables() -> FrozenSet[str]:
    return _ALLOWED


def allowed_columns(table: str) -> FrozenSet[str]:
    return _COLUMNS.get(table, frozenset())


def table_columns() -> Dict[str, FrozenSet[str]]:
    return dict(_COLUMNS)


def describe() -> Dict[str, list]:
    """A compact, public description of the readable schema."""
    return {table: sorted(_COLUMNS[table]) for table in sorted(_ALLOWED)}
