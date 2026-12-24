"""Material demand forecasting with an honest backtest.

Why this lives in the validation package: it is standard-library only, like
the engine, and it derives everything from the same typed seed the rules
check. The service exposes it over HTTP through the same bridge it uses for
validation; nothing here needs a heavy forecasting dependency.

What the seed does and does not contain, stated plainly: the seed holds ONE
sales order, not a demand history. So the daily demand *rate* is derived from
the seed (order quantity spread over the working days of the work-order
window, exploded through the BOM), and the history around that rate is a
modelled series - weekday pattern, slow trend and seeded noise - generated
deterministically at runtime. The backtest therefore measures how well each
method tracks a series with that shape; it is not evidence about real
factory demand, and the report says so in its assumptions.

Two methods are compared on a held-out tail: a moving-average baseline and
Holt's linear-trend exponential smoothing. The winner forecasts the next
horizon, and the recommended reorder level is forecast demand over the lead
time plus safety stock from the winner's backtest error.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .calendar import ShiftCalendar, single_shift
from .models import Seed

#: weekday demand factors, Monday first; the seed calendar works Mon-Fri
WEEKDAY_FACTORS: Dict[int, float] = {0: 0.96, 1: 1.00, 2: 1.06, 3: 1.03, 4: 0.92}
#: modelled history shape: slow growth and day-to-day variation
TREND_PER_DAY = 0.0015
NOISE_SIGMA = 0.07


@dataclass(frozen=True)
class ForecastParams:
    history_days: int = 60
    holdout_days: int = 14
    horizon_days: int = 14
    lead_time_days: int = 5
    service_z: float = 1.65
    ma_window: int = 14
    holt_alpha: float = 0.3
    holt_beta: float = 0.1

    def __post_init__(self) -> None:
        if self.history_days < 21:
            raise ValueError("history_days must be at least 21")
        if not 1 <= self.holdout_days < self.history_days:
            raise ValueError("holdout_days must be between 1 and history_days - 1")
        if not 1 <= self.horizon_days <= 90:
            raise ValueError("horizon_days must be between 1 and 90")
        if not 0 <= self.lead_time_days <= 60:
            raise ValueError("lead_time_days must be between 0 and 60")
        if not 0 < self.service_z <= 4:
            raise ValueError("service_z must be in (0, 4]")
        if not 1 <= self.ma_window <= self.history_days - self.holdout_days:
            raise ValueError("ma_window must fit inside the training part of the history")
        if not 0 < self.holt_alpha <= 1 or not 0 < self.holt_beta <= 1:
            raise ValueError("holt_alpha and holt_beta must be in (0, 1]")


@dataclass(frozen=True)
class MaterialDemand:
    """Daily demand for one BOM component, derived from the seed."""

    item: str
    name: str
    uom: str
    per_finished_unit: float
    base_daily_demand: float
    current_reorder_level: Optional[float]
    opening_stock: Optional[float]


def demand_profile(seed: Seed, calendar: Optional[ShiftCalendar] = None) -> Tuple[List[MaterialDemand], Dict[str, Any]]:
    """Per-material daily demand rate from the seed, plus how it was derived.

    The rate assumes the seed order repeats back to back over its production
    window: order quantity divided by the working days in the window, exploded
    through the BOM. That is a continuous-production planning rate, and the
    derivation block in the result states it.
    """
    calendar = calendar or single_shift()
    work = seed.production_flow.work_order
    working_days = calendar.working_days_between(work.planned_start, work.planned_end)
    window_days = max(len(working_days), 1)
    order_quantity = seed.commercial_flow.sales_order.quantity
    units_per_day = order_quantity / window_days
    items = {item.code: item for item in seed.items}

    materials: List[MaterialDemand] = []
    for line in seed.bom.materials:
        item = items.get(line.item)
        per_unit = line.quantity / seed.bom.quantity if seed.bom.quantity else 0.0
        materials.append(
            MaterialDemand(
                item=line.item,
                name=item.name if item else line.item,
                uom=item.uom if item else "?",
                per_finished_unit=per_unit,
                base_daily_demand=units_per_day * per_unit,
                current_reorder_level=item.reorder_level if item else None,
                opening_stock=item.on_hand if item else None,
            )
        )
    derivation = {
        "order_reference": seed.commercial_flow.sales_order.reference,
        "order_quantity": order_quantity,
        "work_order_reference": work.reference,
        "window_start": work.planned_start.isoformat(),
        "window_end": work.planned_end.isoformat(),
        "working_days_in_window": window_days,
        "finished_units_per_working_day": units_per_day,
        "bom": seed.bom.name,
        "finished_item": seed.bom.finished_item,
    }
    return materials, derivation


def working_day_series(
    seed: Seed, material: MaterialDemand, params: ForecastParams, calendar: Optional[ShiftCalendar] = None
) -> List[Tuple[date, float]]:
    """The modelled daily history for one material, oldest first.

    Deterministic: the noise generator is seeded from seed facts (order
    quantity and item code), so the same seed always produces the same series
    and the same backtest numbers.
    """
    calendar = calendar or single_shift()
    end = seed.production_flow.work_order.planned_start - timedelta(days=1)
    days: List[date] = []
    cursor = end
    while len(days) < params.history_days:
        if calendar.is_working_day(cursor):
            days.append(cursor)
        cursor -= timedelta(days=1)
    days.reverse()

    rng = random.Random(f"{seed.commercial_flow.sales_order.quantity:g}:{material.item}")
    series: List[Tuple[date, float]] = []
    for index, day in enumerate(days):
        trend = (1.0 + TREND_PER_DAY) ** (index - (len(days) - 1))
        weekday = WEEKDAY_FACTORS.get(day.weekday(), 1.0)
        noise = max(0.2, rng.gauss(1.0, NOISE_SIGMA))
        series.append((day, material.base_daily_demand * trend * weekday * noise))
    return series


# --------------------------------------------------------------------------
# forecast methods (standard library only, no heavy dependency)
# --------------------------------------------------------------------------


def moving_average_forecast(series: Sequence[float], horizon: int, window: int = 14) -> List[float]:
    """Flat forecast: the mean of the last ``window`` observations."""
    if not series:
        raise ValueError("cannot forecast an empty series")
    tail = series[-window:] if window < len(series) else series
    level = statistics.fmean(tail)
    return [level] * horizon


def holt_forecast(
    series: Sequence[float], horizon: int, alpha: float = 0.3, beta: float = 0.1
) -> List[float]:
    """Holt's linear-trend exponential smoothing, floored at zero."""
    if not series:
        raise ValueError("cannot forecast an empty series")
    level = series[0]
    trend = series[1] - series[0] if len(series) > 1 else 0.0
    for value in series[1:]:
        previous_level = level
        level = alpha * value + (1.0 - alpha) * (level + trend)
        trend = beta * (level - previous_level) + (1.0 - beta) * trend
    return [max(0.0, level + step * trend) for step in range(1, horizon + 1)]


