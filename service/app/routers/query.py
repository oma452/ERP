"""Plain-English questions over the seeded database."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..config import Settings
from ..dependencies import get_session, get_settings
from ..query.model_adapter import ModelConfig
from ..query.planner import INTENTS, OUT_OF_SCOPE
from ..query.schema import describe
from ..query.schemas import CapabilityResponse, IntentInfo, QueryRequest, QueryResponse
from ..query.service import ENGINES, ask

router = APIRouter(prefix="/query", tags=["query"])


@router.post("", response_model=QueryResponse, summary="Ask a question, get the answer and the SQL")
def ask_question(
    payload: QueryRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return ask(payload.question, session, settings, engine=payload.engine).as_dict()


@router.get("", response_model=QueryResponse, summary="Same as POST, for curl")
def ask_question_get(
    question: str = Query(..., min_length=1, max_length=500),
    engine: str = Query("deterministic", pattern="^(deterministic|model)$"),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    return ask(question, session, settings, engine=engine).as_dict()


@router.get("/capabilities", response_model=CapabilityResponse, summary="What this layer can answer")
def capabilities(settings: Settings = Depends(get_settings)) -> CapabilityResponse:
    config = ModelConfig.from_env()
    usable, message = config.status()
    return CapabilityResponse(
        engines=list(ENGINES),
        default_engine="deterministic",
        model_status=message,
        model_enabled=usable,
        max_rows=settings.query_max_rows,
        timeout_ms=settings.query_timeout_ms,
        readable_schema=describe(),
        intents=[
            IntentInfo(name=intent.name, description=intent.description, kind=intent.kind, keywords=list(intent.keywords))
            for intent in INTENTS
        ],
        out_of_scope=[label for label, _ in OUT_OF_SCOPE],
    )
