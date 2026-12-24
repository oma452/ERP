"""Question -> answer. The single entry point the router and the eval harness use."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..config import Settings
from ..repository import DocumentCardinalityError, check_single_documents
from .catalog import Catalog
from .executor import execute
from .model_adapter import ModelConfig, generate_sql
from .planner import Plan
from .planner import plan as deterministic_plan
from .schema import allowed_tables, describe

ENGINES = ("deterministic", "model")


@dataclass
class QueryAnswer:
    question: str
    engine: str
    intent: str
    sql: Optional[str] = None
    parameters: Dict[str, Any] = None
    answer: Dict[str, Any] = None
    refused: bool = False
    reason: Optional[str] = None
    confidence: str = "high"
    truncated: bool = False
    elapsed_ms: float = 0.0
    row_count: int = 0
    notes: List[str] = None
    guard: Dict[str, Any] = None
    error: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "question": self.question,
            "engine": self.engine,
            "intent": self.intent,
            "refused": self.refused,
            "reason": self.reason,
            "confidence": self.confidence,
            "sql": self.sql,
            "parameters": self.parameters or {},
            "answer": self.answer,
            "row_count": self.row_count,
            "truncated": self.truncated,
            "elapsed_ms": self.elapsed_ms,
            "notes": self.notes or [],
            "guard": self.guard or {},
            "error": self.error,
        }


def ask(
    question: str,
    session: Session,
    settings: Settings,
    engine: str = "deterministic",
    model_config: Optional[ModelConfig] = None,
) -> QueryAnswer:
    if engine not in ENGINES:
        raise ValueError(f"unknown engine {engine!r}; choose one of {', '.join(ENGINES)}")

    if engine == "model":
        return _ask_model(question, session, settings, model_config or ModelConfig.from_env())

    return _ask_deterministic(question, session, settings)


def _ask_deterministic(question: str, session: Session, settings: Settings) -> QueryAnswer:
    try:
        check_single_documents(session)
    except DocumentCardinalityError as exc:
        return QueryAnswer(
            question=question,
            engine="deterministic",
            intent="refused",
            refused=True,
            reason=str(exc),
            confidence="high",
        )
    catalog = Catalog.load(session)
    plan = deterministic_plan(question, catalog)
    return _run_plan(plan, session, settings, engine="deterministic")


def _run_plan(plan: Plan, session: Session, settings: Settings, engine: str) -> QueryAnswer:
    answer = QueryAnswer(
        question=plan.question,
        engine=engine,
        intent=plan.intent,
        sql=plan.sql,
        parameters=dict(plan.parameters),
        confidence=plan.confidence,
        notes=list(plan.notes),
        refused=plan.refused,
        reason=plan.reason,
    )
    if plan.refused or not plan.sql:
        return answer

    result = execute(plan, session, max_rows=settings.query_max_rows, timeout_ms=settings.query_timeout_ms)
    answer.guard = result.guard
    answer.elapsed_ms = result.elapsed_ms
    if not result.ok:
        answer.error = result.error
        answer.refused = True
        answer.reason = result.error
        return answer

    answer.truncated = result.truncated
    answer.row_count = result.row_count
    if plan.kind == "scalar":
        value = result.rows[0].get(result.columns[0]) if result.rows and result.columns else None
        answer.answer = {"kind": "scalar", "value": value}
    else:
        answer.answer = {
            "kind": "rows",
            "columns": result.columns,
            "rows": result.rows,
        }
    return answer


def _ask_model(
    question: str, session: Session, settings: Settings, config: ModelConfig
) -> QueryAnswer:
    usable, message = config.status()
    if not usable:
        # a clean, explicit answer rather than a failure
        return QueryAnswer(
            question=question,
            engine="model",
            intent="unavailable",
            refused=True,
            reason=message,
            error=message,
            confidence="n/a",
        )

    schema_text = "\n".join(
        f"{table}({', '.join(columns)})" for table, columns in describe().items()
    )
    generated = generate_sql(question, schema_text, config)
    if not generated.ok:
        return QueryAnswer(
            question=question,
            engine="model",
            intent="unavailable",
            refused=True,
            reason=generated.error,
            error=generated.error,
            confidence="n/a",
        )

    # model output is the only SQL in this service that is not written by us, so it
    # is bound to the schema allowlist explicitly rather than by the guard's default
    plan = Plan(
        question=question,
        intent="model_text_to_sql",
        sql=generated.sql,
        parameters={},
        tables=tuple(sorted(allowed_tables())),
        confidence="low",
    )
    return _run_plan(plan, session, settings, engine="model")
