"""What-if inventory simulation over the seed's BOM materials.

Deterministic, standard library only, and built on the same demand rate the
forecasting module derives from the seed: the seed order repeated back to
back over its production window, exploded through the BOM. The caller varies
the levers a planner actually controls - demand multiplier, reorder levels,
opening stock, lead time, replenishment lot size - and gets back the daily
stock path per material, the stockout days, the purchase orders the reorder
policy triggers, and the inventory value tied up.

Policy, stated once so the numbers can be checked by hand:

- each simulated day is a working day; arrivals land at the start of the day;
- demand is drawn during the day, unmet demand is recorded and stock floors
  at zero (no backorder queue);
- replenishment is an (s, S) policy on inventory position (stock plus stock
  already on order): at the end of the day, if the position is at or below
  the reorder level ``s``, an order is placed up to ``S = s + lot size``; it
  arrives at the start of day ``placed + lead_time`` (a zero lead time still
  means next morning, since the order is placed after the day's demand).

The seed carries no raw-material rates, so unit costs are planning
assumptions with defaults below, overridable per material; the report labels
them as assumptions, never as seed facts.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .calendar import ShiftCalendar
from .forecasting import demand_profile
from .models import Seed

#: planning assumptions (EGP per stock unit); the seed declares no material rates
DEFAULT_UNIT_COSTS: Dict[str, float] = {
    "RM-FLM-030": 85.0,
    "RM-INK-BLK": 320.0,
}

_EPS = 1e-9


@dataclass(frozen=True)
class SimulationParams:
    days: int = 90
    demand_multiplier: float = 1.0
    lead_time_days: int = 5
    reorder_levels: Dict[str, float] = field(default_factory=dict)
    opening_stock: Dict[str, float] = field(default_factory=dict)
    order_quantities: Dict[str, float] = field(default_factory=dict)
    unit_costs: Dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 1 <= self.days <= 365:
            raise ValueError("days must be between 1 and 365")
        if not math.isfinite(self.demand_multiplier) or not 0 <= self.demand_multiplier <= 10:
            raise ValueError("demand_multiplier must be a finite number between 0 and 10")
        if not 0 <= self.lead_time_days <= 60:
            raise ValueError("lead_time_days must be between 0 and 60")
        for label, mapping in (
            ("reorder_levels", self.reorder_levels),
            ("opening_stock", self.opening_stock),
            ("order_quantities", self.order_quantities),
            ("unit_costs", self.unit_costs),
        ):
            for item, value in mapping.items():
                if not math.isfinite(value):
                    raise ValueError(f"{label}[{item!r}] must be a finite number")
                if value < 0:
                    raise ValueError(f"{label}[{item!r}] must not be negative")
                if value > 1e12:
                    # finite is not enough: 1e308 is finite and produced
                    # null totals downstream instead of an error
                    raise ValueError(f"{label}[{item!r}] must not exceed 1e12")
                if label == "order_quantities" and value == 0:
                    raise ValueError(f"order_quantities[{item!r}] must be greater than zero")


def _check_known(params: SimulationParams, known: List[str]) -> None:
    for label, mapping in (
        ("reorder_levels", params.reorder_levels),
        ("opening_stock", params.opening_stock),
        ("order_quantities", params.order_quantities),
        ("unit_costs", params.unit_costs),
    ):
        unknown = sorted(set(mapping) - set(known))
        if unknown:
            raise ValueError(
                f"{label} names unknown material(s) {', '.join(unknown)}; "
                f"the BOM components are {', '.join(known)}"
            )


def simulate(
    seed: Seed, params: Optional[SimulationParams] = None, calendar: Optional[ShiftCalendar] = None
) -> Dict[str, Any]:
    """Run the simulation and return a JSON-shaped report, numbers unrounded."""
    params = params or SimulationParams()
    materials, derivation = demand_profile(seed, calendar)
    _check_known(params, [material.item for material in materials])
    order_quantity = seed.commercial_flow.sales_order.quantity

    material_reports: List[Dict[str, Any]] = []
    daily_total_value: List[float] = [0.0] * params.days

    for material in materials:
        reorder = params.reorder_levels.get(
            material.item, material.current_reorder_level or 0.0
        )
        opening = params.opening_stock.get(material.item, material.opening_stock or 0.0)
        stock = opening
        lot = params.order_quantities.get(
            material.item, material.per_finished_unit * order_quantity
        )
        unit_cost = params.unit_costs.get(material.item, DEFAULT_UNIT_COSTS.get(material.item, 0.0))
        daily_demand = material.base_daily_demand * params.demand_multiplier

        arrivals: Dict[int, float] = {}
        rows: List[Dict[str, Any]] = []
        purchase_orders: List[Dict[str, Any]] = []
        stockout_days: List[int] = []
        total_demand = 0.0
        total_fulfilled = 0.0
        total_unmet = 0.0

        for day in range(1, params.days + 1):
            arrived = arrivals.pop(day, 0.0)
            stock += arrived
            fulfilled = min(stock, daily_demand)
            unmet = daily_demand - fulfilled
            stock -= fulfilled
            if unmet > _EPS:
                stockout_days.append(day)
            total_demand += daily_demand
            total_fulfilled += fulfilled
            total_unmet += unmet

            placed = 0.0
            position = stock + sum(arrivals.values())
            if position <= reorder + _EPS:
                placed = reorder + lot - position
                arrival_day = day + max(params.lead_time_days, 1)
                arrivals[arrival_day] = arrivals.get(arrival_day, 0.0) + placed
                purchase_orders.append(
                    {"placed_day": day, "quantity": placed, "arrival_day": arrival_day}
                )

            value = stock * unit_cost
            daily_total_value[day - 1] += value
            rows.append(
                {
                    "day": day,
                    "arrivals": arrived,
                    "demand": daily_demand,
                    "fulfilled": fulfilled,
                    "unmet": unmet,
                    "stock_end": stock,
                    "purchase_order_placed": placed,
                    "inventory_value": value,
                }
            )

        values = [row["inventory_value"] for row in rows]
        material_reports.append(
            {
                "item": material.item,
                "name": material.name,
                "uom": material.uom,
                "base_daily_demand": material.base_daily_demand,
                "daily_demand": daily_demand,
                "reorder_level": reorder,
                "opening_stock": opening,
                "order_quantity": lot,
                "unit_cost": unit_cost,
                "daily": rows,
                "summary": {
                    "stockout_days": stockout_days,
                    "stockout_day_count": len(stockout_days),
                    "total_demand": total_demand,
                    "total_fulfilled": total_fulfilled,
                    "total_unmet": total_unmet,
                    "fill_rate": (total_fulfilled / total_demand) if total_demand > _EPS else 1.0,
                    "purchase_orders": purchase_orders,
                    "purchase_order_count": len(purchase_orders),
                    "ending_stock": stock,
                    "average_inventory_value": sum(values) / len(values) if values else 0.0,
                    "max_inventory_value": max(values) if values else 0.0,
                },
            }
        )

    return {
        "dataset": seed.dataset,
        "currency": seed.company.currency,
        "derivation": derivation,
        "parameters": {
            "days": params.days,
            "demand_multiplier": params.demand_multiplier,
            "lead_time_days": params.lead_time_days,
            "reorder_levels": dict(params.reorder_levels),
            "opening_stock": dict(params.opening_stock),
            "order_quantities": dict(params.order_quantities),
            "unit_costs": dict(params.unit_costs),
        },
        "materials": material_reports,
        "totals": {
            "average_inventory_value": (
                sum(daily_total_value) / len(daily_total_value) if daily_total_value else 0.0
            ),
            "max_inventory_value": max(daily_total_value) if daily_total_value else 0.0,
            "ending_inventory_value": daily_total_value[-1] if daily_total_value else 0.0,
            "stockout_day_count": sum(
                entry["summary"]["stockout_day_count"] for entry in material_reports
            ),
            "purchase_order_count": sum(
                entry["summary"]["purchase_order_count"] for entry in material_reports
            ),
        },
        "assumptions": [
            "Daily demand is the seed rate (order quantity over the work-order window's working "
            "days, exploded through the BOM) times the demand multiplier, constant across days; "
            "each simulated day is a working day.",
            "Replenishment is an (s, S) policy on inventory position (stock plus on-order): when "
            "the position falls to the reorder level s, order up to S = s + lot size, arriving at "
            "the start of day placed + lead time. The default lot size is one seed order's gross "
            "requirement.",
            "Unmet demand is recorded and lost; stock floors at zero and no backorder queue is kept.",
            "Unit costs are planning assumptions (the seed declares no raw-material rates) and can "
            "be overridden per material; inventory value is stock x unit cost in the seed currency.",
        ],
    }


def render_simulation(report: Dict[str, Any]) -> str:
    """Plain-text summary for the CLI (the daily rows stay in the JSON/API)."""
    params = report["parameters"]
    lines = [
        "WHAT-IF INVENTORY SIMULATION",
        f"{params['days']} working days, demand x{params['demand_multiplier']:g}, "
        f"lead time {params['lead_time_days']} day(s)",
        "",
    ]
    for material in report["materials"]:
        summary = material["summary"]
        lines.append(f"{material['item']} ({material['name']}, {material['uom']})")
        lines.append(
            f"  demand {material['daily_demand']:.3f} {material['uom']}/day, opening "
            f"{material['opening_stock']:g}, reorder level {material['reorder_level']:g}, "
            f"lot {material['order_quantity']:g}"
        )
        lines.append(
            f"  stockout days {summary['stockout_day_count']}"
            + (f" ({', '.join(str(day) for day in summary['stockout_days'][:10])}"
               f"{', ...' if len(summary['stockout_days']) > 10 else ''})"
               if summary["stockout_days"] else "")
            + f", unmet {summary['total_unmet']:.1f} {material['uom']}, "
            f"fill rate {summary['fill_rate']:.1%}"
        )
        lines.append(
            f"  purchase orders {summary['purchase_order_count']}, ending stock "
            f"{summary['ending_stock']:.1f} {material['uom']}, average inventory value "
            f"{summary['average_inventory_value']:,.0f} {report['currency']}"
        )
        lines.append("")
    totals = report["totals"]
    lines.append(
        f"Totals: average inventory value {totals['average_inventory_value']:,.0f} "
        f"{report['currency']}, max {totals['max_inventory_value']:,.0f}, "
        f"stockout material-days {totals['stockout_day_count']}, "
        f"purchase orders {totals['purchase_order_count']}"
    )
    return "\n".join(lines)