def _errors(actual: Sequence[float], predicted: Sequence[float]) -> Tuple[float, float]:
    pairs = list(zip(actual, predicted, strict=True))
    mae = statistics.fmean(abs(a - p) for a, p in pairs)
    rmse = math.sqrt(statistics.fmean((a - p) ** 2 for a, p in pairs))
    return mae, rmse


@dataclass
class MaterialForecast:
    material: MaterialDemand
    history: List[Tuple[date, float]]
    backtest: Dict[str, Dict[str, float]] = field(default_factory=dict)
    best_method: str = ""
    forecast: List[float] = field(default_factory=list)
    mean_daily_forecast: float = 0.0
    safety_stock: float = 0.0
    recommended_reorder_level: float = 0.0

    def as_dict(self, params: ForecastParams) -> Dict[str, Any]:
        current = self.material.current_reorder_level
        return {
            "item": self.material.item,
            "name": self.material.name,
            "uom": self.material.uom,
            "per_finished_unit": self.material.per_finished_unit,
            "base_daily_demand": self.material.base_daily_demand,
            "history_days": len(self.history),
            "history_start": self.history[0][0].isoformat() if self.history else None,
            "history_end": self.history[-1][0].isoformat() if self.history else None,
            "history": [
                {"date": day.isoformat(), "demand": value} for day, value in self.history
            ],
            "backtest": {
                "holdout_days": params.holdout_days,
                "methods": self.backtest,
                "best_method": self.best_method,
            },
            "forecast": {
                "method": self.best_method,
                "horizon_days": params.horizon_days,
                "daily": self.forecast,
                "mean_daily_demand": self.mean_daily_forecast,
            },
            "reorder": {
                "lead_time_days": params.lead_time_days,
                "service_z": params.service_z,
                "safety_stock": self.safety_stock,
                "recommended_level": self.recommended_reorder_level,
                "current_level": current,
                "difference": None if current is None else self.recommended_reorder_level - current,
                "current_coverage_days": (
                    None
                    if current is None or self.mean_daily_forecast <= 0
                    else current / self.mean_daily_forecast
                ),
                "recommended_coverage_days": (
                    None
                    if self.mean_daily_forecast <= 0
                    else self.recommended_reorder_level / self.mean_daily_forecast
                ),
            },
        }


