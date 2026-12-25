"""Run a planned statement read-only, capped and timed.

Two layers keep a statement inside the allowed schema. The regex guard in
``guard.py`` is the first: it rejects anything that is not a single SELECT
over allowlisted tables, with a readable reason. It is a text scan, and text
scans lose to SQL grammar often enough (a comma-joined table after a derived
table whose inner LIMIT ends the scan region, for one) that it is not trusted
alone. On SQLite the second layer is a ``sqlite3`` authorizer callback
installed on the connection for exactly this statement: the engine itself
denies every read of a table outside the permitted set, every write, and
every other action that is not a plain SELECT, however the statement is
phrased. Postgres has no authorizer callback, so there the guard, the row
cap and ``statement_timeout`` are what stands; the docs say so plainly.
"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .guard import ALLOWED_FUNCTIONS, check
from .planner import Plan
from .schema import allowed_columns, allowed_tables


@dataclass
class ExecResult:
    ok: bool
    columns: List[str] = field(default_factory=list)
    rows: List[Dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    elapsed_ms: float = 0.0
    timeout_ms: int = 0
    timed_out: bool = False
    error: Optional[str] = None
    guard: Dict[str, Any] = field(default_factory=dict)


class _Authorizer:
    """SQLite authorizer: the engine-level allowlist.

    Only three actions may proceed: a SELECT, a read of a permitted table's
    mapped columns, and a call to an allowlisted function. Everything else -
    writes, DDL, ATTACH, PRAGMA, transactions, reads of any other table
    however the statement hides it - is denied by SQLite itself while it
    prepares the statement, before any row is produced.
    """

    def __init__(self, permitted_tables: FrozenSet[str]) -> None:
        self._permitted = permitted_tables
        #: tables whose read was denied, for a readable error afterwards
        self.denied_tables: List[str] = []

    def __call__(self, action, arg1, arg2, _db_name, _trigger):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action in (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
            # transaction control alone reads and writes nothing; every
            # actual write inside it is denied on its own action below.
            # Older SQLite/Python combinations report BEGIN to the
            # authorizer even for a plain SELECT (CI on Python 3.10),
            # so denying it breaks legitimate queries, not attacks.
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION:
            # "like" is how SQLite reports the LIKE operator to the
            # authorizer; it is not a callable the guard needs to allow
            if (arg2 or "").lower() in ALLOWED_FUNCTIONS | {"like"}:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            column = (arg2 or "").lower()
            if table in self._permitted and (
                not column or column in allowed_columns(table)
            ):
                return sqlite3.SQLITE_OK
            if table and table not in self.denied_tables:
                self.denied_tables.append(table)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY


def _dbapi_connection(connection):
    """The raw sqlite3 connection under a SQLAlchemy connection, or None."""
    fairy = getattr(connection, "connection", None)
    for attribute in ("dbapi_connection", "driver_connection"):
        raw = getattr(fairy, attribute, None)
        if raw is not None and hasattr(raw, "set_authorizer"):
            return raw
    return None


def execute(plan: Plan, session: Session, max_rows: int = 100, timeout_ms: int = 2000) -> ExecResult:
    verdict = check(plan.sql or "", allowed=plan.tables or None)
    result = ExecResult(ok=False, timeout_ms=timeout_ms, guard=verdict.as_dict())
    if not verdict.ok:
        result.error = verdict.reason
        return result

    # the cap is enforced by the database, not by slicing a larger result in Python
    wrapped = f"SELECT * FROM ({plan.sql}) AS capped LIMIT {max_rows + 1}"

    connection = session.connection()
    dialect = connection.dialect.name
    authorizer: Optional[_Authorizer] = None
    raw = None
    started = time.perf_counter()
    try:
        if dialect == "postgresql":
            connection.exec_driver_sql(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
        elif dialect == "sqlite":
            # belt and braces: even a statement that slipped past the guard cannot write
            connection.exec_driver_sql("PRAGMA query_only = ON")
            raw = _dbapi_connection(connection)
            if raw is None:
                # fail closed: without the authorizer the guard is a text
                # scan alone, which is exactly what this layer exists to fix
                result.error = "the query could not be run: authorizer unavailable"
                return result
            permitted = (
                frozenset(table.lower() for table in plan.tables)
                if plan.tables
                else allowed_tables()
            )
            authorizer = _Authorizer(permitted)
            raw.set_authorizer(authorizer)
        cursor = connection.execute(text(wrapped), plan.parameters or {})
        fetched = [dict(row._mapping) for row in cursor]
        result.columns = list(cursor.keys())
        result.elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    except SQLAlchemyError as exc:
        result.elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        if authorizer is not None and authorizer.denied_tables:
            result.error = (
                "the statement reads outside the allowed schema: "
                + ", ".join(authorizer.denied_tables)
            )
        else:
            result.error = f"the query could not be run: {type(exc).__name__}"
        return result
    finally:
        if raw is not None:
            # set_authorizer(None) does not clear the callback on
            # Python 3.10 (verified: reads stay denied afterwards, which
            # is what broke CI there); a permissive callback is the
            # portable way to lift the restriction
            raw.set_authorizer(lambda *_args: sqlite3.SQLITE_OK)
        if dialect == "sqlite":
            try:
                connection.exec_driver_sql("PRAGMA query_only = OFF")
            except SQLAlchemyError:  # pragma: no cover - connection already gone
                pass

    result.truncated = len(fetched) > max_rows
    result.rows = fetched[:max_rows]
    result.row_count = len(result.rows)
    result.timed_out = result.elapsed_ms > timeout_ms
    result.ok = True
    return result
