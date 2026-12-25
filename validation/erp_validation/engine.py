"""Load a seed, run every rule, and build the report and the import plan."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .context import Config, Context
from .explain import enrich
from .findings import ERROR, WARN, Findings
from .models import Seed, SeedError
from .numbers import round_numbers
from .rules import RULES, Rule


class LoadError(RuntimeError):
    """The seed file could not be read or parsed at all."""

    def __init__(self, message: str, *, path: Optional[str] = None) -> None:
        super().__init__(message)
        self.path = path


def load_seed(path: Path) -> Seed:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LoadError(f"cannot read seed file {path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LoadError(f"{path} is not valid JSON: {exc}") from exc
    try:
        seed = Seed.parse(data)
    except SeedError as exc:
        raise LoadError(f"{path} does not match the seed schema: {exc}", path=exc.path) from exc
    return Seed(**{**seed.__dict__, "source_path": str(path)})


@dataclass
class Step:
    key: str
    sequence: int
    doctype: str
    reference: str
    payload: Dict[str, Any]
    depends_on: Tuple[str, ...] = ()
    status: str = "ready"
    blocked_by: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "sequence": self.sequence,
            "doctype": self.doctype,
            "reference": self.reference,
            "status": self.status,
            "depends_on": list(self.depends_on),
            "blocked_by": list(self.blocked_by),
            "payload": self.payload,
        }


@dataclass
class ValidationResult:
    seed: Seed
    context: Context
    findings: Findings
    config: Config
    rules_run: Tuple[str, ...] = ()
    plan: List[Step] = field(default_factory=list)
    load_error: Optional[str] = None

    # -- verdict ------------------------------------------------------------

    @property
    def ok(self) -> bool:
        if self.load_error:
            return False
        if self.findings.has_errors():
            return False
        if self.config.strict and self.findings.warnings:
            return False
        return True

    def exit_code(self) -> int:
        if self.load_error:
            return 2
        return 0 if self.ok else 1

    def rule_status(self) -> List[Dict[str, Any]]:
        failed = {finding.rule for finding in self.findings if finding.severity in (ERROR, WARN)}
        errored = {finding.rule for finding in self.findings if finding.severity == ERROR}
        statuses = []
        for rule in RULES:
            if rule.id not in self.rules_run:
                status = "SKIPPED"
            elif rule.id in errored:
                status = "FAIL"
            elif rule.id in failed:
                status = "WARN"
            else:
                status = "PASS"
            statuses.append({"rule": rule.id, "title": rule.title, "section": rule.section, "status": status})
        return statuses

    def plan_status(self) -> Dict[str, int]:
        counts = {"ready": 0, "blocked": 0, "warning": 0}
        for step in self.plan:
            counts[step.status] = counts.get(step.status, 0) + 1
        return counts

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "dataset": self.seed.dataset if not self.load_error else None,
            "source": self.seed.source_path if not self.load_error else None,
            "ok": self.ok,
            "exit_code": self.exit_code(),
            "strict": self.config.strict,
            "counts": self.findings.counts(),
            "rules": self.rule_status(),
            "findings": self.findings.as_list(),
            "calendar": self.config.calendar.describe(),
            "assumptions": list(self.context.notes),
        }
        if not self.load_error:
            payload["requirement"] = [row.as_dict() for row in self.context.requirements]
            payload["shortage"] = [row.as_dict() for row in self.context.shortages]
            payload["capacity"] = self.context.capacity.as_dict() if self.context.capacity else None
            payload["plan"] = [step.as_dict() for step in self.plan]
        if self.load_error:
            payload["load_error"] = self.load_error
        return round_numbers(payload)


# --------------------------------------------------------------------------
# running rules
# --------------------------------------------------------------------------


def run_rules(seed: Seed, config: Optional[Config] = None, rules: Optional[Sequence[Rule]] = None) -> ValidationResult:
    config = config or Config()
    context = Context.build(seed, config)
    findings = Findings()
    ran: List[str] = []

    for rule in rules if rules is not None else RULES:
        ran.append(rule.id)
        try:
            rule.check(context, findings)
        except Exception as exc:  # a broken rule must not hide the rest of the report
            findings.error(
                rule.id,
                rule.id,
                f"the rule itself failed while checking this seed: {type(exc).__name__}: {exc}",
            )
    try:
        enrich(context, findings)
    except Exception as exc:  # explanations are commentary; never lose the report for them
        findings.warn(
            "ENGINE-001",
            "explanations",
            f"explanations could not be generated for this seed: {type(exc).__name__}: {exc}",
        )
    context.notes.extend(_assumption_notes(config, seed))
    result = ValidationResult(
        seed=seed,
        context=context,
        findings=findings,
        config=config,
        rules_run=tuple(ran),
    )
    result.plan = build_plan(result)
    return result


def _assumption_notes(config: Config, seed: Seed) -> List[str]:
    notes = [
        f"Capacity is judged against {config.calendar.describe()}; the seed declares no calendar of its own.",
        "Material requirement is gross of any scrap the seed does not declare.",
    ]
    if config.assume_zero_stock:
        notes.append("Missing on-hand stock is treated as zero (--assume-zero-stock), so every requirement is a shortage.")
    else:
        notes.append("Missing on-hand stock is treated as unknown, not zero; no shortage is invented from absent data.")
    if config.allow_positional_links:
        notes.append(
            "Where the seed omits a document reference, the chain is inferred from the section each document sits in; "
            "each inference is listed as a warning."
        )
    notes.append("Where the seed omits a unit of measure, the item master's unit is assumed.")
    return notes


# --------------------------------------------------------------------------
# import plan
# --------------------------------------------------------------------------


def _step_payloads(seed: Seed, context: Context) -> List[Step]:
    company = seed.company
    steps: List[Step] = [
        Step(
            key="company",
            sequence=10,
            doctype="Company",
            reference=company.name,
            payload={
                "doctype": "Company",
                "company_name": company.name,
                "default_currency": company.currency,
                "fiscal_year": company.fiscal_year,
                "country": "Egypt",
            },
        )
    ]
    for offset, warehouse in enumerate(seed.warehouses, start=1):
        steps.append(
            Step(
                key=f"warehouse:{warehouse.name}",
                sequence=20 + offset,
                doctype="Warehouse",
                reference=warehouse.name,
                payload={
                    "doctype": "Warehouse",
                    "warehouse_name": warehouse.name,
                    "warehouse_type": warehouse.type,
                    "company": company.name,
                },
                depends_on=("company",),
            )
        )
    for offset, station in enumerate(seed.workstations, start=1):
        steps.append(
            Step(
                key=f"workstation:{station.name}",
                sequence=30 + offset,
                doctype="Workstation",
                reference=station.name,
                payload={
                    "doctype": "Workstation",
                    "workstation_name": station.name,
                    "description": station.description,
                    "minutes_per_day": station.minutes_per_day,
                },
                depends_on=("company",),
            )
        )
    for offset, item in enumerate(seed.items, start=1):
        steps.append(
            Step(
                key=f"item:{item.code}",
                sequence=40 + offset,
                doctype="Item",
                reference=item.code,
                payload={
                    "doctype": "Item",
                    "item_code": item.code,
                    "item_name": item.name,
                    "item_group": item.group,
                    "stock_uom": item.uom,
                    "reorder_level": item.reorder_level,
                    "standard_rate": item.standard_rate,
                    "opening_stock": item.on_hand,
                },
                depends_on=("company",),
            )
        )
    steps.append(
        Step(
            key="routing",
            sequence=60,
            doctype="Routing",
            reference=seed.routing.name,
            payload={
                "doctype": "Routing",
                "routing_name": seed.routing.name,
                "operations": [
                    {
                        "sequence": operation.sequence,
                        "operation": operation.operation,
                        "workstation": operation.workstation,
                        "time_in_mins_per_1000": operation.minutes_per_1000,
                    }
                    for operation in seed.routing.operations
                ],
            },
            depends_on=tuple(f"workstation:{operation.workstation}" for operation in seed.routing.operations),
        )
    )
    steps.append(
        Step(
            key="bom",
            sequence=61,
            doctype="BOM",
            reference=seed.bom.name,
            payload={
                "doctype": "BOM",
                "name": seed.bom.name,
                "item": seed.bom.finished_item,
                "quantity": seed.bom.quantity,
                "uom": seed.bom.uom or (context.finished_item.uom if context.finished_item else None),
                "scrap_percent": seed.bom.scrap_percent,
                "items": [
                    {"item_code": line.item, "qty": line.quantity} for line in seed.bom.materials
                ],
            },
            depends_on=(f"item:{seed.bom.finished_item}",)
            + tuple(f"item:{line.item}" for line in seed.bom.materials),
        )
    )
    customer = seed.commercial_flow.customer
    steps.append(
        Step(
            key="customer",
            sequence=70,
            doctype="Customer",
            reference=customer.code,
            payload={
                "doctype": "Customer",
                "customer_code": customer.code,
                "customer_name": customer.name,
                "territory": customer.territory,
            },
            depends_on=("company",),
        )
    )
    quotation = seed.commercial_flow.quotation
    steps.append(
        Step(
            key="quotation",
            sequence=80,
            doctype="Quotation",
            reference=quotation.reference,
            payload={
                "doctype": "Quotation",
                "name": quotation.reference,
                "transaction_date": quotation.date.isoformat(),
                "party": quotation.customer or customer.code,
                "items": [
                    {
                        "item_code": quotation.item,
                        "qty": quotation.quantity,
                        "uom": quotation.uom or (context.finished_item.uom if context.finished_item else None),
                        "rate": quotation.rate,
                    }
                ],
            },
            depends_on=("customer", f"item:{quotation.item}"),
        )
    )
    order = seed.commercial_flow.sales_order
    steps.append(
        Step(
            key="sales_order",
            sequence=90,
            doctype="Sales Order",
            reference=order.reference,
            payload={
                "doctype": "Sales Order",
                "name": order.reference,
                "customer": order.customer or customer.code,
                "delivery_date": order.delivery_date.isoformat(),
                "quotation": order.quotation or quotation.reference,
                "items": [
                    {
                        "item_code": order.item or quotation.item,
                        "qty": order.quantity,
                        "uom": order.uom or (context.finished_item.uom if context.finished_item else None),
                        "rate": quotation.rate,
                    }
                ],
            },
            depends_on=("customer", "quotation", f"item:{order.item or quotation.item}"),
        )
    )
    request = seed.production_flow.material_request
    steps.append(
        Step(
            key="material_request",
            sequence=100,
            doctype="Material Request",
            reference=request.reference,
            payload={
                "doctype": "Material Request",
                "name": request.reference,
                "purpose": request.purpose,
                "sales_order": request.sales_order or order.reference,
                "items": [
                    {
                        "item_code": request.item or order.item or quotation.item,
                        "qty": request.quantity,
                        "uom": request.uom or (context.finished_item.uom if context.finished_item else None),
                    }
                ],
            },
            depends_on=("sales_order", "bom"),
        )
    )
    work = seed.production_flow.work_order
    steps.append(
        Step(
            key="work_order",
            sequence=110,
            doctype="Work Order",
            reference=work.reference,
            payload={
                "doctype": "Work Order",
                "name": work.reference,
                "production_item": work.item or order.item or quotation.item,
                "bom_no": work.bom or seed.bom.name,
                "qty": work.quantity,
                "planned_start_date": work.planned_start.isoformat(),
                "planned_end_date": work.planned_end.isoformat(),
                "routing": work.routing or seed.routing.name,
                "material_request": work.material_request or request.reference,
            },
            depends_on=("material_request", "bom", "routing"),
        )
    )
    checkpoint = seed.production_flow.quality_checkpoint
    steps.append(
        Step(
            key="quality_checkpoint",
            sequence=120,
            doctype="Quality Inspection",
            reference=checkpoint.reference,
            payload={
                "doctype": "Quality Inspection",
                "name": checkpoint.reference,
                "reference_type": "Work Order",
                "reference_name": checkpoint.work_order or work.reference,
                "report_date": checkpoint.checked_at.date().isoformat() if checkpoint.checked_at else None,
                "inspected_by": checkpoint.inspector,
                "status": checkpoint.outcome,
                "readings": [
                    {
                        "specification": measurement.criterion,
                        "reading_value": measurement.value,
                        "reading_unit": measurement.unit,
                        "acceptance": measurement.limit,
                    }
                    for measurement in checkpoint.measurements
                ],
            },
            depends_on=("work_order",),
        )
    )
    note = seed.production_flow.delivery_note
    steps.append(
        Step(
            key="delivery_note",
            sequence=130,
            doctype="Delivery Note",
            reference=note.reference,
            payload={
                "doctype": "Delivery Note",
                "name": note.reference,
                "customer": order.customer or customer.code,
                "posting_date": note.posting_date.isoformat() if note.posting_date else None,
                "warehouse": note.warehouse,
                "against_sales_order": note.sales_order or order.reference,
                "work_order": note.work_order or work.reference,
                "quality_inspection": checkpoint.reference,
                "items": [
                    {
                        "item_code": order.item or quotation.item,
                        "qty": note.quantity,
                        "uom": note.uom or (context.finished_item.uom if context.finished_item else None),
                    }
                ],
            },
            depends_on=("sales_order", "work_order", "quality_checkpoint", f"warehouse:{note.warehouse}"),
        )
    )
    return steps


def build_plan(result: ValidationResult) -> List[Step]:
    """Turn the seed into an ordered import plan, marking what the errors block."""
    steps = _step_payloads(result.seed, result.context)
    by_key = {step.key: step for step in steps}

    def step_keys(step: Step) -> set:
        keys = {step.reference, step.key, step.key.split(":", 1)[-1]}
        keys.update(part.split(":", 1)[-1] for part in step.depends_on)
        return {key for key in keys if key}

    def matched(subjects: Sequence[tuple], step: Step) -> List[str]:
        """Rule ids whose finding subject names this step or something it needs."""
        keys = step_keys(step)
        hits: List[str] = []
        for rule_id, subject in subjects:
            pieces = {piece.strip() for piece in subject.replace("->", ",").split(",")}
            for piece in pieces:
                if not piece:
                    continue
                if any(piece == key or piece in key or key in piece for key in keys):
                    hits.append(rule_id)
                    break
        return sorted(set(hits))

    error_subjects = [(finding.rule, finding.subject) for finding in result.findings.errors]
    warning_subjects = [(finding.rule, finding.subject) for finding in result.findings.warnings]

    for step in steps:
        blocked_by = matched(error_subjects, step)
        if blocked_by:
            step.status = "blocked"
            step.blocked_by = blocked_by
        elif matched(warning_subjects, step):
            step.status = "warning"

    # a blocked dependency blocks everything downstream of it
    changed = True
    while changed:
        changed = False
        for step in steps:
            for dependency in step.depends_on:
                parent = by_key.get(dependency)
                if parent is None or parent.status != "blocked":
                    continue
                merged = sorted(set(step.blocked_by) | set(parent.blocked_by))
                if step.status != "blocked" or merged != step.blocked_by:
                    step.status = "blocked"
                    step.blocked_by = merged
                    changed = True
    return steps
