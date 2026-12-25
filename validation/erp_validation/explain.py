"""Explainable findings: why a rule failed, and the smallest fix that passes.

The rules in ``rules.py`` decide *whether* the seed holds up and record a
message naming the record involved. This module runs after them and adds two
things to every finding, without changing any verdict:

- ``explanation`` - why the rule failed, with the actual numbers and
  documents involved, so a reviewer can check the arithmetic by hand;
- ``suggested_fix`` - the smallest concrete change to the seed that would
  make the rule pass, stated as a value to set rather than advice to
  "review the data".

The inventory, capacity, quality and referential families get fixes computed
from the context (shortage rows, capacity result, QC problems, the document
chain). Every other rule gets a sensible generic explanation built from its
title and message. ``INFO`` findings are arithmetic the engine did, so their
fix is that no action is needed.
"""
from __future__ import annotations

import math
from dataclasses import replace
from datetime import timedelta
from typing import Dict, List, Optional, Tuple

from .context import Context
from .findings import INFO, Finding, Findings
from .rules import RULES, qc_evidence, station_capacity

_TITLES: Dict[str, str] = {rule.id: rule.title for rule in RULES}


def _fmt(value: float) -> str:
    if value != value or value in (float("inf"), float("-inf")) or abs(value) > 1e15:
        return f"{value:g}"
    if value == int(value):
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def enrich(context: Context, findings: Findings) -> None:
    """Attach an explanation and a suggested fix to every finding, in place."""
    enriched: List[Finding] = []
    for finding in findings:
        if finding.explanation and finding.suggested_fix:
            enriched.append(finding)
            continue
        explanation, fix = explain(context, finding)
        enriched.append(
            replace(
                finding,
                explanation=finding.explanation or explanation,
                suggested_fix=finding.suggested_fix or fix,
            )
        )
    findings.replace_all(enriched)


def explain(context: Context, finding: Finding) -> Tuple[str, str]:
    """(explanation, suggested_fix) for one finding."""
    if finding.severity == INFO:
        return (
            f"This is not a failure: it records the arithmetic behind the check that "
            f"{_TITLES.get(finding.rule, finding.rule)}, so the numbers can be verified by hand.",
            "No action needed.",
        )
    handler = _HANDLERS.get(finding.rule)
    if handler is not None:
        specific = handler(context, finding)
        if specific is not None:
            return specific
    title = _TITLES.get(finding.rule, "the seed is internally consistent")
    return (
        f"The rule checks that {title}. It failed on {finding.subject}: {finding.message}",
        f"Correct {finding.subject} so that {title}, then re-run the validation.",
    )


# --------------------------------------------------------------------------
# inventory / stock / reorder (QTY-005, QTY-006)
# --------------------------------------------------------------------------


