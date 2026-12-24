"""Idempotent loader: seed the database from a seed file, as often as you like.

Every record is upserted on its natural key (item code, document reference,
warehouse name, ...), so a second run creates nothing and only rewrites values
that changed. Running the loader twice is the supported way to pick up an edited
seed without losing row identity.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from erp_validation.engine import load_seed
from erp_validation.models import Seed
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models


class SeedLoadError(RuntimeError):
    """The seed file could not be read or parsed."""


@dataclass
class LoadReport:
    seed: str
    created: int = 0
    updated: int = 0
    tables: Dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "seed": self.seed,
            "created": self.created,
            "updated": self.updated,
            "tables": dict(sorted(self.tables.items())),
        }


def _upsert(session: Session, model, lookup: Dict[str, Any], values: Dict[str, Any]) -> Tuple[Any, bool]:
    instance = session.execute(select(model).filter_by(**lookup)).scalar_one_or_none()
    if instance is None:
        instance = model(**lookup, **values)
        session.add(instance)
        session.flush()
        return instance, True
    for key, value in values.items():
        setattr(instance, key, value)
    session.flush()
    return instance, False


def _upsert_singleton(session: Session, model, values: Dict[str, Any]) -> Tuple[Any, bool]:
    """Update the single row of a table, or create it. Keyed by row identity, not by text,
    so renaming the dataset or rewording the posting policy updates in place."""
    instance = session.execute(select(model).order_by(model.id).limit(1)).scalar_one_or_none()
    if instance is None:
        instance = model(**values)
        session.add(instance)
        session.flush()
        return instance, True
    for key, value in values.items():
        setattr(instance, key, value)
    session.flush()
    return instance, False


def _sync_children(
    session: Session,
    parent,
    attribute: str,
    model,
    rows: Sequence[Dict[str, Any]],
    key: Callable[[Dict[str, Any]], Any],
    fk_field: str,
) -> Tuple[int, int]:
    """Upsert child rows by key and delete the ones the seed no longer has."""
    existing = list(getattr(parent, attribute))
    by_key = {key({column.name: getattr(row, column.name) for column in model.__table__.columns}): row for row in existing}
    created = updated = 0
    keep: List[int] = []
    for position, row in enumerate(rows, start=1):
        payload = dict(row)
        if "position" in model.__table__.columns and "position" not in payload:
            payload["position"] = position
        identity = key(payload)
        current = by_key.get(identity)
        if current is None:
            child = model(**{fk_field: parent.id}, **payload)
            session.add(child)
            session.flush()
            created += 1
            keep.append(child.id)
        else:
            for name, value in payload.items():
                setattr(current, name, value)
            session.flush()
            updated += 1
            keep.append(current.id)
    for row in existing:
        if row.id not in keep:
            session.delete(row)
    session.flush()
    return created, updated


def load(session: Session, seed: Seed, *, source: Optional[str] = None) -> LoadReport:
    """Write the whole seed into the database. Safe to call repeatedly."""
    report = LoadReport(seed=source or seed.source_path or "<memory>")
    counters = {"created": 0, "updated": 0}

    def note(created: bool) -> None:
        counters["created" if created else "updated"] += 1

    # -- dataset and company ------------------------------------------------
    _, created = _upsert_singleton(
        session,
        models.Dataset,
        {
            "name": seed.dataset,
            "classification": seed.classification,
            "generated_for": seed.generated_for,
        },
    )
    note(created)
    _, created = _upsert_singleton(
        session,
        models.Company,
        {
            "name": seed.company.name,
            "currency": seed.company.currency,
            "fiscal_year": seed.company.fiscal_year,
        },
    )
    note(created)

    # -- master data --------------------------------------------------------
    warehouses: Dict[str, models.Warehouse] = {}
    for warehouse in seed.warehouses:
        record, created = _upsert(session, models.Warehouse, {"name": warehouse.name}, {"type": warehouse.type})
        note(created)
        warehouses[warehouse.name] = record

    workstations: Dict[str, models.Workstation] = {}
    for station in seed.workstations:
        record, created = _upsert(
            session,
            models.Workstation,
            {"name": station.name},
            {"description": station.description, "minutes_per_day": station.minutes_per_day},
        )
        note(created)
        workstations[station.name] = record

    items: Dict[str, models.Item] = {}
    for item in seed.items:
        record, created = _upsert(
            session,
            models.Item,
            {"code": item.code},
            {
                "name": item.name,
                "group": item.group,
                "uom": item.uom,
                "reorder_level": item.reorder_level,
                "standard_rate": item.standard_rate,
                "on_hand": item.on_hand,
            },
        )
        note(created)
        items[item.code] = record

    def require(mapping: dict, key: str, kind: str):
        """A master record the seed references but does not declare is a load error, not a crash."""
        try:
            return mapping[key]
        except KeyError:
            raise SeedLoadError(
                f"the seed references {kind} {key!r}, which it does not declare. The validation engine "
                "reports this as REF-003 (workstations) or REF-001 (items); the service cannot load a "
                "record that depends on a missing master"
            ) from None

    routing, created = _upsert(session, models.Routing, {"name": seed.routing.name}, {})
    note(created)
    operation_rows = [
        {
            "sequence": operation.sequence,
            "operation": operation.operation,
            "workstation_id": require(workstations, operation.workstation, "workstation").id,
            "minutes_per_1000": operation.minutes_per_1000,
        }
        for operation in seed.routing.operations
    ]
    child_created, child_updated = _sync_children(
        session, routing, "operations", models.RoutingOperation, operation_rows, lambda row: row["sequence"], "routing_id"
    )
    counters["created"] += child_created
    counters["updated"] += child_updated

    bom, created = _upsert(
        session,
        models.Bom,
        {"name": seed.bom.name},
        {
            "finished_item_id": require(items, seed.bom.finished_item, "item").id,
            "quantity": seed.bom.quantity,
            "uom": seed.bom.uom,
            "scrap_percent": seed.bom.scrap_percent,
        },
    )
    note(created)
    material_rows = [
        {"item_id": require(items, line.item, "item").id, "quantity": line.quantity}
        for line in seed.bom.materials
    ]
    child_created, child_updated = _sync_children(
        session, bom, "materials", models.BomMaterial, material_rows, lambda row: row["item_id"], "bom_id"
    )
    counters["created"] += child_created
    counters["updated"] += child_updated

    customer, created = _upsert(
        session,
        models.Customer,
        {"code": seed.commercial_flow.customer.code},
        {
            "name": seed.commercial_flow.customer.name,
            "territory": seed.commercial_flow.customer.territory,
        },
    )
    note(created)

    # -- commercial documents ----------------------------------------------
    quotation_data = seed.commercial_flow.quotation
    quotation, created = _upsert(
        session,
        models.Quotation,
        {"reference": quotation_data.reference},
        {
            "date": quotation_data.date,
            "customer_id": customer.id,
            "item_id": items[quotation_data.item].id,
            "quantity": quotation_data.quantity,
            "uom": quotation_data.uom,
            "rate": quotation_data.rate,
        },
    )
    note(created)

    order_data = seed.commercial_flow.sales_order
    sales_order, created = _upsert(
        session,
        models.SalesOrder,
        {"reference": order_data.reference},
        {
            "order_date": order_data.order_date,
            "quotation_id": quotation.id,
            "customer_id": customer.id,
            "item_id": items[order_data.item].id if order_data.item else None,
            "delivery_date": order_data.delivery_date,
            "quantity": order_data.quantity,
            "uom": order_data.uom,
        },
    )
    note(created)

    # -- production documents ----------------------------------------------
    request_data = seed.production_flow.material_request
    material_request, created = _upsert(
        session,
        models.MaterialRequest,
        {"reference": request_data.reference},
        {
            "purpose": request_data.purpose,
            "sales_order_id": sales_order.id,
            "item_id": items[request_data.item].id if request_data.item else None,
            "bom_id": bom.id,
            "quantity": request_data.quantity,
            "uom": request_data.uom,
        },
    )
    note(created)

    work_data = seed.production_flow.work_order
    work_order, created = _upsert(
        session,
        models.WorkOrder,
        {"reference": work_data.reference},
        {
            "material_request_id": material_request.id,
            "item_id": items[work_data.item].id if work_data.item else None,
            "bom_id": bom.id,
            "routing_id": routing.id,
            "planned_start": work_data.planned_start,
            "planned_end": work_data.planned_end,
            "quantity": work_data.quantity,
            "uom": work_data.uom,
        },
    )
    note(created)

    checkpoint_data = seed.production_flow.quality_checkpoint
    checkpoint, created = _upsert(
        session,
        models.QualityCheckpoint,
        {"reference": checkpoint_data.reference},
        {
            "work_order_id": work_order.id,
            "outcome": checkpoint_data.outcome,
            "result": checkpoint_data.result,
            "inspector": checkpoint_data.inspector,
            "checked_at_iso": checkpoint_data.checked_at.isoformat() if checkpoint_data.checked_at else None,
            "rejected_quantity": checkpoint_data.rejected_quantity,
        },
    )
    note(created)
    criterion_rows = [{"criterion": criterion} for criterion in checkpoint_data.criteria]
    child_created, child_updated = _sync_children(
        session,
        checkpoint,
        "criteria",
        models.QCCriterion,
        criterion_rows,
        lambda row: row["position"],
        "checkpoint_id",
    )
    counters["created"] += child_created
    counters["updated"] += child_updated
    measurement_rows = [
        {
            "criterion": measurement.criterion,
            "value": measurement.value,
            "unit": measurement.unit,
            "limit_value": measurement.limit,
        }
        for measurement in checkpoint_data.measurements
    ]
    child_created, child_updated = _sync_children(
        session,
        checkpoint,
        "measurements",
        models.QCMeasurement,
        measurement_rows,
        lambda row: row["criterion"],
        "checkpoint_id",
    )
    counters["created"] += child_created
    counters["updated"] += child_updated

    note_data = seed.production_flow.delivery_note
    _, created = _upsert(
        session,
        models.DeliveryNote,
        {"reference": note_data.reference},
        {
            "work_order_id": work_order.id,
            "sales_order_id": sales_order.id,
            "warehouse_id": warehouses[note_data.warehouse].id,
            "posting_date": note_data.posting_date,
            "quantity": note_data.quantity,
            "uom": note_data.uom,
        },
    )
    note(created)

    # -- controls -----------------------------------------------------------
    control, created = _upsert_singleton(
        session,
        models.Control,
        {"posting_policy": seed.controls.posting_policy},
    )
    note(created)
    role_rows = [{"name": role} for role in seed.controls.roles]
    child_created, child_updated = _sync_children(
        session, control, "roles", models.ControlRole, role_rows, lambda row: row["position"], "control_id"
    )
    counters["created"] += child_created
    counters["updated"] += child_updated

    session.commit()
    report.created = counters["created"]
    report.updated = counters["updated"]
    report.tables = table_counts(session)
    return report


def load_path(session: Session, path: Path) -> LoadReport:
    path = Path(path)
    try:
        seed = load_seed(path)
    except Exception as exc:  # load_seed raises LoadError for every failure mode
        raise SeedLoadError(str(exc)) from exc
    return load(session, seed, source=str(path))


def table_counts(session: Session) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for name, table in sorted(models.Base.metadata.tables.items()):
        counts[name] = session.execute(select(func.count()).select_from(table)).scalar_one()
    return counts
