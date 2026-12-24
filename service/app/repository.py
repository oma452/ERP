"""Read the database back into the engine's own dataclasses.

The API validates what is stored, not what is on disk: this module rebuilds the
``erp_validation.models.Seed`` from the tables, and ``tests/test_repository.py``
asserts the result is equal, field for field, to parsing the seed file directly.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from erp_validation.models import Bom as SeedBom
from erp_validation.models import (
    CommercialFlow,
    Company,
    Controls,
    Customer,
    DeliveryNote,
    Item,
    MaterialLine,
    MaterialRequest,
    Operation,
    ProductionFlow,
    QualityCheckpoint,
    Quotation,
    Routing,
    SalesOrder,
    Seed,
    Warehouse,
    WorkOrder,
    Workstation,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models


class IncompleteDatabase(RuntimeError):
    """The database does not hold a full seed yet."""


class DocumentCardinalityError(IncompleteDatabase):
    """The database holds more than one document of a type this service treats as singular."""


#: the documents this service reads one of. ``_single`` takes the first row and the
#: query layer reads ``SELECT quantity, uom FROM sales_order``, which is right for a
#: seed with one of each and silently wrong for a database with two.
DOCUMENT_MODELS = (
    ("quotation", models.Quotation),
    ("sales order", models.SalesOrder),
    ("material request", models.MaterialRequest),
    ("work order", models.WorkOrder),
    ("quality checkpoint", models.QualityCheckpoint),
    ("delivery note", models.DeliveryNote),
)


def check_single_documents(session: Session) -> None:
    """Refuse a database that holds more than one of a document this service assumes singular."""
    counts = {
        label: session.execute(select(func.count()).select_from(model)).scalar_one()
        for label, model in DOCUMENT_MODELS
    }
    many = {label: count for label, count in counts.items() if count > 1}
    if many:
        detail = ", ".join(f"{count} {label}s" for label, count in sorted(many.items()))
        raise DocumentCardinalityError(
            f"this service answers questions about exactly one document of each type; the database holds "
            f"{detail}. Load a single seed, or read the database directly."
        )


def _single(session: Session, model, label: str):
    row = session.execute(select(model).order_by(model.id).limit(1)).scalar_one_or_none()
    if row is None:
        raise IncompleteDatabase(f"the database has no {label} record; load the seed first")
    return row


def seed_from_db(session: Session, source_path: Optional[Path] = None) -> Seed:
    check_single_documents(session)
    dataset = _single(session, models.Dataset, "dataset")
    company = _single(session, models.Company, "company")
    control = _single(session, models.Control, "control")
    routing_row = _single(session, models.Routing, "routing")
    bom_row = _single(session, models.Bom, "BOM")
    quotation_row = _single(session, models.Quotation, "quotation")
    order_row = _single(session, models.SalesOrder, "sales order")
    request_row = _single(session, models.MaterialRequest, "material request")
    work_row = _single(session, models.WorkOrder, "work order")
    checkpoint_row = _single(session, models.QualityCheckpoint, "quality checkpoint")
    note_row = _single(session, models.DeliveryNote, "delivery note")
    customer_row = _single(session, models.Customer, "customer")

    warehouses = tuple(
        Warehouse(name=row.name, type=row.type)
        for row in session.execute(select(models.Warehouse).order_by(models.Warehouse.id)).scalars()
    )
    stations = tuple(
        Workstation(name=row.name, description=row.description or "", minutes_per_day=row.minutes_per_day)
        for row in session.execute(select(models.Workstation).order_by(models.Workstation.id)).scalars()
    )
    items = tuple(
        Item(
            code=row.code,
            name=row.name,
            group=row.group,
            uom=row.uom,
            reorder_level=row.reorder_level,
            standard_rate=row.standard_rate,
            on_hand=row.on_hand,
        )
        for row in session.execute(select(models.Item).order_by(models.Item.id)).scalars()
    )

    operations = tuple(
        Operation(
            sequence=row.sequence,
            operation=row.operation,
            workstation=row.workstation.name,
            minutes_per_1000=row.minutes_per_1000,
        )
        for row in session.execute(
            select(models.RoutingOperation)
            .where(models.RoutingOperation.routing_id == routing_row.id)
            .order_by(models.RoutingOperation.sequence)
        ).scalars()
    )

    materials = tuple(
        MaterialLine(item=row.item.code, quantity=row.quantity)
        for row in session.execute(
            select(models.BomMaterial)
            .where(models.BomMaterial.bom_id == bom_row.id)
            .order_by(models.BomMaterial.id)
        ).scalars()
    )

    criteria = tuple(
        row.criterion
        for row in session.execute(
            select(models.QCCriterion)
            .where(models.QCCriterion.checkpoint_id == checkpoint_row.id)
            .order_by(models.QCCriterion.position)
        ).scalars()
    )

    from erp_validation.models import Measurement

    measurements = tuple(
        Measurement(
            criterion=row.criterion,
            value=row.value,
            unit=row.unit,
            limit=row.limit_value,
        )
        for row in session.execute(
            select(models.QCMeasurement)
            .where(models.QCMeasurement.checkpoint_id == checkpoint_row.id)
            .order_by(models.QCMeasurement.id)
        ).scalars()
    )

    roles = tuple(
        row.name
        for row in session.execute(
            select(models.ControlRole).where(models.ControlRole.control_id == control.id).order_by(models.ControlRole.position)
        ).scalars()
    )

    checked_at: Optional[datetime] = (
        datetime.fromisoformat(checkpoint_row.checked_at_iso) if checkpoint_row.checked_at_iso else None
    )

    return Seed(
        dataset=dataset.name,
        classification=dataset.classification,
        generated_for=dataset.generated_for,
        company=Company(name=company.name, currency=company.currency, fiscal_year=company.fiscal_year),
        warehouses=warehouses,
        items=items,
        routing=Routing(name=routing_row.name, operations=operations),
        bom=SeedBom(
            name=bom_row.name,
            finished_item=bom_row.finished_item.code,
            quantity=bom_row.quantity,
            materials=materials,
            uom=bom_row.uom,
            scrap_percent=bom_row.scrap_percent,
        ),
        commercial_flow=CommercialFlow(
            customer=Customer(
                code=customer_row.code, name=customer_row.name, territory=customer_row.territory
            ),
            quotation=Quotation(
                reference=quotation_row.reference,
                date=quotation_row.date,
                item=quotation_row.item.code,
                quantity=quotation_row.quantity,
                rate=quotation_row.rate,
                customer=customer_row.code if quotation_row.customer_id else None,
                uom=quotation_row.uom,
            ),
            sales_order=SalesOrder(
                reference=order_row.reference,
                delivery_date=order_row.delivery_date,
                quantity=order_row.quantity,
                item=order_row.item.code if order_row.item_id else None,
                customer=customer_row.code if order_row.customer_id else None,
                quotation=quotation_row.reference if order_row.quotation_id else None,
                order_date=order_row.order_date,
                uom=order_row.uom,
            ),
        ),
        production_flow=ProductionFlow(
            material_request=MaterialRequest(
                reference=request_row.reference,
                purpose=request_row.purpose,
                quantity=request_row.quantity,
                item=request_row.item.code if request_row.item_id else None,
                sales_order=order_row.reference if request_row.sales_order_id else None,
                bom=bom_row.name if request_row.bom_id else None,
                uom=request_row.uom,
            ),
            work_order=WorkOrder(
                reference=work_row.reference,
                planned_start=work_row.planned_start,
                planned_end=work_row.planned_end,
                quantity=work_row.quantity,
                item=work_row.item.code if work_row.item_id else None,
                material_request=request_row.reference if work_row.material_request_id else None,
                routing=routing_row.name if work_row.routing_id else None,
                bom=bom_row.name if work_row.bom_id else None,
                uom=work_row.uom,
            ),
            quality_checkpoint=QualityCheckpoint(
                reference=checkpoint_row.reference,
                criteria=criteria,
                result=checkpoint_row.result or "",
                outcome=checkpoint_row.outcome,
                inspector=checkpoint_row.inspector,
                checked_at=checked_at,
                measurements=measurements,
                work_order=work_row.reference if checkpoint_row.work_order_id else None,
                rejected_quantity=checkpoint_row.rejected_quantity,
            ),
            delivery_note=DeliveryNote(
                reference=note_row.reference,
                warehouse=note_row.warehouse.name,
                quantity=note_row.quantity,
                work_order=work_row.reference if note_row.work_order_id else None,
                sales_order=order_row.reference if note_row.sales_order_id else None,
                posting_date=note_row.posting_date,
                uom=note_row.uom,
            ),
        ),
        controls=Controls(roles=roles, posting_policy=control.posting_policy),
        workstations=stations,
        source_path=str(source_path) if source_path else None,
    )
