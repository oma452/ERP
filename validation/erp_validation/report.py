"""Human-readable rendering of a validation result."""
from __future__ import annotations

from typing import List, Sequence

from .engine import ValidationResult
from .findings import ERROR, INFO, WARN
from .rules import SECTIONS, station_capacity

WIDTH = 96


def _rule(title: str) -> str:
    return f"{title}\n{'-' * min(len(title), WIDTH)}"


def _table(rows: Sequence[Sequence[str]], headers: Sequence[str]) -> List[str]:
    if not rows:
        return ["  (none)"]
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    lines = ["  " + "  ".join(header.ljust(widths[index]) for index, header in enumerate(headers))]
    lines.append("  " + "  ".join("-" * width for width in widths))
    for row in rows:
        lines.append("  " + "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)))
    return lines


def render(result: ValidationResult) -> str:
    lines: List[str] = []
    lines.append("=" * WIDTH)
    lines.append("SHIBL FACTORY SEED VALIDATION")
    lines.append("=" * WIDTH)

    if result.load_error:
        lines.append(f"Seed: {result.load_error}")
        lines.append("")
        lines.append("VERDICT: FAIL - the seed could not be read, so no rule was evaluated")
        return "\n".join(lines)

    seed = result.seed
    lines.append(f"Dataset:      {seed.dataset}")
    lines.append(f"Source:       {seed.source_path}")
    lines.append(f"Classification: {seed.classification}")
    lines.append(f"Company:      {seed.company.name} ({seed.company.currency}, FY{seed.company.fiscal_year})")
    lines.append("Mode:         OFFLINE DRY RUN - nothing is imported, posted or sent")
    lines.append(f"Calendar:     {result.config.calendar.describe()}")
    lines.append("")

    counts = result.findings.counts()
    verdict = "PASS" if result.ok else "FAIL"
    lines.append(
        f"VERDICT: {verdict} - {counts['errors']} error(s), {counts['warnings']} warning(s), "
        f"{counts['infos']} note(s) across {len(result.rules_run)} rules"
    )
    if result.config.strict and result.findings.warnings and not result.findings.errors:
        lines.append("  (strict mode: warnings are treated as failures)")
    lines.append("")

    # -- rule table ---------------------------------------------------------
    lines.append(_rule("Rule results"))
    by_section = {}
    for status in result.rule_status():
        by_section.setdefault(status["section"], []).append(status)
    for section in SECTIONS:
        entries = by_section.get(section, [])
        if not entries:
            continue
        lines.append(f"  {section}")
        rows = [[entry["rule"], entry["status"], entry["title"]] for entry in entries]
        lines.extend(_table(rows, ["RULE", "STATUS", "WHAT IT CHECKS"]))
        lines.append("")

    # -- findings -----------------------------------------------------------
    for severity, title in ((ERROR, "Errors - the seed fails these rules"), (WARN, "Warnings - cannot be checked, or will break on import"), (INFO, "Notes")):
        entries = result.findings.of_severity(severity)
        lines.append(_rule(f"{title} ({len(entries)})"))
        if not entries:
            lines.append("  (none)")
        for finding in entries:
            lines.append(f"  [{finding.rule}] {finding.subject}")
            for chunk in _wrap(finding.message, WIDTH - 6):
                lines.append(f"      {chunk}")
            if finding.explanation:
                for chunk in _wrap(f"Why: {finding.explanation}", WIDTH - 6):
                    lines.append(f"      {chunk}")
            if finding.suggested_fix:
                for chunk in _wrap(f"Fix: {finding.suggested_fix}", WIDTH - 6):
                    lines.append(f"      {chunk}")
        lines.append("")

    # -- requirement --------------------------------------------------------
    lines.append(_rule("Material requirement"))
    if result.context.requirements:
        lines.append(
            f"  Order {result.context.sales_order.reference}: "
            f"{_fmt(result.context.order_quantity)} units = {result.context.batches} batch(es) of "
            f"{_fmt(result.seed.bom.quantity)} from {result.seed.bom.name}"
        )
        rows = [
            [
                row.item,
                f"{_fmt(row.per_batch)} {row.uom}",
                str(row.batches),
                f"{_fmt(row.gross)} {row.uom}",
            ]
            for row in result.context.requirements
        ]
        lines.extend(_table(rows, ["COMPONENT", "PER BATCH", "BATCHES", "GROSS REQUIREMENT"]))
    else:
        lines.append("  (no requirement could be derived)")
    lines.append("")

    # -- shortage -----------------------------------------------------------
    lines.append(_rule("Stock and reorder-level reconciliation"))
    if result.context.shortages:
        rows = []
        for row in result.context.shortages:
            rows.append(
                [
                    row.item,
                    f"{_fmt(row.required)} {row.uom}",
                    "unknown" if row.on_hand is None else _fmt(row.on_hand),
                    "-" if row.reorder_level is None else _fmt(row.reorder_level),
                    "unknown" if row.projected_balance is None else _fmt(row.projected_balance),
                    row.status,
                ]
            )
        lines.extend(
            _table(rows, ["COMPONENT", "REQUIRED", "ON HAND", "REORDER", "AFTER ISSUE", "STATUS"])
        )
        for row in result.context.shortages:
            lines.append(f"  {row.item}: {row.note}")
    else:
        lines.append("  (nothing to reconcile)")
    lines.append("")

    # -- capacity -----------------------------------------------------------
    lines.append(_rule("Capacity"))
    capacity = result.context.capacity
    if capacity:
        work = result.seed.production_flow.work_order
        lines.append(
            f"  Window {work.planned_start} to {work.planned_end}: {capacity.working_days} working day(s), "
            f"{_fmt(capacity.available_minutes)} min available per station"
        )
        lines.append(
            f"  Route load to build {_fmt(capacity.production_quantity)} units "
            f"({_fmt(capacity.order_quantity)} ordered, {result.context.batches} batch(es)): "
            f"{_fmt(capacity.route_minutes)} machine-minutes - "
            f"{'feasible' if capacity.feasible else 'NOT feasible'}"
        )
        rows = []
        for station, minutes in sorted(capacity.by_workstation.items()):
            daily, _declared = station_capacity(result.context, station)
            needed = minutes / daily if daily else float("inf")
            fits = "yes" if needed <= capacity.working_days + 1e-9 else "NO"
            rows.append([station, f"{_fmt(minutes)} min", _fmt(daily), f"{needed:.2f}", fits])
        lines.extend(_table(rows, ["WORKSTATION", "LOAD", "MIN/DAY", "DAYS NEEDED", "FITS"]))
    else:
        lines.append("  (capacity could not be evaluated)")
    lines.append("")

    # -- plan ---------------------------------------------------------------
    lines.append(_rule("Import plan"))
    status_counts = result.plan_status()
    lines.append(
        f"  {status_counts.get('ready', 0)} ready, {status_counts.get('warning', 0)} with warnings, "
        f"{status_counts.get('blocked', 0)} blocked"
    )
    rows = []
    for step in result.plan:
        blockers = ", ".join(step.blocked_by) if step.blocked_by else ""
        rows.append([str(step.sequence), step.doctype, step.reference, step.status.upper(), blockers])
    lines.extend(_table(rows, ["#", "DOCTYPE", "REFERENCE", "STATUS", "BLOCKED BY"]))
    lines.append("")

    if result.context.notes:
        lines.append(_rule("Assumptions"))
        for note in result.context.notes:
            for chunk in _wrap(note, WIDTH - 4):
                lines.append(f"  {chunk}")
        lines.append("")

    lines.append("=" * WIDTH)
    lines.append(f"RESULT: {verdict}")
    lines.append("=" * WIDTH)
    return "\n".join(lines)


def _fmt(value: float) -> str:
    # never crash formatting a number, however absurd: int(inf) raises
    if value != value or value in (float("inf"), float("-inf")) or abs(value) > 1e15:
        return f"{value:g}"
    if value == int(value):
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def _wrap(text: str, width: int) -> List[str]:
    words = text.split()
    lines: List[str] = []
    current = ""
    for word in words:
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= width:
            current += " " + word
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]
