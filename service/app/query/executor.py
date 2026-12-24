"""Run a planned statement read-only, capped and timed."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .guard import check
from .planner import Plan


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
    started = time.perf_counter()
    try:
        if dialect == "postgresql":
            connection.exec_driver_sql(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
        elif dialect == "sqlite":
            # belt and braces: even a statement that slipped past the guard cannot write
            connection.exec_driver_sql("PRAGMA query_only = ON")
        cursor = connection.execute(text(wrapped), plan.parameters or {})
        fetched = [dict(row._mapping) for row in cursor]
        result.columns = list(cursor.keys())
        result.elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    except SQLAlchemyError as exc:
        result.elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        result.error = f"the query could not be run: {type(exc).__name__}"
        return result
    finally:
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