def forecast_material(
    seed: Seed,
    material: MaterialDemand,
    params: Optional[ForecastParams] = None,
    calendar: Optional[ShiftCalendar] = None,
) -> MaterialForecast:
    params = params or ForecastParams()
    history = working_day_series(seed, material, params, calendar)
    values = [value for _day, value in history]
    train, holdout = values[: -params.holdout_days], values[-params.holdout_days :]

    candidates = {
        "moving_average": moving_average_forecast(train, params.holdout_days, params.ma_window),
        "holt": holt_forecast(train, params.holdout_days, params.holt_alpha, params.holt_beta),
    }
    backtest: Dict[str, Dict[str, float]] = {}
    for name, predicted in candidates.items():
        mae, rmse = _errors(holdout, predicted)
        backtest[name] = {"mae": mae, "rmse": rmse}
    best = min(backtest, key=lambda name: backtest[name]["mae"])

    if best == "moving_average":
        forecast = moving_average_forecast(values, params.horizon_days, params.ma_window)
    else:
        forecast = holt_forecast(values, params.horizon_days, params.holt_alpha, params.holt_beta)
    mean_daily = statistics.fmean(forecast) if forecast else 0.0
    # safety stock from the winner's backtest error, scaled over the lead time
    safety = params.service_z * backtest[best]["rmse"] * math.sqrt(params.lead_time_days)
    recommended = mean_daily * params.lead_time_days + safety

    return MaterialForecast(
        material=material,
        history=history,
        backtest=backtest,
        best_method=best,
        forecast=forecast,
        mean_daily_forecast=mean_daily,
        safety_stock=safety,
        recommended_reorder_level=recommended,
    )


def forecast_report(
    seed: Seed, params: Optional[ForecastParams] = None, calendar: Optional[ShiftCalendar] = None
) -> Dict[str, Any]:
    """The full forecast report as a JSON-shaped dict, numbers unrounded."""
    params = params or ForecastParams()
    materials, derivation = demand_profile(seed, calendar)
    forecasts = [forecast_material(seed, material, params, calendar) for material in materials]
    return {
        "dataset": seed.dataset,
        "currency": seed.company.currency,
        "derivation": derivation,
        "parameters": {
            "history_days": params.history_days,
            "holdout_days": params.holdout_days,
            "horizon_days": params.horizon_days,
            "lead_time_days": params.lead_time_days,
            "service_z": params.service_z,
            "ma_window": params.ma_window,
            "holt_alpha": params.holt_alpha,
            "holt_beta": params.holt_beta,
        },
        "materials": [entry.as_dict(params) for entry in forecasts],
        "assumptions": [
            "The seed holds one sales order, not a demand history. The daily demand rate is "
            "derived from the seed (order quantity over the work-order window's working days, "
            "exploded through the BOM); the history around that rate is modelled deterministically "
            "with a weekday pattern, a slow trend and seeded noise.",
            "The rate assumes the seed order repeats back to back over its production window "
            "(continuous production). A factory idle between orders would draw material slower.",
            "The backtest holds out the last days of the modelled history and forecasts them from "
            "the rest; MAE therefore compares methods on a series of this shape, not on real "
            "factory demand.",
            "Recommended reorder level = mean forecast daily demand x lead time + safety stock, "
            "where safety stock = service_z x backtest RMSE of the winning method x sqrt(lead time).",
        ],
    }


def render_forecast(report: Dict[str, Any]) -> str:
    """Plain-text rendering for the CLI."""
    derivation = report["derivation"]
    params = report["parameters"]
    lines = [
        "MATERIAL DEMAND FORECAST",
        f"Order {derivation['order_reference']}: {derivation['order_quantity']:g} units over "
        f"{derivation['working_days_in_window']} working day(s) "
        f"({derivation['window_start']} to {derivation['window_end']}) = "
        f"{derivation['finished_units_per_working_day']:g} finished units/day through "
        f"{derivation['bom']}",
        f"History {params['history_days']} working days (modelled around the seed rate), "
        f"backtest holdout {params['holdout_days']} days, horizon {params['horizon_days']} days, "
        f"lead time {params['lead_time_days']} days, service z {params['service_z']}",
        "",
    ]
    for material in report["materials"]:
        methods = material["backtest"]["methods"]
        reorder = material["reorder"]
        lines.append(f"{material['item']} ({material['name']}, {material['uom']})")
        lines.append(
            f"  base daily demand {material['base_daily_demand']:.3f} {material['uom']}/day; "
            f"forecast mean {material['forecast']['mean_daily_demand']:.3f} {material['uom']}/day "
            f"({material['forecast']['method']})"
        )
        for name in sorted(methods):
            marker = " <- best" if name == material["backtest"]["best_method"] else ""
            lines.append(
                f"  backtest {name:<15} MAE {methods[name]['mae']:.3f} {material['uom']}  "
                f"RMSE {methods[name]['rmse']:.3f}{marker}"
            )
        current = reorder["current_level"]
        current_text = "not declared" if current is None else f"{current:g} {material['uom']}"
        coverage = reorder["current_coverage_days"]
        coverage_text = "" if coverage is None else f" ({coverage:.1f} days of forecast demand)"
        lines.append(
            f"  reorder level: current {current_text}{coverage_text}; recommended "
            f"{reorder['recommended_level']:.1f} {material['uom']} "
            f"(lead-time demand + safety stock {reorder['safety_stock']:.1f})"
        )
        lines.append("")
    lines.append("Assumptions:")
    for note in report["assumptions"]:
        lines.append(f"  - {note}")
    return "\n".join(lines)
