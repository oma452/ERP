"""The validation rules.

Each rule is a function `(Context, Findings) -> None`. It records an ERROR when
the seed violates the rule, a WARN when the seed cannot be checked without an
assumption, and nothing at all when the rule passes. A rule that never runs is
reported as SKIPPED, never as passed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from .context import CapacityResult, Context, Requirement, ShortageRow
from .findings import Findings
from .models import WAREHOUSE_TYPES
from .units import DeclaredConversion, UnitError, canonical


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    section: str
    check: Callable[[Context, Findings], None]


RULES: List[Rule] = []


def rule(rule_id: str, title: str, section: str):
    def register(func: Callable[[Context, Findings], None]) -> Callable[[Context, Findings], None]:
        RULES.append(Rule(id=rule_id, title=title, section=section, check=func))
        return func

    return register


def _fmt(value: float) -> str:
    if value != value or value in (float("inf"), float("-inf")) or abs(value) > 1e15:
        return f"{value:g}"
    if value == int(value):
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


# ==========================================================================
# seed metadata
# ==========================================================================


@rule("SEED-001", "the dataset is marked synthetic", "seed")
def seed_classification(ctx: Context, findings: Findings) -> None:
    classification = ctx.seed.classification.upper()
    if "SYNTHETIC" not in classification:
        findings.error(
            "SEED-001",
            "classification",
            f"classification is {ctx.seed.classification!r}; a seed without the word SYNTHETIC "
            "may contain real operational data and must not be imported",
        )
    if "NOT FOR PRODUCTION" not in classification and "NOT FOR POSTING" not in classification:
        findings.warn(
            "SEED-001",
            "classification",
            f"classification {ctx.seed.classification!r} does not forbid production use",
        )


@rule("SEED-002", "company, currency and fiscal year are stated", "seed")
def seed_metadata(ctx: Context, findings: Findings) -> None:
    company = ctx.seed.company
    if len(company.currency) != 3 or not company.currency.isalpha():
        findings.error(
            "SEED-002", "company.currency", f"{company.currency!r} is not a three letter currency code"
        )
    if not 1990 <= company.fiscal_year <= 2100:
        findings.error(
            "SEED-002", "company.fiscal_year", f"{company.fiscal_year} is not a plausible fiscal year"
        )
    if not ctx.seed.generated_for.strip():
        findings.error("SEED-002", "generated_for", "the seed does not say what it was generated for")
    if ctx.seed.unknown_fields:
        findings.warn(
            "SEED-002",
            "seed",
            "the seed carries field(s) the schema does not understand, so they were ignored: "
            + ", ".join(ctx.seed.unknown_fields)
            + ". A misspelt key looks exactly like a deliberate omission",
        )


@rule("SEED-003", "document references are unique", "seed")
def seed_unique_references(ctx: Context, findings: Findings) -> None:
    seen = {}
    for kind, reference in ctx.seed.documents():
        key = reference.strip().upper()
        if key in seen:
            findings.error(
                "SEED-003",
                reference,
                f"{kind} reuses the reference already used by {seen[key]}; traceability would be ambiguous",
            )
        else:
            seen[key] = kind
    if not seen:
        findings.error("SEED-003", "documents", "the seed contains no transaction documents")


@rule("SEED-004", "roles and posting policy are declared", "seed")
def seed_controls(ctx: Context, findings: Findings) -> None:
    controls = ctx.seed.controls
    if len(controls.roles) < 3:
        findings.error(
            "SEED-004", "controls.roles", f"only {len(controls.roles)} role(s) declared; segregation of duties needs at least 3"
        )
    if len(set(role.strip().lower() for role in controls.roles)) != len(controls.roles):
        findings.error("SEED-004", "controls.roles", "the same role is declared twice")
    if "no" not in controls.posting_policy.lower():
        findings.warn(
            "SEED-004",
            "controls.posting_policy",
            f"posting policy {controls.posting_policy!r} does not read as a prohibition",
        )


# ==========================================================================
# referential integrity
# ==========================================================================


@rule("REF-001", "every referenced item exists in the item master", "referential")
def ref_items(ctx: Context, findings: Findings) -> None:
    references: List[Tuple[str, str]] = [
        ("commercial_flow.quotation.item", ctx.quotation.item),
        ("bom.finished_item", ctx.bom.finished_item),
    ]
    if ctx.sales_order.item:
        references.append(("commercial_flow.sales_order.item", ctx.sales_order.item))
    if ctx.material_request.item:
        references.append(("production_flow.material_request.item", ctx.material_request.item))
    if ctx.work_order.item:
        references.append(("production_flow.work_order.item", ctx.work_order.item))
    for index, line in enumerate(ctx.bom.materials):
        references.append((f"bom.materials[{index}].item", line.item))

    for path, code in references:
        if code not in ctx.items:
            findings.error(
                "REF-001",
                code,
                f"{path} references item {code!r}, which is not in the item master "
                f"({', '.join(sorted(ctx.items)) or 'empty'})",
            )
    seen_codes = {}
    for index, code in enumerate([item.code for item in ctx.seed.items]):
        if not code:
            findings.error("REF-001", f"items[{index}].code", "item has no code")
        elif code in seen_codes:
            findings.error(
                "REF-001",
                code,
                f"item code {code!r} is declared twice (items[{seen_codes[code]}] and items[{index}]); "
                "the master is indexed by code, so one record silently overwrites the other",
            )
        else:
            seen_codes[code] = index


@rule("REF-002", "every referenced warehouse exists and suits its use", "referential")
def ref_warehouses(ctx: Context, findings: Findings) -> None:
    seen_names = {}
    for index, warehouse in enumerate(ctx.seed.warehouses):
        if warehouse.name in seen_names:
            findings.error(
                "REF-002",
                warehouse.name,
                f"warehouse {warehouse.name!r} is declared twice "
                f"(warehouses[{seen_names[warehouse.name]}] and warehouses[{index}]); "
                "the master is indexed by name, so one record silently overwrites the other",
            )
        else:
            seen_names[warehouse.name] = index
        if warehouse.type not in WAREHOUSE_TYPES:
            findings.error(
                "REF-002",
                warehouse.name,
                f"warehouses[{index}].type {warehouse.type!r} is not one of {', '.join(WAREHOUSE_TYPES)}",
            )
    for name in ctx.warehouses:
        if name != name.strip():
            findings.error("REF-002", name, "warehouse name has leading or trailing whitespace")

    note = ctx.delivery_note.warehouse
    target = ctx.warehouses.get(note)
    if target is None:
        findings.error(
            "REF-002",
            note,
            f"delivery note {ctx.delivery_note.reference} dispatches from warehouse {note!r}, which is not declared "
            f"({', '.join(sorted(ctx.warehouses)) or 'none'})",
        )
    elif target.type != "Finished Goods":
        findings.error(
            "REF-002",
            note,
            f"delivery note {ctx.delivery_note.reference} dispatches from a {target.type!r} warehouse; "
            "finished goods must leave from a Finished Goods warehouse",
        )

    if not any(warehouse.type == "Work In Progress" for warehouse in ctx.seed.warehouses):
        findings.warn(
            "REF-002",
            "warehouses",
            "no Work In Progress warehouse is declared, so in-process material has nowhere to be recorded",
        )


@rule("REF-003", "every referenced workstation exists", "referential")
def ref_workstations(ctx: Context, findings: Findings) -> None:
    declared = ctx.seed.workstations
    seen_stations = {}
    for index, station in enumerate(declared):
        key = station.name.strip().upper()
        if key in seen_stations:
            findings.error(
                "REF-003",
                station.name,
                f"workstation {station.name!r} is declared twice "
                f"(workstations[{seen_stations[key]}] and workstations[{index}]); "
                "stations are looked up by name, so one record silently overwrites the other",
            )
        else:
            seen_stations[key] = index
    known = {station.name.strip().upper() for station in declared}
    for operation in ctx.seed.routing.operations:
        if not known:
            findings.error(
                "REF-003",
                operation.workstation,
                f"routing {ctx.seed.routing.name} operation {operation.sequence} "
                f"({operation.operation}) runs on workstation {operation.workstation!r}, "
                "but the seed declares no workstation master at all",
            )
        elif operation.workstation.strip().upper() not in known:
            findings.error(
                "REF-003",
                operation.workstation,
                f"routing {ctx.seed.routing.name} operation {operation.sequence} references "
                f"workstation {operation.workstation!r}, which is not declared "
                f"({', '.join(sorted(known))})",
            )


@rule("REF-004", "the work order names the routing it runs", "referential")
def ref_routing(ctx: Context, findings: Findings) -> None:
    routing_name = ctx.seed.routing.name
    declared = ctx.work_order.routing
    if declared:
        if declared != routing_name:
            findings.error(
                "REF-004",
                ctx.work_order.reference,
                f"work order references routing {declared!r} but the seed only defines {routing_name!r}",
            )
    else:
        findings.warn(
            "REF-004",
            ctx.work_order.reference,
            f"work order does not name a routing; the engine assumed the single routing in the seed "
            f"({routing_name}). A work order without a routing reference cannot be checked on a real import",
        )
    if not ctx.seed.routing.operations:
        findings.error("REF-004", routing_name, "routing has no operations")


@rule("REF-005", "material request and work order point at the BOM", "referential")
def ref_bom(ctx: Context, findings: Findings) -> None:
    bom_name = ctx.bom.name
    for label, declared in (
        ("material request", ctx.material_request.bom),
        ("work order", ctx.work_order.bom),
    ):
        if declared is None:
            findings.warn(
                "REF-005",
                label,
                f"{label} does not reference a BOM; the engine assumed {bom_name!r}, the only BOM in the seed",
            )
        elif declared != bom_name:
            findings.error(
                "REF-005",
                label,
                f"{label} references BOM {declared!r} but the seed defines {bom_name!r}",
            )
    if not ctx.bom.materials:
        findings.error("REF-005", bom_name, "the BOM has no material lines, so no requirement can be derived")


@rule("REF-006", "quotation to sales order to material request to work order to delivery note is linked", "referential")
def ref_chain(ctx: Context, findings: Findings) -> None:
    quotation, order = ctx.quotation, ctx.sales_order
    request, work = ctx.material_request, ctx.work_order
    note, qc = ctx.delivery_note, ctx.quality

    links = (
        ("quotation -> sales order", "commercial_flow.sales_order.quotation", order.quotation, quotation.reference),
        ("sales order -> material request", "production_flow.material_request.sales_order", request.sales_order, order.reference),
        ("material request -> work order", "production_flow.work_order.material_request", work.material_request, request.reference),
        ("work order -> QC checkpoint", "production_flow.quality_checkpoint.work_order", qc.work_order, work.reference),
        ("work order -> delivery note", "production_flow.delivery_note.work_order", note.work_order, work.reference),
    )

    dangling = False
    for label, path, declared, expected in links:
        if declared is None:
            if ctx.config.allow_positional_links:
                findings.warn(
                    "REF-006",
                    label,
                    f"no explicit link: {path} is absent, so {label} is only implied by the seed's structure. "
                    f"An import would carry no back-reference to {expected}",
                )
            else:
                dangling = True
                findings.error(
                    "REF-006",
                    label,
                    f"{path} is required but absent; {label} cannot be traced to {expected}",
                )
        elif declared != expected:
            dangling = True
            findings.error(
                "REF-006",
                label,
                f"{path} points at {declared!r} but the chain expects {expected!r}",
            )

    if not dangling:
        findings.info(
            "REF-006",
            "chain",
            "demand chain intact: "
            + " -> ".join(
                [quotation.reference, order.reference, request.reference, work.reference, qc.reference, note.reference]
            ),
        )


@rule("REF-007", "the customer is referenced by the quotation and the sales order", "referential")
def ref_customer(ctx: Context, findings: Findings) -> None:
    customer = ctx.seed.commercial_flow.customer
    for label, declared in (("quotation", ctx.quotation.customer), ("sales order", ctx.sales_order.customer)):
        if declared is None:
            findings.warn(
                "REF-007",
                label,
                f"{label} does not reference a customer; the engine assumed {customer.code!r}, the only customer in the seed",
            )
        elif declared != customer.code:
            findings.error(
                "REF-007",
                label,
                f"{label} references customer {declared!r} but the seed defines {customer.code!r}",
            )


@rule("REF-008", "every document in the chain is for the item the BOM builds", "referential")
def ref_item_chain(ctx: Context, findings: Findings) -> None:
    """The chain must sell what it manufactures.

    Existence is REF-001's job. This rule asks the question a plant manager asks
    first: is the thing on the sales order the thing the BOM builds? Without it a
    seed can quote and ship raw film while the work order manufactures pouches
    and every other rule still passes.
    """
    built = ctx.bom.finished_item
    documents = (
        ("quotation", ctx.quotation.reference, ctx.quotation.item),
        ("sales order", ctx.sales_order.reference, ctx.sales_order.item),
        ("material request", ctx.material_request.reference, ctx.material_request.item),
        ("work order", ctx.work_order.reference, ctx.work_order.item),
    )
    for label, reference, item in documents:
        if item is None:
            continue
        if item != built:
            findings.error(
                "REF-008",
                reference,
                f"{label} is for item {item!r} but {ctx.bom.name} builds {built!r}; "
                "the chain would sell one item and manufacture another",
            )


# ==========================================================================
# quantity reconciliation
# ==========================================================================


@rule("QTY-001", "the BOM is structurally usable", "quantity")
def qty_bom_structure(ctx: Context, findings: Findings) -> None:
    if ctx.bom.quantity <= 0:
        findings.error(
            "QTY-001", ctx.bom.name, f"BOM base quantity is {_fmt(ctx.bom.quantity)}; it must be greater than zero"
        )
    if not ctx.bom.materials:
        findings.error("QTY-001", ctx.bom.name, "the BOM has no material lines")
    seen = {}
    for index, line in enumerate(ctx.bom.materials):
        if line.quantity <= 0:
            findings.error(
                "QTY-001",
                line.item,
                f"bom.materials[{index}] quantity is {_fmt(line.quantity)}; a component cannot be zero or negative",
            )
        if line.item in seen:
            findings.error(
                "QTY-001",
                line.item,
                f"component appears on two BOM lines (index {seen[line.item]} and {index}); "
                "the requirement would be split across them",
            )
        seen[line.item] = index
    scrap = ctx.config.scrap_for(ctx.bom.scrap_percent)
    if not 0 <= scrap < 1:
        findings.error("QTY-001", ctx.bom.name, f"scrap allowance {scrap:g} is not a fraction between 0 and 1")


@rule("QTY-002", "gross material requirement follows the order quantity", "quantity")
def qty_requirement(ctx: Context, findings: Findings) -> None:
    if ctx.bom.quantity <= 0 or not ctx.bom.materials:
        findings.error("QTY-002", ctx.bom.name, "cannot derive a requirement from an empty or zero-based BOM")
        return

    order_quantity = ctx.sales_order.quantity
    if order_quantity <= 0:
        findings.error(
            "QTY-002", ctx.sales_order.reference, f"order quantity is {_fmt(order_quantity)}; nothing to build"
        )
        return

    ctx.order_quantity = order_quantity
    batches = ctx.batch_count(order_quantity)
    ctx.batches = batches
    ctx.production_quantity = ctx.planned_quantity(order_quantity)
    scrap = ctx.config.scrap_for(ctx.bom.scrap_percent)

    if abs(order_quantity / ctx.bom.quantity - batches) > 1e-9:
        findings.info(
            "QTY-002",
            ctx.sales_order.reference,
            f"order quantity {_fmt(order_quantity)} is not a whole multiple of the BOM base "
            f"{_fmt(ctx.bom.quantity)}; the engine rounds up to {batches} batch(es), which over-supplies material",
        )

    requirements = []
    for line in ctx.bom.materials:
        item = ctx.items.get(line.item)
        uom = item.uom if item else "?"
        gross = batches * line.quantity * (1.0 + scrap)
        requirements.append(Requirement(item=line.item, uom=uom, per_batch=line.quantity, batches=batches, gross=gross))
    ctx.requirements = requirements

    if scrap == 0:
        findings.info(
            "QTY-002",
            ctx.bom.name,
            "no scrap or process-loss allowance is declared, so the requirement is a theoretical minimum",
        )
    summary = ", ".join(f"{row.item} {_fmt(row.gross)} {row.uom}" for row in requirements)
    findings.info(
        "QTY-002",
        ctx.sales_order.reference,
        f"{batches} x {_fmt(ctx.bom.quantity)} {ctx.finished_item.uom if ctx.finished_item else '?'} "
        f"for {_fmt(order_quantity)} ordered -> gross requirement {summary}",
    )

@rule("QTY-003", "quantities agree across the demand chain", "quantity")
def qty_chain(ctx: Context, findings: Findings) -> None:
    chain = (
        ("quotation", ctx.quotation.reference, ctx.quotation.quantity),
        ("sales order", ctx.sales_order.reference, ctx.sales_order.quantity),
        ("material request", ctx.material_request.reference, ctx.material_request.quantity),
        ("work order", ctx.work_order.reference, ctx.work_order.quantity),
        ("delivery note", ctx.delivery_note.reference, ctx.delivery_note.quantity),
    )
    reference_number = chain[1][2]  # the sales order is what the chain is measured against
    for label, reference, quantity in chain:
        if quantity <= 0:
            findings.error("QTY-003", reference, f"{label} quantity is {_fmt(quantity)}; it must be positive")
        elif not ctx.quantity_matches(quantity, reference_number):
            findings.error(
                "QTY-003",
                reference,
                f"{label} quantity {_fmt(quantity)} disagrees with the sales order quantity "
                f"{_fmt(reference_number)} (tolerance {_fmt(ctx.config.quantity_tolerance)})",
            )


@rule("QTY-004", "the material request covers what the order needs", "quantity")
def qty_material_request(ctx: Context, findings: Findings) -> None:
    request = ctx.material_request
    if request.purpose.strip().lower() not in ("manufacture", "manufacturing", "material transfer for manufacture"):
        findings.error(
            "QTY-004",
            request.reference,
            f"material request purpose is {request.purpose!r}; manufacturing demand must be raised as 'Manufacture'",
        )
    if ctx.order_quantity and request.quantity < ctx.order_quantity - 1e-9:
        findings.error(
            "QTY-004",
            request.reference,
            f"material request covers {_fmt(request.quantity)} units but the order needs {_fmt(ctx.order_quantity)}",
        )


@rule("QTY-005", "stock on hand and reorder levels are reconciled against the requirement", "quantity")
def qty_shortage(ctx: Context, findings: Findings) -> None:
    for item in ctx.seed.items:
        if item.on_hand is not None and item.on_hand < 0:
            findings.error(
                "QTY-005", item.code, f"opening stock is {_fmt(item.on_hand)} {item.uom}; stock cannot be negative"
            )
        if item.reorder_level is not None and item.reorder_level < 0:
            findings.error(
                "QTY-005",
                item.code,
                f"reorder level is {_fmt(item.reorder_level)} {item.uom}; a replenishment trigger cannot be negative",
            )
    rows: List[ShortageRow] = []
    unknown: List[str] = []
    short: List[str] = []
    below: List[str] = []

    for requirement in ctx.requirements:
        item = ctx.items.get(requirement.item)
        reorder = item.reorder_level if item else None
        on_hand = item.on_hand if item else None

        if on_hand is None and ctx.config.assume_zero_stock:
            on_hand = 0.0

        if on_hand is None:
            status = "UNKNOWN"
            note = "no on-hand quantity is recorded for this item, so the requirement cannot be netted"
            projected = None
            unknown.append(requirement.item)
        else:
            projected = on_hand - requirement.gross
            if projected < -1e-9:
                status = "SHORT"
                note = f"short by {_fmt(abs(projected))} {requirement.uom}"
                short.append(requirement.item)
            elif reorder is not None and projected < reorder:
                status = "BELOW_REORDER"
                note = (
                    f"covered, but the balance after issue ({_fmt(projected)}) falls below the "
                    f"reorder level ({_fmt(reorder)})"
                )
                below.append(requirement.item)
            else:
                status = "COVERED"
                note = "on hand covers the requirement without breaching the reorder level"

        rows.append(
            ShortageRow(
                item=requirement.item,
                uom=requirement.uom,
                required=requirement.gross,
                on_hand=on_hand,
                reorder_level=reorder,
                projected_balance=projected,
                status=status,
                note=note,
            )
        )
    ctx.shortages = rows

    for requirement in ctx.requirements:
        item = ctx.items.get(requirement.item)
        if item and item.reorder_level is not None and requirement.gross > item.reorder_level:
            findings.warn(
                "QTY-005",
                requirement.item,
                f"gross requirement {_fmt(requirement.gross)} {requirement.uom} exceeds the declared reorder level "
                f"{_fmt(item.reorder_level)}; a single order consumes more than the replenishment trigger",
            )

    for code in short:
        row = next(entry for entry in rows if entry.item == code)
        findings.error("QTY-005", code, row.note)
    for code in below:
        row = next(entry for entry in rows if entry.item == code)
        findings.warn("QTY-005", code, row.note)
    if unknown:
        findings.warn(
            "QTY-005",
            ", ".join(unknown),
            "the seed records no opening stock, so no shortage can be proved or disproved; the engine reports the "
            "requirement and the reorder level and refuses to assume zero",
        )


@rule("QTY-006", "the delivery note does not exceed what was produced", "quantity")
def qty_delivery(ctx: Context, findings: Findings) -> None:
    note = ctx.delivery_note
    if note.quantity > ctx.work_order.quantity + 1e-9:
        findings.error(
            "QTY-006",
            note.reference,
            f"delivery note ships {_fmt(note.quantity)} but the work order only produced {_fmt(ctx.work_order.quantity)}",
        )
    if ctx.quality.rejected_quantity is not None and ctx.quality.rejected_quantity < 0:
        findings.error(
            "QTY-006",
            ctx.quality.reference,
            f"rejected quantity is {_fmt(ctx.quality.rejected_quantity)}; inspection cannot reject a negative amount",
        )
    if ctx.quality.rejected_quantity:
        available = ctx.work_order.quantity - ctx.quality.rejected_quantity
        if note.quantity > available + 1e-9:
            findings.error(
                "QTY-006",
                note.reference,
                f"delivery note ships {_fmt(note.quantity)} but only {_fmt(available)} units passed inspection "
                f"({_fmt(ctx.quality.rejected_quantity)} rejected)",
            )


# ==========================================================================
# unit of measure
# ==========================================================================


@rule("UOM-001", "every item declares a known unit of measure", "uom")
def uom_registry(ctx: Context, findings: Findings) -> None:
    for item in ctx.seed.items:
        try:
            canonical(item.uom)
        except UnitError as exc:
            findings.error("UOM-001", item.code, f"item unit {item.uom!r} is not usable: {exc}")


@rule("UOM-002", "the BOM base quantity is expressed in the finished good's unit", "uom")
def uom_bom_base(ctx: Context, findings: Findings) -> None:
    finished = ctx.finished_item
    if finished is None:
        findings.error("UOM-002", ctx.bom.finished_item, "the BOM's finished item is not in the item master")
        return
    try:
        finished_uom = canonical(finished.uom)
    except UnitError as exc:
        findings.error("UOM-002", finished.code, f"finished good unit is unusable: {exc}")
        return

    if ctx.bom.uom:
        try:
            declared = canonical(ctx.bom.uom)
        except UnitError as exc:
            findings.error("UOM-002", ctx.bom.name, f"BOM unit is unusable: {exc}")
            return
        if declared != finished_uom:
            findings.error(
                "UOM-002",
                ctx.bom.name,
                f"BOM base quantity is expressed in {declared} but the finished good {finished.code} is stocked in "
                f"{finished_uom}; every requirement would be scaled by the wrong factor",
            )
    else:
        findings.warn(
            "UOM-002",
            ctx.bom.name,
            f"the BOM does not state the unit of its base quantity; the engine assumed {finished_uom}, "
            f"the unit of {finished.code}",
        )

    if finished.group.lower() != "finished good":
        findings.warn(
            "UOM-002",
            finished.code,
            f"the BOM builds {finished.code}, which is grouped as {finished.group!r} rather than 'Finished Good'",
        )


@rule("UOM-003", "components convert into the finished good's unit", "uom")
def uom_conversion(ctx: Context, findings: Findings) -> None:
    finished = ctx.finished_item
    if finished is None or not ctx.bom.materials:
        findings.error("UOM-003", ctx.bom.name, "cannot derive a conversion without a finished good and components")
        return
    try:
        finished_uom = canonical(finished.uom)
    except UnitError as exc:
        findings.error("UOM-003", finished.code, f"finished good unit is unusable: {exc}")
        return

    for index, line in enumerate(ctx.bom.materials):
        item = ctx.items.get(line.item)
        if item is None:
            findings.error("UOM-003", line.item, f"bom.materials[{index}] references an unknown item")
            continue
        try:
            component_uom = canonical(item.uom)
        except UnitError as exc:
            findings.error("UOM-003", line.item, f"component unit is unusable: {exc}")
            continue
        try:
            conversion = DeclaredConversion(
                finished_uom=finished_uom,
                component_uom=component_uom,
                base_quantity=ctx.bom.quantity,
                component_quantity=line.quantity,
            )
            factor = conversion.per_finished_unit()
        except UnitError as exc:
            findings.error("UOM-003", line.item, f"conversion cannot be derived: {exc}")
            continue
        if factor <= 0:
            findings.error(
                "UOM-003", line.item, f"derived conversion {factor:g} {component_uom}/{finished_uom} is not positive"
            )
            continue
        findings.info(
            "UOM-003",
            line.item,
            f"{finished.code} ({finished_uom}) consumes {conversion.describe()}",
        )


@rule("UOM-004", "order quantities are stated in the finished good's unit", "uom")
def uom_order_quantity(ctx: Context, findings: Findings) -> None:
    finished = ctx.finished_item
    if finished is None:
        return
    try:
        finished_uom = canonical(finished.uom)
    except UnitError:
        return
    documents = (
        ("quotation", ctx.quotation.reference, ctx.quotation.uom),
        ("sales order", ctx.sales_order.reference, ctx.sales_order.uom),
        ("material request", ctx.material_request.reference, ctx.material_request.uom),
        ("work order", ctx.work_order.reference, ctx.work_order.uom),
        ("delivery note", ctx.delivery_note.reference, ctx.delivery_note.uom),
    )
    missing = []
    for label, reference, uom in documents:
        if uom is None:
            missing.append(label)
            continue
        try:
            declared = canonical(uom)
        except UnitError as exc:
            findings.error("UOM-004", reference, f"{label} unit is unusable: {exc}")
            continue
        if declared != finished_uom:
            findings.error(
                "UOM-004",
                reference,
                f"{label} states its quantity in {declared} but the finished good is stocked in {finished_uom}",
            )
    if missing:
        findings.warn(
            "UOM-004",
            ", ".join(missing),
            f"no unit is stated on {', '.join(missing)}; the engine assumed {finished_uom} from {finished.code}",
        )


# ==========================================================================
# capacity
# ==========================================================================


def _route_load(ctx: Context, quantity: float) -> Tuple[float, dict]:
    """Machine-minutes on each station for a production quantity.

    The quantity is what the plan builds, not what was ordered: an order that
    rounds up to a whole batch is produced at the batch quantity, so sizing the
    route on the ordered number understates the load by up to one batch.
    """
    by_workstation: dict = {}
    total = 0.0
    for operation in ctx.seed.routing.operations:
        minutes = operation.minutes_per_1000 * quantity / 1000.0
        total += minutes
        by_workstation[operation.workstation] = by_workstation.get(operation.workstation, 0.0) + minutes
    return total, by_workstation


def station_capacity(ctx: Context, workstation: str) -> Tuple[float, bool]:
    """(productive minutes per day, whether the seed declares a usable one).

    A station that declares nothing, or declares something that is not a capacity
    (zero or negative), falls back to the calendar and is reported by CAP-004.
    """
    for station in ctx.seed.workstations:
        if station.name.strip().upper() == workstation.strip().upper():
            if station.minutes_per_day is not None and station.minutes_per_day > 0:
                return float(station.minutes_per_day), True
            return ctx.config.calendar.minutes_per_day, False
    return ctx.config.calendar.minutes_per_day, False


@rule("CAP-001", "the route is well formed", "capacity")
def cap_route(ctx: Context, findings: Findings) -> None:
    operations = ctx.seed.routing.operations
    if not operations:
        findings.error("CAP-001", ctx.seed.routing.name, "the routing has no operations")
        return
    sequences = [operation.sequence for operation in operations]
    if len(set(sequences)) != len(sequences):
        findings.error("CAP-001", ctx.seed.routing.name, f"duplicate operation sequences: {sequences}")
    if sequences != sorted(sequences):
        findings.warn("CAP-001", ctx.seed.routing.name, f"operations are not listed in sequence order: {sequences}")
    for operation in operations:
        if operation.sequence <= 0:
            findings.error(
                "CAP-001",
                operation.workstation,
                f"operation sequence is {operation.sequence}; sequences start at 1",
            )
        if operation.minutes_per_1000 <= 0:
            findings.error(
                "CAP-001",
                operation.workstation,
                f"operation {operation.sequence} ({operation.operation}) has a non-positive run time",
            )
    if ctx.order_quantity <= 0:
        findings.error("CAP-001", ctx.sales_order.reference, "cannot size a route without an order quantity")


@rule("CAP-002", "the work order window contains working time", "capacity")
def cap_window(ctx: Context, findings: Findings) -> None:
    work = ctx.work_order
    if work.planned_end < work.planned_start:
        findings.error(
            "CAP-002",
            work.reference,
            f"planned end {work.planned_end} is before planned start {work.planned_start}",
        )
        return
    days = ctx.config.calendar.working_days_between(work.planned_start, work.planned_end)
    if not days:
        findings.error(
            "CAP-002",
            work.reference,
            f"the window {work.planned_start} to {work.planned_end} contains no working day under "
            f"{ctx.config.calendar.describe()}",
        )


@rule("CAP-003", "the route fits inside the work order window", "capacity")
def cap_feasibility(ctx: Context, findings: Findings) -> None:
    work = ctx.work_order
    if ctx.order_quantity <= 0 or not ctx.seed.routing.operations:
        findings.error("CAP-003", work.reference, "capacity cannot be evaluated without a route and an order quantity")
        return
    calendar = ctx.config.calendar
    produced = ctx.production_quantity or ctx.order_quantity
    route_minutes, by_workstation = _route_load(ctx, produced)
    working_days = calendar.working_days_between(work.planned_start, work.planned_end)
    days = len(working_days)

    station_days = {}
    station_daily = {}
    for workstation, minutes in by_workstation.items():
        daily, _declared = station_capacity(ctx, workstation)
        station_daily[workstation] = daily
        station_days[workstation] = minutes / daily
    bottleneck = max(station_days, key=lambda key: station_days[key]) if station_days else None
    required_days = station_days[bottleneck] if bottleneck else 0.0
    available = days * calendar.minutes_per_day
    over = [station for station in sorted(station_days) if station_days[station] > days + 1e-9]

    ctx.capacity = CapacityResult(
        order_quantity=ctx.order_quantity,
        production_quantity=produced,
        route_minutes=route_minutes,
        working_days=days,
        available_minutes=available,
        required_days=required_days,
        feasible=bool(working_days) and not over,
        by_workstation=by_workstation,
        bottleneck=bottleneck,
        bottleneck_minutes=by_workstation.get(bottleneck, 0.0) if bottleneck else 0.0,
    )

    if not ctx.capacity.feasible:
        detail = "; ".join(
            f"{station} needs {station_days[station]:.2f} day(s) at {_fmt(station_daily[station])} min/day"
            for station in over
        ) or "the window contains no working day at all"
        findings.error(
            "CAP-003",
            work.reference,
            f"route needs {_fmt(route_minutes)} machine-minutes to build {_fmt(produced)} units "
            f"({ctx.batches} batch(es) of {_fmt(ctx.bom.quantity)}) but the window {work.planned_start} to "
            f"{work.planned_end} offers {days} working day(s) under {calendar.name}: {detail}",
            route_minutes=route_minutes,
            production_quantity=produced,
            available_days=days,
            over_capacity=over,
        )
    else:
        findings.info(
            "CAP-003",
            work.reference,
            f"{_fmt(route_minutes)} machine-minutes for {_fmt(produced)} units over {days} working day(s); "
            f"the busiest station is {bottleneck} at {required_days:.2f} day(s) of work, so every station fits",
        )


@rule("CAP-004", "every workstation on the route declares a usable daily capacity", "capacity")
def cap_bottleneck(ctx: Context, findings: Findings) -> None:
    """Station capacity, judged per station.

    The old version compared each station's whole-route load to a single day of
    capacity, so a plan spanning several days was reported as impossible to
    finish "in a single day" it was never asked to finish in. Feasibility against
    the window now lives in CAP-003; this rule reports the bottleneck and checks
    that the capacities it is judged against are real numbers.
    """
    capacity = ctx.capacity
    if capacity is not None and capacity.bottleneck:
        daily, declared = station_capacity(ctx, capacity.bottleneck)
        source = "" if declared else " (calendar default; this station declares none)"
        findings.info(
            "CAP-004",
            capacity.bottleneck,
            f"tightest station: {_fmt(capacity.bottleneck_minutes)} min of the {_fmt(capacity.route_minutes)} min "
            f"route is {capacity.required_days:.2f} of the {capacity.working_days} day(s) available at "
            f"{_fmt(daily)} min/day{source}",
        )

    if not ctx.seed.workstations:
        # REF-003 already reports that the seed carries no workstation master at all
        return

    declared_stations = {station.name.strip().upper(): station for station in ctx.seed.workstations}
    for workstation in sorted({operation.workstation for operation in ctx.seed.routing.operations}):
        station = declared_stations.get(workstation.strip().upper())
        if station is None:
            continue  # REF-003 reports the missing master record
        if station.minutes_per_day is None:
            findings.warn(
                "CAP-004",
                workstation,
                f"{workstation} is on the route but declares no minutes_per_day, so its capacity falls back to "
                f"{_fmt(ctx.config.calendar.minutes_per_day)} min/day from {ctx.config.calendar.name}",
            )
        elif station.minutes_per_day <= 0:
            findings.error(
                "CAP-004",
                workstation,
                f"{workstation} declares {_fmt(station.minutes_per_day)} productive minutes per day; "
                "a station with no capacity cannot carry any of the route",
            )


# ==========================================================================
# quality gate
# ==========================================================================

PLACEHOLDER_MARKERS = (
    "illustrative",
    "example",
    "sample",
    "placeholder",
    "tbd",
    "tbc",
    "assumed",
    "dummy",
    "mock",
    "n/a",
    "pending",
)

QC_OPERATION_MARKERS = ("qc", "quality", "inspection", "inspect", "test")

INSPECTION_ROLE_MARKERS = ("qc", "quality", "inspect", "check")


@dataclass(frozen=True)
class QCEvidence:
    valid: bool
    outcome: Optional[str]
    problems: Tuple[str, ...]

    @property
    def summary(self) -> str:
        if not self.problems:
            return f"outcome {self.outcome} with recorded evidence"
        return "; ".join(self.problems)

    @property
    def brief(self) -> str:
        if not self.problems:
            return f"outcome {self.outcome} with recorded evidence"
        shown = list(self.problems[:3])
        if len(self.problems) > len(shown):
            shown.append(f"and {len(self.problems) - len(shown)} more")
        return "; ".join(shown)


#: an acceptance limit as the seed writes it: an operator and a number
_LIMIT = re.compile(r"^(>=|<=|==|=|>|<)\s*(-?\d+(?:\.\d+)?)$")

_OPERATORS = {
    ">=": lambda value, limit: value >= limit,
    "<=": lambda value, limit: value <= limit,
    ">": lambda value, limit: value > limit,
    "<": lambda value, limit: value < limit,
    "=": lambda value, limit: value == limit,
    "==": lambda value, limit: value == limit,
}


def parse_limit(text: str) -> Optional[Tuple[str, float]]:
    """(operator, threshold) from an acceptance limit, or None if unreadable."""
    match = _LIMIT.match(text.strip())
    if not match:
        return None
    return match.group(1), float(match.group(2))


def limit_violation(measurement) -> Optional[str]:
    """Why a reading is not evidence against its own limit, or None when it is."""
    limit = (measurement.limit or "").strip()
    if not limit:
        return (
            f"measurement for {measurement.criterion!r} states no acceptance limit, "
            "so the reading cannot be passed or failed"
        )
    parsed = parse_limit(limit)
    if parsed is None:
        return f"acceptance limit {limit!r} for {measurement.criterion!r} is not a comparison this engine can read"
    operator, threshold = parsed
    if not _OPERATORS[operator](measurement.value, threshold):
        return (
            f"reading {_fmt(measurement.value)} {measurement.unit} for {measurement.criterion!r} "
            f"violates its own limit {limit}"
        )
    return None


def qc_evidence(ctx: Context) -> QCEvidence:
    """Decide whether the checkpoint is recorded evidence or a claim."""
    checkpoint = ctx.quality
    problems: List[str] = []
    outcome = (checkpoint.outcome or "").strip().upper() or None

    if outcome is None:
        problems.append("no structured outcome field")
    elif outcome not in ("PASS", "FAIL"):
        problems.append(f"outcome {checkpoint.outcome!r} is neither PASS nor FAIL")

    result = checkpoint.result.strip()
    markers = [marker for marker in PLACEHOLDER_MARKERS if marker in result.lower()]
    if markers:
        problems.append(f"free-text result {result!r} is a placeholder (contains {', '.join(markers)})")
    if not result and outcome is None:
        problems.append("no result of any kind is recorded")

    if not checkpoint.measurements:
        problems.append("no measurement is recorded against any criterion")
    else:
        measured = {measurement.criterion.strip().lower() for measurement in checkpoint.measurements}
        missing = [criterion for criterion in checkpoint.criteria if criterion.strip().lower() not in measured]
        if missing:
            problems.append(f"no measurement recorded for: {', '.join(missing)}")
        for measurement in checkpoint.measurements:
            if not measurement.unit.strip():
                problems.append(f"measurement for {measurement.criterion!r} carries no unit")
            if measurement.value < 0:
                # readings here are magnitudes, counts and strengths; a
                # negative one is not evidence, and against an upper-bound
                # limit (print registration -1 mm vs <= 0.5) it would
                # otherwise pass by being further below the limit
                problems.append(
                    f"measurement for {measurement.criterion!r} is negative "
                    f"({_fmt(measurement.value)} {measurement.unit}); a magnitude "
                    "reading cannot be below zero, so it cannot pass or fail a limit"
                )
            violation = limit_violation(measurement)
            if violation:
                problems.append(violation)

    roles = [role.strip() for role in ctx.seed.controls.roles]
    inspection_roles = [role for role in roles if any(marker in role.lower() for marker in INSPECTION_ROLE_MARKERS)]
    if not inspection_roles:
        problems.append(f"no inspection role is declared in controls.roles ({', '.join(roles)})")
    if not checkpoint.inspector:
        problems.append("no inspector is named")
    else:
        inspector = checkpoint.inspector.strip().lower()
        matched = [role for role in roles if inspector in role.lower() or role.lower() in inspector]
        if not matched:
            problems.append(f"inspector {checkpoint.inspector!r} does not match a declared role ({', '.join(roles)})")
        elif not any(role in inspection_roles for role in matched):
            problems.append(
                f"inspector {checkpoint.inspector!r} holds {matched[0]!r}, which is not an inspection role "
                f"(declared: {', '.join(inspection_roles)})"
            )

    if checkpoint.checked_at is None:
        problems.append("no inspection timestamp is recorded")

    if outcome == "FAIL" and not checkpoint.rejected_quantity:
        problems.append("outcome is FAIL but no rejected quantity is recorded")

    return QCEvidence(valid=not problems, outcome=outcome, problems=tuple(problems))


@rule("QC-001", "the checkpoint covers the route's inspection step", "quality")
def qc_coverage(ctx: Context, findings: Findings) -> None:
    checkpoint = ctx.quality
    if not checkpoint.criteria:
        findings.error("QC-001", checkpoint.reference, "the checkpoint lists no inspection criteria")
    if len({criterion.strip().lower() for criterion in checkpoint.criteria}) != len(checkpoint.criteria):
        findings.error("QC-001", checkpoint.reference, "the same inspection criterion is listed twice")

    inspection_ops = [
        operation
        for operation in ctx.seed.routing.operations
        if any(marker in operation.operation.lower() for marker in QC_OPERATION_MARKERS)
        or any(marker in operation.workstation.lower() for marker in QC_OPERATION_MARKERS)
    ]
    if not inspection_ops:
        findings.error(
            "QC-001",
            ctx.seed.routing.name,
            f"routing {ctx.seed.routing.name} has no inspection operation, so the checkpoint "
            f"{checkpoint.reference} has no point in the route where it could be taken",
        )
    else:
        stations = ", ".join(f"{op.operation} @ {op.workstation}" for op in inspection_ops)
        findings.info("QC-001", checkpoint.reference, f"inspection step in the route: {stations}")


@rule("QC-002", "the checkpoint records evidence, not a claim", "quality")
def qc_evidence_rule(ctx: Context, findings: Findings) -> None:
    evidence = qc_evidence(ctx)
    if evidence.valid:
        findings.info("QC-002", ctx.quality.reference, f"checkpoint evidence complete: {evidence.summary}")
        return
    findings.error(
        "QC-002",
        ctx.quality.reference,
        "the checkpoint is not valid inspection data: "
        + evidence.summary
        + ". A pass that is typed in rather than measured cannot release goods",
        problems=list(evidence.problems),
    )


@rule("QC-003", "nothing is dispatched before a valid QC pass", "quality")
def qc_dispatch_gate(ctx: Context, findings: Findings) -> None:
    evidence = qc_evidence(ctx)
    note = ctx.delivery_note
    if not evidence.valid:
        findings.error(
            "QC-003",
            note.reference,
            f"delivery note {note.reference} ships {_fmt(note.quantity)} units while checkpoint "
            f"{ctx.quality.reference} is not a valid pass ({evidence.brief}). Dispatch is blocked",
        )
        return
    if evidence.outcome == "FAIL":
        findings.error(
            "QC-003",
            note.reference,
            f"delivery note {note.reference} ships goods after a failed inspection at {ctx.quality.reference}",
        )
        return
    if note.posting_date is None:
        findings.warn(
            "QC-003",
            note.reference,
            "the delivery note carries no posting date, so the engine cannot prove it was raised after the inspection",
        )
        return
    checked = ctx.quality.checked_at
    if checked is not None and note.posting_date < checked.date():
        findings.error(
            "QC-003",
            note.reference,
            f"delivery note is dated {note.posting_date} but the inspection passed on {checked.date()}; "
            "dispatch precedes the quality gate",
        )
        return
    findings.info("QC-003", note.reference, "dispatch follows a valid inspection")


# ==========================================================================
# dates and commercial sanity
# ==========================================================================


@rule("DATE-001", "the documents fall in a plausible order", "dates")
def date_ordering(ctx: Context, findings: Findings) -> None:
    quotation = ctx.quotation
    order = ctx.sales_order
    work = ctx.work_order
    note = ctx.delivery_note

    if order.order_date is None:
        findings.warn(
            "DATE-001",
            order.reference,
            f"the sales order records no order date, so the engine cannot check that it was raised after "
            f"quotation {quotation.reference} ({quotation.date})",
        )
    elif order.order_date < quotation.date:
        findings.error(
            "DATE-001",
            order.reference,
            f"sales order is dated {order.order_date}, before the quotation it comes from ({quotation.date})",
        )

    if work.planned_start < quotation.date:
        findings.error(
            "DATE-001",
            work.reference,
            f"work order starts {work.planned_start}, before the quotation it ultimately serves ({quotation.date})",
        )
    if work.planned_end < work.planned_start:
        findings.error("DATE-001", work.reference, "work order ends before it starts")
    if order.delivery_date < work.planned_end:
        findings.error(
            "DATE-001",
            order.reference,
            f"promised delivery {order.delivery_date} precedes the end of production ({work.planned_end}); "
            "the promise cannot be kept",
        )
    if note.posting_date is not None and note.posting_date > order.delivery_date:
        findings.warn(
            "DATE-001",
            note.reference,
            f"delivery note is dated {note.posting_date}, after the promised delivery date {order.delivery_date}",
        )


@rule("DATE-002", "every document date falls inside the declared fiscal year", "dates")
def date_fiscal_year(ctx: Context, findings: Findings) -> None:
    year = ctx.seed.company.fiscal_year
    dated = (
        ("quotation", ctx.quotation.reference, ctx.quotation.date),
        ("sales order", ctx.sales_order.reference, ctx.sales_order.delivery_date),
        ("work order", ctx.work_order.reference, ctx.work_order.planned_start),
        ("work order", ctx.work_order.reference, ctx.work_order.planned_end),
    )
    for label, reference, day in dated:
        if day.year != year:
            findings.error(
                "DATE-002",
                reference,
                f"{label} date {day} falls outside fiscal year {year}",
            )


@rule("DATE-003", "production is planned on working days", "dates")
def date_working_days(ctx: Context, findings: Findings) -> None:
    calendar = ctx.config.calendar
    work = ctx.work_order
    for label, day in (("planned start", work.planned_start), ("planned end", work.planned_end)):
        if not calendar.is_working_day(day):
            findings.warn(
                "DATE-003",
                work.reference,
                f"{label} {day} is not a working day under {calendar.describe()}",
            )


@rule("COST-001", "the quoted rate is not below the standard rate", "commercial")
def cost_margin(ctx: Context, findings: Findings) -> None:
    if ctx.quotation.rate <= 0:
        findings.error(
            "COST-001",
            ctx.quotation.reference,
            f"quoted rate is {ctx.quotation.rate:g} {ctx.seed.company.currency}; "
            "a quotation cannot be priced at zero or below",
        )
    finished = ctx.finished_item
    if finished is not None and finished.standard_rate is not None and finished.standard_rate <= 0:
        findings.error(
            "COST-001",
            finished.code,
            f"standard rate is {finished.standard_rate:g} {ctx.seed.company.currency}; "
            "a standard rate cannot be zero or negative, so no margin can be judged against it",
        )
        return
    if finished is None or finished.standard_rate is None:
        findings.warn(
            "COST-001",
            ctx.bom.finished_item,
            "the finished good has no standard rate, so the quoted rate cannot be compared with anything",
        )
        return
    rate = ctx.quotation.rate
    if rate < finished.standard_rate:
        findings.warn(
            "COST-001",
            ctx.quotation.reference,
            f"quoted at {rate:g} {ctx.seed.company.currency} against a standard rate of "
            f"{finished.standard_rate:g}; the order is priced below standard",
        )
    else:
        margin = (rate - finished.standard_rate) / finished.standard_rate * 100.0
        findings.info(
            "COST-001",
            ctx.quotation.reference,
            f"quoted at {rate:g} {ctx.seed.company.currency} against a standard rate of "
            f"{finished.standard_rate:g} ({margin:.1f}% above standard); extended value "
            f"{rate * ctx.quotation.quantity:,.2f} {ctx.seed.company.currency}",
        )


SECTIONS: Tuple[str, ...] = ("seed", "referential", "quantity", "uom", "capacity", "quality", "dates", "commercial")


def rules_for(section: Optional[str] = None) -> List[Rule]:
    if section is None:
        return list(RULES)
    return [entry for entry in RULES if entry.section == section]
