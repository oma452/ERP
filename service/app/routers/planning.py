"""Planning endpoints: demand forecast, what-if simulation, dashboard.

The arithmetic lives in ``erp_validation.forecasting`` and
``erp_validation.simulation``; this module only validates the request shape,
hands the seed over through the engine bridge, and serves the dashboard page.
"""
from __future__ import annotations

from typing import Any, Dict

from erp_validation.simulation import SimulationParams
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from ..config import Settings
from ..dashboard import DASHBOARD_HTML
from ..dependencies import CalendarName, get_session, get_settings
from ..engine_bridge import forecast_for_session, simulate_for_session
from ..repository import IncompleteDatabase
from ..schemas import ForecastResponse, SimulationRequest, SimulationResponse

router = APIRouter(tags=["planning"])


@router.get("/forecast", response_model=ForecastResponse, summary="Material demand forecast with backtest")
def forecast(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    lead_time_days: int = Query(5, ge=0, le=60, description="replenishment lead time in days"),
    calendar: CalendarName = Query("single", description="shift calendar used for the demand rate"),
) -> Dict[str, Any]:
    try:
        return forecast_for_session(session, settings, lead_time_days=lead_time_days, calendar=calendar)
    except IncompleteDatabase as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/simulate", response_model=SimulationResponse, summary="What-if inventory simulation")
def simulate(
    request: SimulationRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    calendar: CalendarName = Query("single", description="shift calendar used for the demand rate"),
) -> Dict[str, Any]:
    try:
        params = SimulationParams(
            days=request.days,
            demand_multiplier=request.demand_multiplier,
            lead_time_days=request.lead_time_days,
            reorder_levels=dict(request.reorder_levels),
            opening_stock=dict(request.opening_stock),
            order_quantities=dict(request.order_quantities),
            unit_costs=dict(request.unit_costs),
        )
        return simulate_for_session(session, settings, params, calendar=calendar)
    except IncompleteDatabase as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        # unknown material in an override, negative override value, and so on
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/dashboard", response_class=HTMLResponse, summary="What-if simulator dashboard")
def dashboard() -> HTMLResponse:
    return HTMLResponse(content=DASHBOARD_HTML)
