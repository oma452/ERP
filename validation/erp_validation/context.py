"""Shared state passed to every rule."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .calendar import ShiftCalendar, single_shift
from .models import Item, Seed, Warehouse
from .quantities import batch_count, production_quantity


@dataclass(frozen=True)
class Config:
    """Everything the engine needs that the seed does not state."""

    calendar: ShiftCalendar = field(default_factory=single_shift)
    #: absolute tolerance when comparing two quantities that should match
    quantity_tolerance: float = 0.0
    #: overrides bom.scrap_percent when set
    scrap_percent: Optional[float] = None
    #: when the seed records no on_hand, should the engine assume zero stock?
    assume_zero_stock: bool = False
    #: accept structural (positional) document links when the seed declares none
    allow_positional_links: bool = True
    #: treat warnings as failures
    strict: bool = False

    def __post_init__(self) -> None:
        # bounded at construction so a bad CLI flag fails cleanly here
        # instead of crashing report formatting downstream (--scrap inf,
        # --tolerance inf both used to reach the rules unchecked)
        if not math.isfinite(self.quantity_tolerance) or not 0 <= self.quantity_tolerance <= 1e12:
            raise ValueError("quantity_tolerance must be a finite number between 0 and 1e12")
        if self.scrap_percent is not None and (
            not math.isfinite(self.scrap_percent) or not 0 <= self.scrap_percent < 1
        ):
            raise ValueError("scrap_percent must be a finite fraction in [0, 1)")

    def scrap_for(self, bom_scrap: Optional[float]) -> float:
        if self.scrap_percent is not None:
            return self.scrap_percent
        return bom_scrap or 0.0


@dataclass(frozen=True)
class ShortageRow:
    item: str
    uom: str
    required: float
    on_hand: Optional[float]
    reorder_level: Optional[float]
    projected_balance: Optional[float]
    status: str
    note: str

    def as_dict(self) -> Dict[str, object]:
        return {
            "item": self.item,
            "uom": self.uom,
            "required": round(self.required, 6),
            "on_hand": None if self.on_hand is None else round(self.on_hand, 6),
            "reorder_level": self.reorder_level,
            "projected_balance": None if self.projected_balance is None else round(self.projected_balance, 6),
            "status": self.status,
            "note": self.note,
        }


@dataclass(frozen=True)
class Requirement:
    item: str
    uom: str
    per_batch: float
    batches: int
    gross: float

    def as_dict(self) -> Dict[str, object]:
        return {
            "item": self.item,
            "uom": self.uom,
            "per_batch": round(self.per_batch, 6),
            "batches": self.batches,
            "gross": round(self.gross, 6),
        }


@dataclass(frozen=True)
class CapacityResult:
    order_quantity: float
    production_quantity: float
    route_minutes: float
    working_days: int
    available_minutes: float
    required_days: float
    feasible: bool
    by_workstation: Dict[str, float]
    bottleneck: Optional[str]
    bottleneck_minutes: float

    def as_dict(self) -> Dict[str, object]:
        return {
            "order_quantity": self.order_quantity,
            "production_quantity": round(self.production_quantity, 3),
            "route_minutes": round(self.route_minutes, 3),
            "working_days": self.working_days,
            "available_minutes": round(self.available_minutes, 3),
            "required_days": round(self.required_days, 3),
            "feasible": self.feasible,
            "by_workstation": {key: round(value, 3) for key, value in sorted(self.by_workstation.items())},
            "bottleneck": self.bottleneck,
            "bottleneck_minutes": round(self.bottleneck_minutes, 3),
        }


@dataclass
class Context:
    seed: Seed
    config: Config
    items: Dict[str, Item] = field(default_factory=dict)
    warehouses: Dict[str, Warehouse] = field(default_factory=dict)
    requirements: List[Requirement] = field(default_factory=list)
    shortages: List[ShortageRow] = field(default_factory=list)
    capacity: Optional[CapacityResult] = None
    order_quantity: float = 0.0
    batches: int = 0
    production_quantity: float = 0.0
    notes: List[str] = field(default_factory=list)

    @classmethod
    def build(cls, seed: Seed, config: Optional[Config] = None) -> "Context":
        context = cls(seed=seed, config=config or Config())
        context.items = {item.code: item for item in seed.items}
        context.warehouses = {warehouse.name: warehouse for warehouse in seed.warehouses}
        return context

    # -- helpers ------------------------------------------------------------

    @property
    def bom(self):
        return self.seed.bom

    @property
    def quotation(self):
        return self.seed.commercial_flow.quotation

    @property
    def sales_order(self):
        return self.seed.commercial_flow.sales_order

    @property
    def material_request(self):
        return self.seed.production_flow.material_request

    @property
    def work_order(self):
        return self.seed.production_flow.work_order

    @property
    def quality(self):
        return self.seed.production_flow.quality_checkpoint

    @property
    def delivery_note(self):
        return self.seed.production_flow.delivery_note

    @property
    def finished_item(self) -> Optional[Item]:
        return self.items.get(self.bom.finished_item)

    def quantity_matches(self, left: float, right: float) -> bool:
        return abs(left - right) <= self.config.quantity_tolerance + 1e-9

    def batch_count(self, order_quantity: float) -> int:
        """Whole BOM batches for an order; the same function the query layer uses."""
        return batch_count(order_quantity, self.bom.quantity)

    def planned_quantity(self, order_quantity: float) -> float:
        """What the plan builds: the order rounded up to whole BOM batches."""
        return production_quantity(order_quantity, self.bom.quantity)
