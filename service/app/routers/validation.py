"""Engine-backed reports: validation, requirement, shortage, capacity, plan.

Every number here comes from ``erp_validation``; this module only reshapes the
engine's result for HTTP.
"""
from __future__ import annotations

from typing import Any, Dict, List

from erp_validation.engine import ValidationResult
from fastapi import APIRouter, Depends

from ..dependencies import get_validation
from ..schemas import (
    CapacityResponse,
    PlanResponse,
    RequirementResponse,
    RequirementRow,
    RuleStatus,
    ShortageResponse,
    ShortageRowModel,
    ValidationResponse,
    WorkstationLoad,
)

router = APIRouter(tags=["validation"])


@router.get("/validation", response_model=ValidationResponse, summary="Full engine report")
def validation(result: ValidationResult = Depends(get_validation)) -> Dict[str, Any]:
    return result.to_dict()


@router.get("/validation/rules", response_model=List[RuleStatus], summary="One row per rule")
def rules(result: ValidationResult = Depends(get_validation)) -> List[Dict[str, Any]]:
    return result.rule_status()


@router.get("/materials/requirement", response_model=RequirementResponse, summary="Gross material requirement")
def requirement(result: ValidationResult = Depends(get_validation)) -> RequirementResponse:
    context = result.context
    finished = context.finished_item
    return RequirementResponse(
        order_reference=result.seed.commercial_flow.sales_order.reference,
        order_quantity=context.order_quantity,
        batches=context.batches,
        bom=result.seed.bom.name,
        finished_item=result.seed.bom.finished_item,
        finished_uom=finished.uom if finished else None,
        calendar=result.config.calendar.describe(),
        rows=[
            RequirementRow(item=row.item, uom=row.uom, per_batch=row.per_batch, batches=row.batches, gross=row.gross)
            for row in context.requirements
        ],
    )


@router.get("/materials/shortage", response_model=ShortageResponse, summary="Shortage against stock and reorder levels")
def shortage(result: ValidationResult = Depends(get_validation)) -> ShortageResponse:
    rows = [
        ShortageRowModel(
            item=row.item,
            uom=row.uom,
            required=row.required,
            on_hand=row.on_hand,
            reorder_level=row.reorder_level,
            projected_balance=row.projected_balance,
            status=row.status,
            note=row.note,
        )
        for row in result.context.shortages
    ]
    summary: Dict[str, int] = {}
    for row in rows:
        summary[row.status] = summary.get(row.status, 0) + 1
    return ShortageResponse(rows=rows, summary=summary, ok=not result.findings.has_errors())


@router.get("/capacity", response_model=CapacityResponse, summary="Route load against the work-order window")
def capacity(result: ValidationResult = Depends(get_validation)) -> CapacityResponse:
    context = result.context
    work = result.seed.production_flow.work_order
    block = context.capacity
    if block is None:
        # the engine could not size the route; report the window and zeros rather than a 500
        return CapacityResponse(
            calendar=result.config.calendar.describe(),
            order_reference=work.reference,
            order_quantity=context.order_quantity,
            window_start=work.planned_start.isoformat(),
            window_end=work.planned_end.isoformat(),
            working_days=0,
            available_minutes=0.0,
            route_minutes=0.0,
            required_days=0.0,
            feasible=False,
            bottleneck=None,
            bottleneck_minutes=0.0,
            by_workstation=[],
        )
    stations = {station.name: station for station in result.seed.workstations}
    loads: List[WorkstationLoad] = []
    for workstation, minutes in sorted(block.by_workstation.items()):
        station = stations.get(workstation)
        daily = (
            station.minutes_per_day
            if station and station.minutes_per_day
            else result.config.calendar.minutes_per_day
        )
        loads.append(
            WorkstationLoad(
                workstation=workstation,
                minutes=minutes,
                days=minutes / daily if daily else 0.0,
                minutes_per_day=daily,
            )
        )
    return CapacityResponse(
        calendar=result.config.calendar.describe(),
        order_reference=work.reference,
        order_quantity=block.order_quantity,
        window_start=work.planned_start.isoformat(),
        window_end=work.planned_end.isoformat(),
        working_days=block.working_days,
        available_minutes=block.available_minutes,
        route_minutes=block.route_minutes,
        required_days=block.required_days,
        feasible=block.feasible,
        bottleneck=block.bottleneck,
        bottleneck_minutes=block.bottleneck_minutes,
        by_workstation=loads,
    )


@router.get("/import-plan", response_model=PlanResponse, summary="Ordered dry-run import plan")
def import_plan(result: ValidationResult = Depends(get_validation)) -> PlanResponse:
    return PlanResponse(
        dataset=result.seed.dataset,
        mode="OFFLINE DRY RUN - no records are created",
        ok=result.ok,
        steps=[
            {
                "key": step.key,
                "sequence": step.sequence,
                "doctype": step.doctype,
                "reference": step.reference,
                "status": step.status,
                "depends_on": list(step.depends_on),
                "blocked_by": list(step.blocked_by),
                "payload": step.payload,
            }
            for step in result.plan
        ],
    )
