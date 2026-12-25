"""Typed models for the Shibl factory seed.

Standard library only. Every structural problem is raised as a `SeedError`
that names the JSON path which caused it, so a malformed seed fails loudly
and points at the offending field instead of a bare KeyError.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Mapping, Optional, Sequence, Tuple

REFERENCE_KEYS = (
    "dataset",
    "classification",
    "generated_for",
    "company",
    "warehouses",
    "items",
    "routing",
    "bom",
    "commercial_flow",
    "production_flow",
    "controls",
)


class SeedError(ValueError):
    """A seed document that cannot be parsed into the typed models."""

    def __init__(self, path: str, message: str) -> None:
        self.path = path
        self.message = message
        super().__init__(f"{path}: {message}")


# --------------------------------------------------------------------------
# primitive coercion
# --------------------------------------------------------------------------


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _object(data: Any, path: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise SeedError(path, f"expected an object, got {type(data).__name__}")
    return data


def _field(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> Any:
    if key not in data or data[key] is None:
        if required:
            raise SeedError(_join(path, key), "required field is missing")
        return None
    return data[key]


def _text(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> str:
    value = _field(data, path, key, required=required)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SeedError(_join(path, key), f"expected a string, got {type(value).__name__}")
    if required and not value.strip():
        raise SeedError(_join(path, key), "string is empty")
    return value


def _reference(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> str:
    value = _text(data, path, key, required=required)
    if value and value != value.strip():
        raise SeedError(_join(path, key), f"reference {value!r} has leading or trailing whitespace")
    return value


#: No quantity, rate or measurement in a factory seed is anywhere near this;
#: beyond it the value is a keying error (or 1e999, which JSON parses to inf)
#: and downstream arithmetic overflows instead of reporting. Rejecting at the
#: parse boundary turns a traceback into a named schema error.
MAX_MAGNITUDE = 1e12


def _number(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> Optional[float]:
    value = _field(data, path, key, required=required)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SeedError(_join(path, key), f"expected a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise SeedError(_join(path, key), f"expected a finite number, got {value!r}")
    if abs(number) > MAX_MAGNITUDE:
        raise SeedError(
            _join(path, key),
            f"{number:g} is beyond the plausible magnitude for a seed value (limit {MAX_MAGNITUDE:g})",
        )
    return number


def _integer(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> Optional[int]:
    value = _number(data, path, key, required=required)
    if value is None:
        return None
    if value != int(value):
        raise SeedError(_join(path, key), f"expected a whole number, got {value}")
    return int(value)


def _date(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> Optional[date]:
    value = _text(data, path, key, required=required)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise SeedError(_join(path, key), f"expected an ISO date (YYYY-MM-DD), got {value!r}") from exc


def _timestamp(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> Optional[datetime]:
    value = _text(data, path, key, required=required)
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SeedError(_join(path, key), f"expected an ISO 8601 timestamp, got {value!r}") from exc


def _array(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> Sequence[Any]:
    value = _field(data, path, key, required=required)
    if value is None:
        return ()
    if not isinstance(value, list):
        raise SeedError(_join(path, key), f"expected a list, got {type(value).__name__}")
    return value


def _text_list(data: Mapping[str, Any], path: str, key: str, *, required: bool = True) -> Tuple[str, ...]:
    items = []
    for index, raw in enumerate(_array(data, path, key, required=required)):
        if not isinstance(raw, str) or not raw.strip():
            raise SeedError(f"{_join(path, key)}[{index}]", "expected a non-empty string")
        items.append(raw)
    return tuple(items)



#: Keys the schema understands, by section. Anything else in the seed is
#: collected into ``Seed.unknown_fields`` and warned about (SEED-002) instead
#: of being silently ignored: a misspelt key ("reorder_levl") otherwise looks
#: exactly like a deliberate omission.
_KNOWN_KEYS = {
    "": set(REFERENCE_KEYS) | {"workstations"},
    "company": {"name", "currency", "fiscal_year"},
    "warehouses[]": {"name", "type"},
    "workstations[]": {"name", "description", "minutes_per_day"},
    "items[]": {"code", "name", "group", "uom", "reorder_level", "standard_rate", "on_hand"},
    "routing": {"name", "operations"},
    "routing.operations[]": {"sequence", "operation", "workstation", "minutes_per_1000"},
    "bom": {"name", "finished_item", "quantity", "materials", "uom", "scrap_percent"},
    "bom.materials[]": {"item", "quantity"},
    "commercial_flow": {"customer", "quotation", "sales_order"},
    "commercial_flow.customer": {"code", "name", "territory"},
    "commercial_flow.quotation": {"reference", "date", "item", "quantity", "rate", "customer", "uom"},
    "commercial_flow.sales_order": {
        "reference", "delivery_date", "quantity", "item", "customer", "quotation", "order_date", "uom",
    },
    "production_flow": {"material_request", "work_order", "quality_checkpoint", "delivery_note"},
    "production_flow.material_request": {
        "reference", "purpose", "quantity", "item", "sales_order", "bom", "uom",
    },
    "production_flow.work_order": {
        "reference", "planned_start", "planned_end", "quantity", "item",
        "material_request", "routing", "bom", "uom",
    },
    "production_flow.quality_checkpoint": {
        "reference", "criteria", "result", "outcome", "inspector", "checked_at",
        "measurements", "work_order", "rejected_quantity",
    },
    "production_flow.quality_checkpoint.measurements[]": {"criterion", "value", "unit", "limit"},
    "production_flow.delivery_note": {
        "reference", "warehouse", "quantity", "work_order", "sales_order", "posting_date", "uom",
    },
    "controls": {"roles", "posting_policy"},
}


def _unknown_fields(data: Any, path: str = "") -> Tuple[str, ...]:
    """JSON paths of keys the schema does not understand, in document order."""
    found = []
    if isinstance(data, Mapping):
        known = _KNOWN_KEYS.get(path)
        if known is not None:
            for key in data:
                if key not in known:
                    found.append(_join(path, str(key)))
        for key, value in data.items():
            found.extend(_unknown_fields(value, _join(path, str(key))))
    elif isinstance(data, list):
        for entry in data:
            found.extend(_unknown_fields(entry, f"{path}[]"))
    return tuple(found)


# --------------------------------------------------------------------------
# master data
# --------------------------------------------------------------------------


WAREHOUSE_TYPES = ("Stores", "Work In Progress", "Finished Goods")


@dataclass(frozen=True)
class Company:
    name: str
    currency: str
    fiscal_year: int

    @classmethod
    def parse(cls, data: Any, path: str = "company") -> "Company":
        raw = _object(data, path)
        fiscal = _text(raw, path, "fiscal_year")
        try:
            fiscal_year = int(fiscal)
            if len(fiscal.strip().lstrip("+-")) > 10:
                raise ValueError("year has too many digits")
        except ValueError as exc:
            raise SeedError(f"{path}.fiscal_year", f"expected a four digit year, got {fiscal!r}") from exc
        return cls(name=_text(raw, path, "name"), currency=_text(raw, path, "currency"), fiscal_year=fiscal_year)


@dataclass(frozen=True)
class Warehouse:
    name: str
    type: str

    @classmethod
    def parse(cls, data: Any, path: str) -> "Warehouse":
        raw = _object(data, path)
        return cls(name=_reference(raw, path, "name"), type=_text(raw, path, "type"))


@dataclass(frozen=True)
class Item:
    code: str
    name: str
    group: str
    uom: str
    reorder_level: Optional[float] = None
    standard_rate: Optional[float] = None
    on_hand: Optional[float] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "Item":
        raw = _object(data, path)
        return cls(
            code=_reference(raw, path, "code"),
            name=_text(raw, path, "name"),
            group=_text(raw, path, "group"),
            uom=_text(raw, path, "uom"),
            reorder_level=_number(raw, path, "reorder_level", required=False),
            standard_rate=_number(raw, path, "standard_rate", required=False),
            on_hand=_number(raw, path, "on_hand", required=False),
        )


@dataclass(frozen=True)
class Workstation:
    name: str
    description: str = ""
    minutes_per_day: Optional[float] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "Workstation":
        raw = _object(data, path)
        return cls(
            name=_reference(raw, path, "name"),
            description=_text(raw, path, "description", required=False),
            minutes_per_day=_number(raw, path, "minutes_per_day", required=False),
        )


@dataclass(frozen=True)
class Operation:
    sequence: int
    operation: str
    workstation: str
    minutes_per_1000: float

    @classmethod
    def parse(cls, data: Any, path: str) -> "Operation":
        raw = _object(data, path)
        sequence = _integer(raw, path, "sequence")
        minutes = _number(raw, path, "minutes_per_1000")
        assert sequence is not None and minutes is not None
        return cls(
            sequence=sequence,
            operation=_text(raw, path, "operation"),
            workstation=_reference(raw, path, "workstation"),
            minutes_per_1000=minutes,
        )


@dataclass(frozen=True)
class Routing:
    name: str
    operations: Tuple[Operation, ...]

    @classmethod
    def parse(cls, data: Any, path: str) -> "Routing":
        raw = _object(data, path)
        operations = tuple(
            Operation.parse(entry, f"{path}.operations[{index}]")
            for index, entry in enumerate(_array(raw, path, "operations"))
        )
        return cls(name=_reference(raw, path, "name"), operations=operations)


@dataclass(frozen=True)
class MaterialLine:
    item: str
    quantity: float

    @classmethod
    def parse(cls, data: Any, path: str) -> "MaterialLine":
        raw = _object(data, path)
        quantity = _number(raw, path, "quantity")
        assert quantity is not None
        return cls(item=_reference(raw, path, "item"), quantity=quantity)


@dataclass(frozen=True)
class Bom:
    name: str
    finished_item: str
    quantity: float
    materials: Tuple[MaterialLine, ...]
    uom: Optional[str] = None
    scrap_percent: Optional[float] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "Bom":
        raw = _object(data, path)
        quantity = _number(raw, path, "quantity")
        assert quantity is not None
        materials = tuple(
            MaterialLine.parse(entry, f"{path}.materials[{index}]")
            for index, entry in enumerate(_array(raw, path, "materials"))
        )
        return cls(
            name=_reference(raw, path, "name"),
            finished_item=_reference(raw, path, "finished_item"),
            quantity=quantity,
            materials=materials,
            uom=_text(raw, path, "uom", required=False) or None,
            scrap_percent=_number(raw, path, "scrap_percent", required=False),
        )


@dataclass(frozen=True)
class Customer:
    code: str
    name: str
    territory: str

    @classmethod
    def parse(cls, data: Any, path: str) -> "Customer":
        raw = _object(data, path)
        return cls(
            code=_reference(raw, path, "code"),
            name=_text(raw, path, "name"),
            territory=_text(raw, path, "territory"),
        )


# --------------------------------------------------------------------------
# transaction documents
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Quotation:
    reference: str
    date: date
    item: str
    quantity: float
    rate: float
    customer: Optional[str] = None
    uom: Optional[str] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "Quotation":
        raw = _object(data, path)
        issued = _date(raw, path, "date")
        quantity = _number(raw, path, "quantity")
        rate = _number(raw, path, "rate")
        assert issued is not None and quantity is not None and rate is not None
        return cls(
            reference=_reference(raw, path, "reference"),
            date=issued,
            item=_reference(raw, path, "item"),
            quantity=quantity,
            rate=rate,
            customer=_reference(raw, path, "customer", required=False) or None,
            uom=_text(raw, path, "uom", required=False) or None,
        )


@dataclass(frozen=True)
class SalesOrder:
    reference: str
    delivery_date: date
    quantity: float
    item: Optional[str] = None
    customer: Optional[str] = None
    quotation: Optional[str] = None
    order_date: Optional[date] = None
    uom: Optional[str] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "SalesOrder":
        raw = _object(data, path)
        delivery = _date(raw, path, "delivery_date")
        quantity = _number(raw, path, "quantity")
        assert delivery is not None and quantity is not None
        return cls(
            reference=_reference(raw, path, "reference"),
            delivery_date=delivery,
            quantity=quantity,
            item=_reference(raw, path, "item", required=False) or None,
            customer=_reference(raw, path, "customer", required=False) or None,
            quotation=_reference(raw, path, "quotation", required=False) or None,
            order_date=_date(raw, path, "order_date", required=False),
            uom=_text(raw, path, "uom", required=False) or None,
        )


@dataclass(frozen=True)
class MaterialRequest:
    reference: str
    purpose: str
    quantity: float
    item: Optional[str] = None
    sales_order: Optional[str] = None
    bom: Optional[str] = None
    uom: Optional[str] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "MaterialRequest":
        raw = _object(data, path)
        quantity = _number(raw, path, "quantity")
        assert quantity is not None
        return cls(
            reference=_reference(raw, path, "reference"),
            purpose=_text(raw, path, "purpose"),
            quantity=quantity,
            item=_reference(raw, path, "item", required=False) or None,
            sales_order=_reference(raw, path, "sales_order", required=False) or None,
            bom=_reference(raw, path, "bom", required=False) or None,
            uom=_text(raw, path, "uom", required=False) or None,
        )


@dataclass(frozen=True)
class WorkOrder:
    reference: str
    planned_start: date
    planned_end: date
    quantity: float
    item: Optional[str] = None
    material_request: Optional[str] = None
    routing: Optional[str] = None
    bom: Optional[str] = None
    uom: Optional[str] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "WorkOrder":
        raw = _object(data, path)
        start = _date(raw, path, "planned_start")
        end = _date(raw, path, "planned_end")
        quantity = _number(raw, path, "quantity")
        assert start is not None and end is not None and quantity is not None
        return cls(
            reference=_reference(raw, path, "reference"),
            planned_start=start,
            planned_end=end,
            quantity=quantity,
            item=_reference(raw, path, "item", required=False) or None,
            material_request=_reference(raw, path, "material_request", required=False) or None,
            routing=_reference(raw, path, "routing", required=False) or None,
            bom=_reference(raw, path, "bom", required=False) or None,
            uom=_text(raw, path, "uom", required=False) or None,
        )


@dataclass(frozen=True)
class Measurement:
    criterion: str
    value: float
    unit: str
    limit: Optional[str] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "Measurement":
        raw = _object(data, path)
        value = _number(raw, path, "value")
        assert value is not None
        return cls(
            criterion=_text(raw, path, "criterion"),
            value=value,
            unit=_text(raw, path, "unit"),
            limit=_text(raw, path, "limit", required=False) or None,
        )


@dataclass(frozen=True)
class QualityCheckpoint:
    reference: str
    criteria: Tuple[str, ...]
    result: str
    outcome: Optional[str] = None
    inspector: Optional[str] = None
    checked_at: Optional[datetime] = None
    measurements: Tuple[Measurement, ...] = ()
    work_order: Optional[str] = None
    rejected_quantity: Optional[float] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "QualityCheckpoint":
        raw = _object(data, path)
        measurements = tuple(
            Measurement.parse(entry, f"{path}.measurements[{index}]")
            for index, entry in enumerate(_array(raw, path, "measurements", required=False))
        )
        return cls(
            reference=_reference(raw, path, "reference"),
            criteria=_text_list(raw, path, "criteria"),
            result=_text(raw, path, "result", required=False),
            outcome=_text(raw, path, "outcome", required=False) or None,
            inspector=_text(raw, path, "inspector", required=False) or None,
            checked_at=_timestamp(raw, path, "checked_at", required=False),
            measurements=measurements,
            work_order=_reference(raw, path, "work_order", required=False) or None,
            rejected_quantity=_number(raw, path, "rejected_quantity", required=False),
        )


@dataclass(frozen=True)
class DeliveryNote:
    reference: str
    warehouse: str
    quantity: float
    work_order: Optional[str] = None
    sales_order: Optional[str] = None
    posting_date: Optional[date] = None
    uom: Optional[str] = None

    @classmethod
    def parse(cls, data: Any, path: str) -> "DeliveryNote":
        raw = _object(data, path)
        quantity = _number(raw, path, "quantity")
        assert quantity is not None
        return cls(
            reference=_reference(raw, path, "reference"),
            warehouse=_reference(raw, path, "warehouse"),
            quantity=quantity,
            work_order=_reference(raw, path, "work_order", required=False) or None,
            sales_order=_reference(raw, path, "sales_order", required=False) or None,
            posting_date=_date(raw, path, "posting_date", required=False),
            uom=_text(raw, path, "uom", required=False) or None,
        )


@dataclass(frozen=True)
class Controls:
    roles: Tuple[str, ...]
    posting_policy: str

    @classmethod
    def parse(cls, data: Any, path: str) -> "Controls":
        raw = _object(data, path)
        return cls(roles=_text_list(raw, path, "roles"), posting_policy=_text(raw, path, "posting_policy"))


@dataclass(frozen=True)
class CommercialFlow:
    customer: Customer
    quotation: Quotation
    sales_order: SalesOrder

    @classmethod
    def parse(cls, data: Any, path: str) -> "CommercialFlow":
        raw = _object(data, path)
        return cls(
            customer=Customer.parse(_field(raw, path, "customer"), f"{path}.customer"),
            quotation=Quotation.parse(_field(raw, path, "quotation"), f"{path}.quotation"),
            sales_order=SalesOrder.parse(_field(raw, path, "sales_order"), f"{path}.sales_order"),
        )


@dataclass(frozen=True)
class ProductionFlow:
    material_request: MaterialRequest
    work_order: WorkOrder
    quality_checkpoint: QualityCheckpoint
    delivery_note: DeliveryNote

    @classmethod
    def parse(cls, data: Any, path: str) -> "ProductionFlow":
        raw = _object(data, path)
        return cls(
            material_request=MaterialRequest.parse(_field(raw, path, "material_request"), f"{path}.material_request"),
            work_order=WorkOrder.parse(_field(raw, path, "work_order"), f"{path}.work_order"),
            quality_checkpoint=QualityCheckpoint.parse(
                _field(raw, path, "quality_checkpoint"), f"{path}.quality_checkpoint"
            ),
            delivery_note=DeliveryNote.parse(_field(raw, path, "delivery_note"), f"{path}.delivery_note"),
        )


@dataclass(frozen=True)
class Seed:
    dataset: str
    classification: str
    generated_for: str
    company: Company
    warehouses: Tuple[Warehouse, ...]
    items: Tuple[Item, ...]
    routing: Routing
    bom: Bom
    commercial_flow: CommercialFlow
    production_flow: ProductionFlow
    controls: Controls
    workstations: Tuple[Workstation, ...] = ()
    source_path: Optional[str] = None
    unknown_fields: Tuple[str, ...] = ()

    @classmethod
    def parse(cls, data: Any, path: str = "") -> "Seed":
        raw = _object(data, path or "seed")
        root = path or ""
        missing = [key for key in REFERENCE_KEYS if key not in raw]
        if missing:
            raise SeedError(root or "seed", f"missing required sections: {', '.join(missing)}")
        return cls(
            dataset=_text(raw, root, "dataset"),
            classification=_text(raw, root, "classification"),
            generated_for=_text(raw, root, "generated_for"),
            company=Company.parse(_field(raw, root, "company"), "company"),
            warehouses=tuple(
                Warehouse.parse(entry, f"warehouses[{index}]")
                for index, entry in enumerate(_array(raw, root, "warehouses"))
            ),
            items=tuple(
                Item.parse(entry, f"items[{index}]")
                for index, entry in enumerate(_array(raw, root, "items"))
            ),
            routing=Routing.parse(_field(raw, root, "routing"), "routing"),
            bom=Bom.parse(_field(raw, root, "bom"), "bom"),
            commercial_flow=CommercialFlow.parse(
                _field(raw, root, "commercial_flow"), "commercial_flow"
            ),
            production_flow=ProductionFlow.parse(
                _field(raw, root, "production_flow"), "production_flow"
            ),
            controls=Controls.parse(_field(raw, root, "controls"), "controls"),
            workstations=tuple(
                Workstation.parse(entry, f"workstations[{index}]")
                for index, entry in enumerate(_array(raw, root, "workstations", required=False))
            ),
            unknown_fields=_unknown_fields(raw),
        )

    # -- convenience lookups ------------------------------------------------

    def item(self, code: str) -> Optional[Item]:
        for candidate in self.items:
            if candidate.code == code:
                return candidate
        return None

    def warehouse(self, name: str) -> Optional[Warehouse]:
        for candidate in self.warehouses:
            if candidate.name == name:
                return candidate
        return None

    def documents(self) -> Tuple[Tuple[str, str], ...]:
        """(kind, reference) for every transaction document in the seed."""
        return (
            ("quotation", self.commercial_flow.quotation.reference),
            ("sales_order", self.commercial_flow.sales_order.reference),
            ("material_request", self.production_flow.material_request.reference),
            ("work_order", self.production_flow.work_order.reference),
            ("quality_checkpoint", self.production_flow.quality_checkpoint.reference),
            ("delivery_note", self.production_flow.delivery_note.reference),
        )
