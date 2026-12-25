"""Response models for the query layer."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

EngineName = Literal["deterministic", "model"]


class QueryRequest(BaseModel):
    # unknown fields are a 422, not silently ignored
    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=1, max_length=500, examples=["how much film do we need for the order"])
    engine: EngineName = "deterministic"


class AnswerBlock(BaseModel):
    kind: Literal["rows", "scalar"]
    columns: List[str] = []
    rows: List[Dict[str, Any]] = []
    value: Optional[Any] = None


class GuardBlock(BaseModel):
    ok: bool = False
    reason: Optional[str] = None
    tables: List[str] = []


class QueryResponse(BaseModel):
    question: str
    engine: str
    intent: str
    refused: bool
    reason: Optional[str] = None
    confidence: str
    sql: Optional[str] = None
    parameters: Dict[str, Any] = {}
    answer: Optional[AnswerBlock] = None
    row_count: int = 0
    truncated: bool = False
    elapsed_ms: float = 0.0
    notes: List[str] = []
    guard: GuardBlock = GuardBlock()
    error: Optional[str] = None


class IntentInfo(BaseModel):
    name: str
    description: str
    kind: str
    keywords: List[str]


class CapabilityResponse(BaseModel):
    engines: List[str]
    default_engine: str
    model_status: str
    model_enabled: bool
    max_rows: int
    timeout_ms: int
    readable_schema: Dict[str, List[str]]
    intents: List[IntentInfo]
    out_of_scope: List[str]
