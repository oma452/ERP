"""Response models. Shapes are stable so a client can rely on them."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class SeedStatus(BaseModel):
    path: str
    loaded: bool
    dataset: Optional[str] = None
    documents: Dict[str, int] = {}
    tables: Dict[str, int] = {}


class HealthResponse(BaseModel):
    status: str
    database: str
    engine_version: str
    seed: SeedStatus


class DocumentSummary(BaseModel):
    type: str
    reference: str
    quantity: float
    uom: Optional[str] = None
    date: Optional[str] = None
    status: Optional[str] = None


class DocumentList(BaseModel):
    count: int
    documents: List[DocumentSummary]


class DocumentDetail(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str
    reference: str


class RuleStatus(BaseModel):
    rule: str
    title: str
    section: str
    status: str


class ValidationResponse(BaseModel):
    """The engine's own report, passed through unchanged."""

    model_config = ConfigDict(extra="allow")

    dataset: Optional[str] = None
    source: Optional[str] = None
    ok: bool
    exit_code: int
    strict: bool
    calendar: str
    counts: Dict[str, int]
    rules: List[Dict[str, Any]]
    findings: List[Dict[str, Any]]
    assumptions: List[str] = []
    requirement: List[Dict[str, Any]] = []
    shortage: List[Dict[str, Any]] = []
    capacity: Optional[Dict[str, Any]] = None
    plan: List[Dict[str, Any]] = []


class RequirementRow(BaseModel):
    item: str
    uom: str
    per_batch: float
    batches: int
    gross: float


class RequirementResponse(BaseModel):
    order_reference: str
    order_quantity: float
    batches: int
    bom: str
    finished_item: str
    finished_uom: Optional[str] = None
    calendar: str
    rows: List[RequirementRow]


class ShortageRowModel(BaseModel):
    item: str
    uom: str
    required: float
    on_hand: Optional[float] = None
    reorder_level: Optional[float] = None
    projected_balance: Optional[float] = None
    status: str
    note: str


class ShortageResponse(BaseModel):
    rows: List[ShortageRowModel]
    summary: Dict[str, int]
    ok: bool


class WorkstationLoad(BaseModel):
    workstation: str
    minutes: float
    days: float
    minutes_per_day: float


class CapacityResponse(BaseModel):
    calendar: str
    order_reference: str
    order_quantity: float
    window_start: str
    window_end: str
    working_days: int
    available_minutes: float
    route_minutes: float
    required_days: float
    feasible: bool
    bottleneck: Optional[str] = None
    bottleneck_minutes: float
    by_workstation: List[WorkstationLoad]


class PlanStep(BaseModel):
    key: str
    sequence: int
    doctype: str
    reference: str
    status: str
    depends_on: List[str] = []
    blocked_by: List[str] = []
    payload: Dict[str, Any] = {}


class PlanResponse(BaseModel):
    dataset: str
    mode: str
    ok: bool
    steps: List[PlanStep]


class ForecastResponse(BaseModel):
    """The engine's forecast report, passed through unchanged."""

    model_config = ConfigDict(extra="allow")

    dataset: str
    currency: str
    derivation: Dict[str, Any]
    parameters: Dict[str, Any]
    materials: List[Dict[str, Any]]
    assumptions: List[str] = []


class SimulationRequest(BaseModel):
    """What-if levers; every field is bounded so a bad request is a 422."""

    days: int = Field(default=90, ge=1, le=365)
    demand_multiplier: float = Field(default=1.0, ge=0, le=10)
    lead_time_days: int = Field(default=5, ge=0, le=60)
    reorder_levels: Dict[str, float] = {}
    opening_stock: Dict[str, float] = {}
    order_quantities: Dict[str, float] = {}
    unit_costs: Dict[str, float] = {}


class SimulationResponse(BaseModel):
    """The engine's simulation report, passed through unchanged."""

    model_config = ConfigDict(extra="allow")

    dataset: str
    currency: str
    derivation: Dict[str, Any]
    parameters: Dict[str, Any]
    materials: List[Dict[str, Any]]
    totals: Dict[str, Any]
    assumptions: List[str] = []