def _explain_shortage(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    row = next((entry for entry in context.shortages if entry.item == finding.subject), None)
    order = context.sales_order.reference
    if row is None:
        # the unknown-stock warning names every unknown item at once
        return (
            "Without an opening balance the engine cannot net the gross requirement against stock, "
            "so it cannot prove the order is covered and refuses to assume zero. "
            f"The requirement for {order} is known; the stock it would draw on is not recorded.",
            "Record on_hand for each named item in the item master (the opening balance before this "
            "order), then re-run: the shortage report will net requirement against stock and the "
            "reorder level.",
        )
    if "exceeds the declared reorder level" in finding.message:
        level = row.reorder_level or 0.0
        return (
            f"One order ({order}) draws {_fmt(row.required)} {row.uom} of {row.item}, but the reorder "
            f"level is only {_fmt(level)} {row.uom}. The replenishment trigger sits below a single "
            "order's draw, so it fires only after stock is already short for the next order.",
            f"Raise the reorder level of {row.item} to at least {_fmt(row.required)} {row.uom} "
            f"(one order's draw); {_fmt(row.required * 1.3)} {row.uom} adds roughly 30 per cent safety.",
        )
    if row.status == "SHORT" and row.on_hand is not None and row.projected_balance is not None:
        short = abs(row.projected_balance)
        return (
            f"{order} needs {_fmt(row.required)} {row.uom} of {row.item} but only "
            f"{_fmt(row.on_hand)} {row.uom} is on hand, so issuing the material would take the "
            f"balance to {_fmt(row.projected_balance)} {row.uom}: short by {_fmt(short)} {row.uom}.",
            f"Add at least {_fmt(short)} {row.uom} of opening stock for {row.item} "
            f"(on_hand {_fmt(row.on_hand)} -> {_fmt(row.required)} {row.uom}), or buy that quantity "
            "before the work order starts.",
        )
    if row.status == "BELOW_REORDER" and row.projected_balance is not None and row.reorder_level is not None:
        gap = row.reorder_level - row.projected_balance
        return (
            f"The order is covered, but issuing {_fmt(row.required)} {row.uom} of {row.item} leaves "
            f"{_fmt(row.projected_balance)} {row.uom}, which is {_fmt(gap)} {row.uom} below the "
            f"reorder level of {_fmt(row.reorder_level)} {row.uom}. The next order would start "
            "already past its replenishment trigger.",
            f"Add at least {_fmt(gap)} {row.uom} of opening stock for {row.item} so the balance "
            f"after issue reaches the reorder level ({_fmt(row.reorder_level)} {row.uom}), or place "
            "the replenishment order before this work order is issued.",
        )
    return None


def _explain_delivery(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    note = context.delivery_note
    produced = context.work_order.quantity
    rejected = context.quality.rejected_quantity or 0.0
    available = produced - rejected
    excess = note.quantity - available
    if excess <= 0:
        return None
    return (
        f"Delivery note {note.reference} ships {_fmt(note.quantity)} units, but work order "
        f"{context.work_order.reference} produced {_fmt(produced)}"
        + (f" and {_fmt(rejected)} were rejected at inspection" if rejected else "")
        + f", so only {_fmt(available)} units exist to ship: {_fmt(excess)} too many.",
        f"Reduce {note.reference} to at most {_fmt(available)} units, or raise the work order "
        f"quantity by {_fmt(excess)} units and re-check capacity and material requirement.",
    )


# --------------------------------------------------------------------------
# capacity / schedule (CAP-001..004)
# --------------------------------------------------------------------------


def _end_date_for_working_days(context: Context, needed_days: int):
    """Earliest planned end that gives the window ``needed_days`` working days."""
    calendar = context.config.calendar
    day = context.work_order.planned_start
    counted = 0
    while counted < needed_days:
        if calendar.is_working_day(day):
            counted += 1
            if counted == needed_days:
                return day
        day += timedelta(days=1)
    return day  # pragma: no cover - the loop always returns


def _explain_capacity(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    capacity = context.capacity
    work = context.work_order
    if capacity is None or capacity.feasible:
        return (
            "Capacity could not be judged because the route or the order quantity is missing, "
            "so there is no load to compare against the work-order window.",
            "Give the routing at least one operation and the sales order a positive quantity, "
            "then re-run.",
        )
    bottleneck = capacity.bottleneck or "the busiest station"
    daily, _declared = station_capacity(context, bottleneck)
    if not math.isfinite(capacity.required_days) or capacity.required_days > 3650:
        # an absurd load (tiny declared capacity, huge quantity) has no
        # meaningful calendar date; say so instead of walking millennia
        return (
            f"Building {_fmt(capacity.production_quantity)} units loads {bottleneck} with "
            f"{_fmt(capacity.bottleneck_minutes)} minutes, which at {_fmt(daily)} productive "
            f"minutes per day is not a schedulable amount of work in any window like "
            f"{work.planned_start} to {work.planned_end}.",
            "Check the order quantity, the routing run times and the declared station "
            "capacity for a keying error before extending the window.",
        )
    needed_days = math.ceil(capacity.required_days - 1e-9)
    extra = needed_days - capacity.working_days
    new_end = _end_date_for_working_days(context, needed_days)
    return (
        f"Building {_fmt(capacity.production_quantity)} units loads {bottleneck} with "
        f"{_fmt(capacity.bottleneck_minutes)} minutes. At {_fmt(daily)} productive minutes per day "
        f"that station alone needs {capacity.required_days:.2f} day(s), but the window "
        f"{work.planned_start} to {work.planned_end} offers {capacity.working_days} working day(s) "
        f"under {context.config.calendar.name}. The route cannot finish inside the window.",
        f"Extend the work order by {extra} working day(s): set planned_end to {new_end} "
        f"({needed_days} working days), or add a shift / raise {bottleneck} above "
        f"{_fmt(daily)} minutes per day so its load fits {capacity.working_days} day(s).",
    )


def _explain_window(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    work = context.work_order
    if work.planned_end < work.planned_start:
        return (
            f"The work order ends ({work.planned_end}) before it starts ({work.planned_start}), "
            "so the window contains no time at all and no capacity check can pass.",
            f"Set planned_end to {work.planned_start} or later; the route load decides how many "
            "working days it actually needs (see CAP-003).",
        )
    return (
        f"Every day from {work.planned_start} to {work.planned_end} is a non-working day under "
        f"{context.config.calendar.name}, so the window offers zero productive minutes.",
        "Move the window so it contains at least one working day, or choose a calendar that "
        "works those days (--calendar continuous).",
    )


def _explain_station_capacity(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    station = next(
        (entry for entry in context.seed.workstations if entry.name == finding.subject), None
    )
    calendar_minutes = context.config.calendar.minutes_per_day
    if station is not None and station.minutes_per_day is None:
        return (
            f"{finding.subject} is on the route but declares no minutes_per_day, so its load is "
            f"judged against the calendar default of {_fmt(calendar_minutes)} min/day instead of "
            "the station's real crewed day.",
            f"Set minutes_per_day on workstation {finding.subject} to its productive minutes per "
            f"day (for example {_fmt(calendar_minutes)} for one eight-hour shift).",
        )
    if station is not None and station.minutes_per_day is not None and station.minutes_per_day <= 0:
        return (
            f"{finding.subject} declares {_fmt(station.minutes_per_day)} productive minutes per "
            "day. A station with no capacity cannot carry any of the route, however long the "
            "window is.",
            f"Set minutes_per_day on workstation {finding.subject} to a positive value, for "
            f"example {_fmt(calendar_minutes)} for one eight-hour shift.",
        )
    return None


def _explain_route(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    routing = context.seed.routing
    if not routing.operations:
        return (
            f"Routing {routing.name} has no operations, so the work order has no route to run "
            "and no capacity can be computed.",
            f"Add at least one operation to {routing.name} with a workstation and a positive "
            "minutes_per_1000.",
        )
    return (
        f"The route {routing.name} is malformed: {finding.message} Capacity arithmetic on a "
        "malformed route would be meaningless.",
        "Give every operation a unique sequence in ascending order and a positive "
        "minutes_per_1000, then re-run.",
    )


# --------------------------------------------------------------------------
# quality evidence (QC-001..003)
# --------------------------------------------------------------------------


def _explain_qc_evidence(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    checkpoint = context.quality
    problems = finding.detail.get("problems") or []
    listed = "; ".join(str(problem) for problem in problems) or finding.message
    return (
        f"Checkpoint {checkpoint.reference} claims an outcome but does not record evidence for "
        f"it: {listed}. A pass that is typed in rather than measured cannot release goods, "
        "because nobody can check it afterwards.",
        "Record the evidence on the checkpoint: a structured outcome (PASS or FAIL), the "
        "inspector's name matching a declared inspection role, a checked_at timestamp, a "
        "rejected_quantity, and one measurement per criterion, each with a value, a unit and an "
        "acceptance limit the value satisfies. Remove placeholder wording such as "
        "'illustrative' from the result.",
    )


def _explain_qc_gate(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    note = context.delivery_note
    checkpoint = context.quality
    checked = checkpoint.checked_at
    evidence = qc_evidence(context)
    if not evidence.valid or evidence.outcome == "FAIL":
        return (
            f"Delivery note {note.reference} ships {_fmt(note.quantity)} units while checkpoint "
            f"{checkpoint.reference} is not a valid measured pass ({evidence.brief}), so dispatch "
            "is blocked until the quality gate is real.",
            "Fix the checkpoint evidence first (see QC-002), or hold the delivery note until a "
            "measured pass is recorded.",
        )
    if checked is not None and note.posting_date is not None and note.posting_date < checked.date():
        return (
            f"Delivery note {note.reference} is dated {note.posting_date}, but checkpoint "
            f"{checkpoint.reference} only passed on {checked.date()}. The goods left before the "
            "quality gate cleared them.",
            f"Move the delivery note posting_date to {checked.date()} or later, after the "
            "inspection timestamp.",
        )
    if note.posting_date is None:
        return (
            f"Delivery note {note.reference} carries no posting date, so the engine cannot prove "
            f"it was raised after checkpoint {checkpoint.reference} passed.",
            "Add a posting_date to the delivery note, on or after the inspection date.",
        )
    return (
        f"Delivery note {note.reference} ships {_fmt(note.quantity)} units while checkpoint "
        f"{checkpoint.reference} is not a valid measured pass, so dispatch is blocked until the "
        "quality gate is real.",
        "Fix the checkpoint evidence first (see QC-002), or hold the delivery note until a "
        "measured pass is recorded.",
    )


def _explain_qc_coverage(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    checkpoint = context.quality
    if not checkpoint.criteria:
        return (
            f"Checkpoint {checkpoint.reference} lists no inspection criteria, so there is nothing "
            "a measurement could be recorded against.",
            "List the criteria the checkpoint inspects (for example seal integrity, print "
            "registration, net count) and record one measurement per criterion.",
        )
    return (
        f"The checkpoint {checkpoint.reference} has no matching inspection step in routing "
        f"{context.seed.routing.name}, or its criteria are malformed: {finding.message}",
        "Add an inspection operation to the routing (or name the existing QC operation so it "
        "reads as inspection), and list each criterion once.",
    )


# --------------------------------------------------------------------------
# referential integrity (REF-001..008)
# --------------------------------------------------------------------------


def _explain_ref_items(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    known = ", ".join(sorted(context.items)) or "none"
    return (
        f"A document references item {finding.subject!r}, which is not in the item master "
        f"({known}). On import the reference would dangle: there is no item to attach the "
        "quantity, unit or reorder level to.",
        f"Add {finding.subject!r} to the item master with its group, uom and stock fields, or "
        f"correct the reference to one of the declared items ({known}).",
    )


def _explain_ref_warehouses(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    note = context.delivery_note
    finished = [name for name, wh in context.warehouses.items() if wh.type == "Finished Goods"]
    target = context.warehouses.get(note.warehouse)
    if target is None:
        return (
            f"Delivery note {note.reference} dispatches from warehouse {note.warehouse!r}, which "
            "is not declared, so the stock movement has no source location.",
            f"Declare warehouse {note.warehouse!r} in the seed, or point the delivery note at a "
            f"declared Finished Goods warehouse ({', '.join(finished) or 'none declared'}).",
        )
    if target.type != "Finished Goods":
        return (
            f"Delivery note {note.reference} dispatches from {note.warehouse!r}, a "
            f"{target.type!r} warehouse. Finished goods must leave from a Finished Goods "
            "warehouse or the stock ledger mixes raw and finished balances.",
            f"Point the delivery note at a Finished Goods warehouse "
            f"({', '.join(finished) or 'declare one first'}).",
        )
    return None


def _explain_ref_workstations(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    declared = ", ".join(sorted(station.name for station in context.seed.workstations)) or "none"
    return (
        f"Routing {context.seed.routing.name} runs an operation on workstation "
        f"{finding.subject!r}, but the workstation master declares only: {declared}. Without "
        "the master record the station has no declared daily capacity, so the route cannot be "
        "judged.",
        f"Add workstation {finding.subject!r} to the workstations section with a description "
        "and minutes_per_day, or correct the routing to a declared workstation.",
    )


def _reference_fix(label: str, field: str, expected: str) -> Tuple[str, str]:
    return (
        f"The {label} does not point at {expected!r}, the only matching record in the seed, so "
        "the document chain cannot be traced on import.",
        f"Set {field} to {expected!r}.",
    )


def _explain_ref_routing(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    return _reference_fix(
        "work order", "production_flow.work_order.routing", context.seed.routing.name
    )


def _explain_ref_bom(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    if not context.bom.materials:
        return (
            f"BOM {context.bom.name} has no material lines, so no material requirement can be "
            "derived from it.",
            f"Add the component lines to {context.bom.name} with a quantity per "
            f"{_fmt(context.bom.quantity)} finished units.",
        )
    label = finding.subject
    field = (
        "production_flow.material_request.bom"
        if label == "material request"
        else "production_flow.work_order.bom"
    )
    return _reference_fix(label, field, context.bom.name)


def _explain_ref_chain(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    chain = (
        f"{context.quotation.reference} -> {context.sales_order.reference} -> "
        f"{context.material_request.reference} -> {context.work_order.reference} -> "
        f"{context.quality.reference} -> {context.delivery_note.reference}"
    )
    return (
        f"The demand chain {chain} is broken at '{finding.subject}': {finding.message} "
        "Without the explicit back-reference an import carries no traceability from dispatch "
        "back to the quotation.",
        "Set the named back-reference field to the predecessor document's reference exactly as "
        f"it appears in the chain ({chain}).",
    )


def _explain_ref_customer(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    customer = context.seed.commercial_flow.customer
    field = (
        "commercial_flow.quotation.customer"
        if finding.subject == "quotation"
        else "commercial_flow.sales_order.customer"
    )
    return _reference_fix(finding.subject, field, customer.code)


def _explain_ref_item_chain(context: Context, finding: Finding) -> Optional[Tuple[str, str]]:
    return (
        f"Document {finding.subject} is for a different item than {context.bom.name} builds "
        f"({context.bom.finished_item!r}). The chain would sell one item and manufacture "
        "another, and every quantity check downstream would be about the wrong product.",
        f"Set the item on {finding.subject} to {context.bom.finished_item!r}, or point the BOM "
        "at the item the chain actually sells.",
    )


_HANDLERS = {
    "QTY-005": _explain_shortage,
    "QTY-006": _explain_delivery,
    "CAP-001": _explain_route,
    "CAP-002": _explain_window,
    "CAP-003": _explain_capacity,
    "CAP-004": _explain_station_capacity,
    "QC-001": _explain_qc_coverage,
    "QC-002": _explain_qc_evidence,
    "QC-003": _explain_qc_gate,
    "REF-001": _explain_ref_items,
    "REF-002": _explain_ref_warehouses,
    "REF-003": _explain_ref_workstations,
    "REF-004": _explain_ref_routing,
    "REF-005": _explain_ref_bom,
    "REF-006": _explain_ref_chain,
    "REF-007": _explain_ref_customer,
    "REF-008": _explain_ref_item_chain,
}
