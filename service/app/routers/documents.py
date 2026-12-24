"""The six transaction documents, one endpoint each plus an index."""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..dependencies import get_document_session
from ..schemas import DocumentList, DocumentSummary

router = APIRouter(prefix="/documents", tags=["documents"])


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _money(currency: str, value: Optional[float]) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    return {"amount": value, "currency": currency}


def _quotation(session: Session) -> Optional[Dict[str, Any]]:
    row = session.execute(select(models.Quotation).order_by(models.Quotation.id).limit(1)).scalar_one_or_none()
    if row is None:
        return None
    return {
        "type": "quotation",
        "reference": row.reference,
        "date": _iso(row.date),
        "customer": {"code": row.customer.code, "name": row.customer.name} if row.customer else None,
        "item": {"code": row.item.code, "name": row.item.name, "uom": row.item.uom},
        "quantity": row.quantity,
        "uom": row.uom,
        "rate": _money("EGP", row.rate),
        "extended_value": _money("EGP", round(row.quantity * row.rate, 2)),
        "next_document": _reference(session, models.SalesOrder),
    }


def _sales_order(session: Session) -> Optional[Dict[str, Any]]:
    row = session.execute(select(models.SalesOrder).order_by(models.SalesOrder.id).limit(1)).scalar_one_or_none()
    if row is None:
        return None
    return {
        "type": "sales-order",
        "reference": row.reference,
        "order_date": _iso(row.order_date),
        "delivery_date": _iso(row.delivery_date),
        "customer": {"code": row.customer.code, "name": row.customer.name} if row.customer else None,
        "item": {"code": row.item.code, "name": row.item.name} if row.item else None,
        "quantity": row.quantity,
        "uom": row.uom,
        "quotation": row.quotation.reference if row.quotation else None,
        "extended_value": _money(
            "EGP", round(row.quantity * row.quotation.rate, 2) if row.quotation else None
        ),
        "next_document": _reference(session, models.MaterialRequest),
    }


def _material_request(session: Session) -> Optional[Dict[str, Any]]:
    row = session.execute(
        select(models.MaterialRequest).order_by(models.MaterialRequest.id).limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "type": "material-request",
        "reference": row.reference,
        "purpose": row.purpose,
        "sales_order": row.sales_order.reference if row.sales_order else None,
        "item": {"code": row.item.code, "name": row.item.name} if row.item else None,
        "bom": row.bom.name if row.bom else None,
        "quantity": row.quantity,
        "uom": row.uom,
        "next_document": _reference(session, models.WorkOrder),
    }


def _work_order(session: Session) -> Optional[Dict[str, Any]]:
    row = session.execute(select(models.WorkOrder).order_by(models.WorkOrder.id).limit(1)).scalar_one_or_none()
    if row is None:
        return None
    return {
        "type": "work-order",
        "reference": row.reference,
        "material_request": row.material_request.reference if row.material_request else None,
        "item": {"code": row.item.code, "name": row.item.name} if row.item else None,
        "bom": row.bom.name if row.bom else None,
        "routing": row.routing.name if row.routing else None,
        "planned_start": _iso(row.planned_start),
        "planned_end": _iso(row.planned_end),
        "quantity": row.quantity,
        "uom": row.uom,
        "operations": [
            {
                "sequence": operation.sequence,
                "operation": operation.operation,
                "workstation": operation.workstation.name,
                "minutes_per_1000": operation.minutes_per_1000,
            }
            for operation in (row.routing.operations if row.routing else [])
        ],
        "next_document": _reference(session, models.QualityCheckpoint),
    }


def _quality_checkpoint(session: Session) -> Optional[Dict[str, Any]]:
    row = session.execute(
        select(models.QualityCheckpoint).order_by(models.QualityCheckpoint.id).limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "type": "quality-checkpoint",
        "reference": row.reference,
        "work_order": row.work_order.reference if row.work_order else None,
        "outcome": row.outcome,
        "result": row.result,
        "inspector": row.inspector,
        "checked_at": row.checked_at_iso,
        "rejected_quantity": row.rejected_quantity,
        "criteria": [criterion.criterion for criterion in row.criteria],
        "measurements": [
            {
                "criterion": measurement.criterion,
                "value": measurement.value,
                "unit": measurement.unit,
                "limit": measurement.limit_value,
            }
            for measurement in row.measurements
        ],
        "next_document": _reference(session, models.DeliveryNote),
    }


def _delivery_note(session: Session) -> Optional[Dict[str, Any]]:
    row = session.execute(
        select(models.DeliveryNote).order_by(models.DeliveryNote.id).limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "type": "delivery-note",
        "reference": row.reference,
        "warehouse": {"name": row.warehouse.name, "type": row.warehouse.type},
        "sales_order": row.sales_order.reference if row.sales_order else None,
        "work_order": row.work_order.reference if row.work_order else None,
        "posting_date": _iso(row.posting_date),
        "quantity": row.quantity,
        "uom": row.uom,
        "next_document": None,
    }


def _reference(session: Session, model) -> Optional[str]:
    row = session.execute(select(model).order_by(model.id).limit(1)).scalar_one_or_none()
    return row.reference if row is not None else None


BUILDERS: Dict[str, Callable[[Session], Optional[Dict[str, Any]]]] = {
    "quotation": _quotation,
    "sales-order": _sales_order,
    "material-request": _material_request,
    "work-order": _work_order,
    "quality-checkpoint": _quality_checkpoint,
    "delivery-note": _delivery_note,
}


@router.get("", response_model=DocumentList, summary="Index of every transaction document")
def list_documents(session: Session = Depends(get_document_session)) -> DocumentList:
    summaries = []
    for doc_type, builder in BUILDERS.items():
        payload = builder(session)
        if payload is None:
            continue
        summaries.append(
            DocumentSummary(
                type=doc_type,
                reference=payload["reference"],
                quantity=float(payload.get("quantity", 0)),
                uom=payload.get("uom"),
                date=payload.get("date")
                or payload.get("order_date")
                or payload.get("planned_start")
                or payload.get("checked_at")
                or payload.get("posting_date"),
                status=payload.get("outcome"),
            )
        )
    return DocumentList(count=len(summaries), documents=summaries)


@router.get("/{doc_type}", response_model=Dict[str, Any], summary="One document in full")
def get_document(doc_type: str, session: Session = Depends(get_document_session)) -> Dict[str, Any]:
    builder = BUILDERS.get(doc_type)
    if builder is None:
        raise HTTPException(
            status_code=404,
            detail=f"unknown document type {doc_type!r}; try one of {', '.join(BUILDERS)}",
        )
    payload = builder(session)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"no {doc_type} document is loaded")
    return payload
