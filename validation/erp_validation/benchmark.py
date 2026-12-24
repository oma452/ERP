"""Fault-injection benchmark: how much of a corrupted seed does the engine catch?

The corrected demo seed passes all 33 rules. That proves the seed is clean; it
says nothing about whether the rules would notice if it stopped being clean.
This module answers that question the direct way: it takes the clean seed,
injects exactly one realistic fault per variant (100 variants, ten categories
of ten), runs the full engine on each variant, and records whether anything
fired.

Definitions, stated once so the numbers cannot be spun:

- **caught (error)** - at least one ``ERROR`` finding, or the seed no longer
  parses at all (a required field removed is caught by the schema layer
  before any rule runs; that is recorded separately as ``parse_error``).
- **caught (warning only)** - no error, but at least one ``WARN``. The engine
  noticed, but a non-strict import gate would still let the data through.
- **missed** - no error and no warning. The corrupted seed validates clean.

The catalogue deliberately includes faults a factory dataset really contains
that this engine has no rule for: a reorder level that is too low for the
forecast but still above one order's draw, opening stock inflated by a
misplaced zero, a BOM line that understates the recipe, a unit relabelled
from kilograms to grams or tonnes (the numbers still reconcile), duplicate
warehouse and workstation master records, a ten-times price typo. Those are
expected to be missed, and the report says so per fault instead of tuning
the catalogue until the score looks good. The catch rate is whatever it is.

Everything is deterministic: the same seed always produces the same 100
variants in the same order, with no randomness and no clock.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .context import Config
from .models import Seed, SeedError

Mutator = Callable[[Dict[str, Any]], None]

CATEGORIES: Tuple[str, ...] = (
    "referential-integrity",
    "stock-and-reorder",
    "quantity-arithmetic",
    "unit-mismatch",
    "schedule-and-dates",
    "capacity-overload",
    "qc-evidence",
    "missing-fields-and-metadata",
    "duplicate-identifiers",
    "commercial-sanity",
)


@dataclass(frozen=True)
class Fault:
    """One injected corruption: what changed, and which rules should notice."""

    id: str
    category: str
    description: str
    expected_rules: Tuple[str, ...]
    mutate: Mutator
    #: honest explanation used in the report if the engine misses this fault
    miss_analysis: str = ""


# --------------------------------------------------------------------------
# small path helpers over the raw seed dict
# --------------------------------------------------------------------------


def _set(path: str, value: Any) -> Mutator:
    def mutate(data: Dict[str, Any]) -> None:
        keys = path.split(".")
        node: Any = data
        for key in keys[:-1]:
            node = node[int(key)] if isinstance(node, list) else node[key]
        last = keys[-1]
        if isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value

    return mutate


def _delete(path: str) -> Mutator:
    def mutate(data: Dict[str, Any]) -> None:
        keys = path.split(".")
        node: Any = data
        for key in keys[:-1]:
            node = node[int(key)] if isinstance(node, list) else node[key]
        last = keys[-1]
        if isinstance(node, list):
            del node[int(last)]
        else:
            del node[last]

    return mutate


def _append(path: str, value: Any) -> Mutator:
    def mutate(data: Dict[str, Any]) -> None:
        node: Any = data
        for key in path.split("."):
            node = node[int(key)] if isinstance(node, list) else node[key]
        node.append(copy.deepcopy(value))

    return mutate


def _item(index: int, field: str) -> str:
    return f"items.{index}.{field}"


# Item indexes in demo/factory_seed.json: 0 film, 1 ink, 2 finished pouch.
_FILM, _INK, _POUCH = 0, 1, 2
_QTN = "commercial_flow.quotation"
_SO = "commercial_flow.sales_order"
_MR = "production_flow.material_request"
_WO = "production_flow.work_order"
_QC = "production_flow.quality_checkpoint"
_DN = "production_flow.delivery_note"


def fault_catalogue() -> List[Fault]:
    """The 100 faults, ten per category, in a fixed order."""
    faults: List[Fault] = []

    def add(category: str, description: str, expected: Sequence[str], mutate: Mutator, miss: str = "") -> None:
        faults.append(
            Fault(
                id=f"{category}-{sum(1 for fault in faults if fault.category == category) + 1:02d}",
                category=category,
                description=description,
                expected_rules=tuple(expected),
                mutate=mutate,
                miss_analysis=miss,
            )
        )

    # -- referential integrity -------------------------------------------
    cat = "referential-integrity"
    add(cat, "quotation is for the film item instead of the pouch the BOM builds", ("REF-008",),
        _set(f"{_QTN}.item", "RM-FLM-030"))
    add(cat, "sales order references an item that is not in the item master", ("REF-001", "REF-008"),
        _set(f"{_SO}.item", "FG-POUCH-999"))
    add(cat, "BOM film line references a mistyped item code", ("REF-001", "UOM-003"),
        _set("bom.materials.0.item", "RM-FLM-999"))
    add(cat, "delivery note dispatches from the raw-material store", ("REF-002",),
        _set(f"{_DN}.warehouse", "RAW - SHD"))
    add(cat, "delivery note dispatches from a warehouse that is not declared", ("REF-002",),
        _set(f"{_DN}.warehouse", "FG - XXX"))
    add(cat, "printing operation runs on an undeclared workstation", ("REF-003",),
        _set("routing.operations.0.workstation", "PRN-99"))
    add(cat, "work order names a routing the seed does not define", ("REF-004",),
        _set(f"{_WO}.routing", "RT-OTHER-01"))
    add(cat, "material request points at a different BOM", ("REF-005",),
        _set(f"{_MR}.bom", "BOM-OTHER-001"))
    add(cat, "sales order back-reference points at the wrong quotation", ("REF-006",),
        _set(f"{_SO}.quotation", "QTN-DEMO-2609-99"))
    add(cat, "quotation is raised for a customer the seed does not define", ("REF-007",),
        _set(f"{_QTN}.customer", "CUST-DEMO-99"))

    # -- stock and reorder -------------------------------------------------
    cat = "stock-and-reorder"
    add(cat, "film opening stock cut to 500 kg, below the 576 kg one order draws", ("QTY-005",),
        _set(_item(_FILM, "on_hand"), 500.0))
    add(cat, "ink opening stock cut to 10 kg, below the 15.6 kg one order draws", ("QTY-005",),
        _set(_item(_INK, "on_hand"), 10.0))
    add(cat, "film opening stock recorded as a negative balance", ("QTY-005",),
        _set(_item(_FILM, "on_hand"), -50.0))
    add(cat, "ink opening stock recorded as a negative balance", ("QTY-005",),
        _set(_item(_INK, "on_hand"), -1.0))
    add(cat, "film reorder level back at 180 kg, below one order's draw", ("QTY-005",),
        _set(_item(_FILM, "reorder_level"), 180))
    add(cat, "ink reorder level back at 12 kg, below one order's draw", ("QTY-005",),
        _set(_item(_INK, "reorder_level"), 12))
    add(cat, "film reorder level 700 kg: above one order's draw, below the 991.7 kg the forecast recommends",
        ("QTY-005",), _set(_item(_FILM, "reorder_level"), 700),
        "QTY-005 only compares the level with one order's draw (576 kg) and the projected "
        "balance (824 kg). Judging 700 kg too low needs the forecast's lead-time demand, "
        "which the validation rules do not consult.")
    add(cat, "film opening stock inflated tenfold by a misplaced zero (14,000 kg)", ("QTY-005",),
        _set(_item(_FILM, "on_hand"), 14000.0),
        "No rule checks whether a stock balance is plausible for the warehouse or the order "
        "size; a larger balance only makes every shortage check easier to pass.")
    add(cat, "film opening stock not recorded at all", ("QTY-005",),
        _delete(_item(_FILM, "on_hand")))
    add(cat, "ink reorder level not recorded at all", ("QTY-005",),
        _delete(_item(_INK, "reorder_level")),
        "A missing reorder level is treated as 'no trigger declared' and the shortage row "
        "still reports COVERED; no rule requires a reorder level on a raw material.")

    # -- quantity arithmetic ----------------------------------------------
    cat = "quantity-arithmetic"
    add(cat, "quotation quantity 11,000 against a 12,000 sales order", ("QTY-003",),
        _set(f"{_QTN}.quantity", 11000))
    add(cat, "material request covers only 10,000 of the 12,000 ordered", ("QTY-003", "QTY-004"),
        _set(f"{_MR}.quantity", 10000))
    add(cat, "work order builds 13,000 against a 12,000 order", ("QTY-003",),
        _set(f"{_WO}.quantity", 13000))
    add(cat, "delivery note ships 12,500, more than the work order produced", ("QTY-003", "QTY-006"),
        _set(f"{_DN}.quantity", 12500))
    add(cat, "BOM base quantity set to zero", ("QTY-001", "QTY-002"),
        _set("bom.quantity", 0))
    add(cat, "BOM film line quantity set to zero", ("QTY-001",),
        _set("bom.materials.0.quantity", 0))
    add(cat, "BOM ink line quantity recorded as negative", ("QTY-001",),
        _set("bom.materials.1.quantity", -1.3))
    add(cat, "material request purpose recorded as Purchase, not Manufacture", ("QTY-004",),
        _set(f"{_MR}.purpose", "Purchase"))
    add(cat, "BOM film line understated at 40 kg per 1,000 instead of 48 kg", ("QTY-002",),
        _set("bom.materials.0.quantity", 40.0),
        "The requirement is derived from the BOM, so a wrong recipe produces a wrong "
        "requirement that still reconciles with stock. Nothing in the seed states the "
        "true consumption to compare against.")
    add(cat, "sales order quantity keyed as 12,001", ("QTY-003",),
        _set(f"{_SO}.quantity", 12001))

    # -- unit mismatch ------------------------------------------------------
    cat = "unit-mismatch"
    add(cat, "film unit recorded as LITRE, which the unit registry does not know", ("UOM-001",),
        _set(_item(_FILM, "uom"), "LITRE"))
    add(cat, "finished good stocked in KG while every document counts Nos", ("UOM-002", "UOM-004"),
        _set(_item(_POUCH, "uom"), "KG"))
    add(cat, "BOM base quantity expressed in KG instead of Nos", ("UOM-002",),
        _set("bom.uom", "KG"))
    add(cat, "quotation quantity stated in KG", ("UOM-004",),
        _set(f"{_QTN}.uom", "KG"))
    add(cat, "delivery note quantity stated in dozens", ("UOM-004",),
        _set(f"{_DN}.uom", "Dozen"))
    add(cat, "ink unit relabelled from KG to G, numbers unchanged", ("UOM-001", "UOM-003"),
        _set(_item(_INK, "uom"), "G"),
        "Grams are a known unit and the BOM conversion is declared, not derived from a "
        "unit family, so 15.6 'G' against 45 'G' on hand still reconciles. The engine "
        "checks that units agree, not that the chosen unit is the sane scale.")
    add(cat, "film unit relabelled from KG to TON, numbers unchanged", ("UOM-001", "UOM-003"),
        _set(_item(_FILM, "uom"), "TON"),
        "Same gap as the gram relabel: tonnes are registered, the declared conversion "
        "still divides cleanly, and 576 'TON' against 1,400 'TON' passes every check.")
    add(cat, "sales order states no unit for its quantity", ("UOM-004",),
        _delete(f"{_SO}.uom"))
    add(cat, "BOM states no unit for its base quantity", ("UOM-002",),
        _delete("bom.uom"))
    add(cat, "work order quantity stated in PCS instead of Nos", ("UOM-004",),
        _set(f"{_WO}.uom", "PCS"))

    # -- schedule and dates -------------------------------------------------
    cat = "schedule-and-dates"
    add(cat, "sales order dated before the quotation it comes from", ("DATE-001",),
        _set(f"{_SO}.order_date", "2026-09-10"))
    add(cat, "promised delivery date before production ends", ("DATE-001",),
        _set(f"{_SO}.delivery_date", "2026-09-22"))
    add(cat, "work order starts before the quotation exists", ("DATE-001",),
        _set(f"{_WO}.planned_start", "2026-09-10"))
    add(cat, "work order planned end before its planned start", ("CAP-002", "DATE-001"),
        _set(f"{_WO}.planned_end", "2026-09-20"))
    add(cat, "quotation dated in the previous fiscal year", ("DATE-002",),
        _set(f"{_QTN}.date", "2025-09-14"))
    add(cat, "promised delivery date in the next fiscal year", ("DATE-002",),
        _set(f"{_SO}.delivery_date", "2027-01-15"))
    add(cat, "work order planned to start on a Saturday", ("DATE-003",),
        _set(f"{_WO}.planned_start", "2026-09-19"))
    add(cat, "delivery note posted the day before the QC inspection", ("QC-003",),
        _set(f"{_DN}.posting_date", "2026-09-23"))
    add(cat, "delivery note posted after the promised delivery date", ("DATE-001",),
        _set(f"{_DN}.posting_date", "2026-09-30"))
    add(cat, "sales order records no order date", ("DATE-001",),
        _delete(f"{_SO}.order_date"))

    # -- capacity overload --------------------------------------------------
    cat = "capacity-overload"
    add(cat, "printing run time keyed as 200 minutes per 1,000 instead of 38", ("CAP-003",),
        _set("routing.operations.0.minutes_per_1000", 200))
    add(cat, "conversion run time keyed as 180 minutes per 1,000 instead of 44", ("CAP-003",),
        _set("routing.operations.1.minutes_per_1000", 180))
    add(cat, "QC run time keyed as 150 minutes per 1,000 instead of 12", ("CAP-003",),
        _set("routing.operations.2.minutes_per_1000", 150))
    add(cat, "printing station capacity cut to 100 minutes per day", ("CAP-003",),
        _set("workstations.0.minutes_per_day", 100))
    add(cat, "converter capacity cut to 120 minutes per day", ("CAP-003",),
        _set("workstations.1.minutes_per_day", 120))
    add(cat, "QC bench declares zero productive minutes per day", ("CAP-004",),
        _set("workstations.2.minutes_per_day", 0))
    add(cat, "printing station declares no daily capacity", ("CAP-004",),
        _delete("workstations.0.minutes_per_day"))
    add(cat, "printing run time recorded as zero", ("CAP-001",),
        _set("routing.operations.0.minutes_per_1000", 0))
    add(cat, "printing run time understated at 20 minutes per 1,000 instead of 38", ("CAP-003",),
        _set("routing.operations.0.minutes_per_1000", 20),
        "A faster route only fits the window more easily. No rule knows the true run "
        "time, so optimistic routing data is invisible to a feasibility check.")
    def saturday_window(data: Dict[str, Any]) -> None:
        data["production_flow"]["work_order"].update(
            {"planned_start": "2026-09-26", "planned_end": "2026-09-26"}
        )

    add(cat, "work order window is a single Saturday, with no working day in it", ("CAP-002", "CAP-003"),
        saturday_window)

    # -- QC evidence ---------------------------------------------------------
    cat = "qc-evidence"
    add(cat, "checkpoint outcome field removed, free-text result left behind", ("QC-002", "QC-003"),
        _delete(f"{_QC}.outcome"))
    add(cat, "checkpoint outcome FAIL with no rejected quantity, goods still dispatched",
        ("QC-002", "QC-003"), _set(f"{_QC}.outcome", "FAIL"))
    add(cat, "all measurements removed from the checkpoint", ("QC-002", "QC-003"),
        _delete(f"{_QC}.measurements"))
    add(cat, "net-count measurement missing, two of three criteria measured", ("QC-002",),
        _delete(f"{_QC}.measurements.2"))
    add(cat, "seal integrity reading 6 N/15mm against a >= 8 limit, outcome still PASS", ("QC-002",),
        _set(f"{_QC}.measurements.0.value", 6.0))
    add(cat, "print registration reading 0.9 mm against a <= 0.5 limit, outcome still PASS", ("QC-002",),
        _set(f"{_QC}.measurements.1.value", 0.9))
    add(cat, "no inspector named on the checkpoint", ("QC-002",),
        _delete(f"{_QC}.inspector"))
    add(cat, "checkpoint signed by the Sales Coordinator, not an inspection role", ("QC-002",),
        _set(f"{_QC}.inspector", "Sales Coordinator"))
    add(cat, "free-text result replaced with a placeholder pass", ("QC-002",),
        _set(f"{_QC}.result", "PASS - illustrative"))
    add(cat, "seal integrity reading 120 N/15mm, ten times the plausible value, inside its >= 8 limit",
        ("QC-002",), _set(f"{_QC}.measurements.0.value", 120.0),
        "The limit is one-sided, so any reading above it is evidence. No rule checks a "
        "measurement for physical plausibility, only against the limit written beside it.")

    # -- missing fields and metadata -----------------------------------------
    cat = "missing-fields-and-metadata"
    add(cat, "classification no longer marks the dataset synthetic", ("SEED-001",),
        _set("classification", "Factory demonstration data"))
    add(cat, "classification marks the dataset synthetic but does not forbid production use", ("SEED-001",),
        _set("classification", "SYNTHETIC"))
    add(cat, "currency recorded as a two-letter code", ("SEED-002",),
        _set("company.currency", "EG"))
    add(cat, "fiscal year recorded as 1800", ("SEED-002", "DATE-002"),
        _set("company.fiscal_year", "1800"))
    add(cat, "generated_for section removed entirely", ("SEED-002",),
        _delete("generated_for"))
    add(cat, "quotation rate removed entirely", ("COST-001",),
        _delete(f"{_QTN}.rate"))
    add(cat, "delivery note warehouse removed entirely", ("REF-002",),
        _delete(f"{_DN}.warehouse"))
    add(cat, "roles cut to two, so segregation of duties cannot hold", ("SEED-004",),
        _set("controls.roles", ["Sales Coordinator", "QC Inspector"]))
    add(cat, "posting policy no longer reads as a prohibition", ("SEED-004",),
        _set("controls.posting_policy", "Records may be posted freely."))
    add(cat, "workstation master section removed entirely", ("REF-003",),
        _delete("workstations"))

    # -- duplicate identifiers ------------------------------------------------
    cat = "duplicate-identifiers"
    add(cat, "sales order reuses the quotation reference", ("SEED-003",),
        _set(f"{_SO}.reference", "QTN-DEMO-2609-01"))
    add(cat, "delivery note reuses the work order reference", ("SEED-003",),
        _set(f"{_DN}.reference", "WO-DEMO-2609-01"))
    add(cat, "QC checkpoint reuses the material request reference", ("SEED-003",),
        _set(f"{_QC}.reference", "MR-DEMO-2609-01"))
    add(cat, "film appears on two BOM lines", ("QTY-001",),
        _append("bom.materials", {"item": "RM-FLM-030", "quantity": 48.0}))
    add(cat, "two routing operations share sequence 10", ("CAP-001",),
        _set("routing.operations.1.sequence", 10))
    add(cat, "seal integrity listed twice in the QC criteria", ("QC-001",),
        _append(f"{_QC}.criteria", "seal integrity"))
    add(cat, "QC Inspector role declared twice", ("SEED-004",),
        _append("controls.roles", "QC Inspector"))
    add(cat, "ink item reuses the film item code", ("REF-001",),
        _set(_item(_INK, "code"), "RM-FLM-030"))
    add(cat, "finished-goods warehouse declared twice", ("REF-002",),
        _append("warehouses", {"name": "FG - SHD", "type": "Finished Goods"}),
        "Warehouses are indexed by name when the context is built, so the duplicate "
        "silently overwrites the first record and no rule counts master records.")
    add(cat, "printing workstation declared twice", ("REF-003",),
        _append("workstations", {"name": "PRN-01", "description": "Flexographic printing line",
                                 "minutes_per_day": 480}),
        "Same gap as the duplicate warehouse: workstations are looked up by name, and "
        "no rule checks the master list itself for duplicates.")

    # -- commercial sanity -----------------------------------------------------
    cat = "commercial-sanity"
    add(cat, "quoted rate 4.00 against a 4.85 standard rate", ("COST-001",),
        _set(f"{_QTN}.rate", 4.0))
    add(cat, "quoted rate a fraction below standard (4.84 against 4.85)", ("COST-001",),
        _set(f"{_QTN}.rate", 4.84))
    add(cat, "quoted rate recorded as zero", ("COST-001",),
        _set(f"{_QTN}.rate", 0))
    add(cat, "finished good has no standard rate to compare the quote against", ("COST-001",),
        _delete(_item(_POUCH, "standard_rate")))
    add(cat, "quoted rate keyed ten times too high (62.0 instead of 6.2)", ("COST-001",),
        _set(f"{_QTN}.rate", 62.0),
        "COST-001 only guards the floor. A quote far above standard reads as a healthy "
        "margin, so an overpricing typo is invisible.")
    add(cat, "standard rate decimal-slipped to 0.485", ("COST-001",),
        _set(_item(_POUCH, "standard_rate"), 0.485),
        "The comparison still passes, with an implausible margin recorded as INFO. No "
        "rule bounds the margin from above.")
    add(cat, "finished good grouped as Raw Material", ("UOM-002",),
        _set(_item(_POUCH, "group"), "Raw Material"))
    add(cat, "quoted rate recorded as negative", ("COST-001",),
        _set(f"{_QTN}.rate", -6.2))
    add(cat, "film grouped as Finished Good", ("UOM-002",),
        _set(_item(_FILM, "group"), "Finished Good"),
        "Only the item the BOM builds has its group checked. A raw material grouped as "
        "a finished good is not examined by any rule.")
    add(cat, "quoted rate exactly at standard, a zero-margin order", ("COST-001",),
        _set(f"{_QTN}.rate", 4.85),
        "COST-001 fires strictly below standard. Pricing at standard, with no margin "
        "for conversion cost, passes as a 0.0 per cent margin INFO finding.")

    return faults


def inject(seed_data: Mapping[str, Any], fault: Fault) -> Dict[str, Any]:
    """A deep copy of the seed with exactly this one fault applied."""
    variant = copy.deepcopy(dict(seed_data))
    fault.mutate(variant)
    return variant


# --------------------------------------------------------------------------
# running the benchmark
# --------------------------------------------------------------------------


def _run_variant(variant: Mapping[str, Any], config: Config) -> Dict[str, Any]:
    """Validate one variant; classify the outcome against the definitions above."""
    # Imported here to keep module import order acyclic: engine imports explain,
    # and the benchmark is only ever driven from the CLI or tests.
    from .engine import run_rules

    try:
        seed = Seed.parse(copy.deepcopy(dict(variant)))
    except SeedError as exc:
        return {
            "outcome": "parse_error",
            "caught": True,
            "rules_fired": [],
            "severities": [],
            "error_findings": 0,
            "warning_findings": 0,
            "explanation_present": False,
            "suggested_fix_present": False,
            "detail": f"schema layer refused the seed: {exc}",
        }
    result = run_rules(seed, config)
    errors = result.findings.errors
    warnings = result.findings.warnings
    if errors:
        outcome = "caught_error"
    elif warnings:
        outcome = "caught_warning"
    else:
        outcome = "missed"
    fired = errors + warnings
    return {
        "outcome": outcome,
        "caught": outcome != "missed",
        "rules_fired": sorted({finding.rule for finding in fired}),
        "severities": sorted({finding.severity for finding in fired}),
        "error_findings": len(errors),
        "warning_findings": len(warnings),
        "explanation_present": bool(fired) and all(finding.explanation for finding in fired),
        "suggested_fix_present": bool(fired) and all(finding.suggested_fix for finding in fired),
        "detail": "; ".join(f"[{finding.severity}] {finding.rule} {finding.subject}: {finding.message}"
                             for finding in fired[:3]),
    }


def run_benchmark(
    seed_data: Mapping[str, Any],
    config: Optional[Config] = None,
    faults: Optional[Sequence[Fault]] = None,
) -> Dict[str, Any]:
    """Inject every fault into the seed, validate each variant, summarise."""
    config = config or Config()
    catalogue = list(faults) if faults is not None else fault_catalogue()

    baseline = _run_variant(seed_data, config)
    results: List[Dict[str, Any]] = []
    for fault in catalogue:
        outcome = _run_variant(inject(seed_data, fault), config)
        results.append(
            {
                "id": fault.id,
                "category": fault.category,
                "description": fault.description,
                "expected_rules": list(fault.expected_rules),
                "expected_rule_fired": bool(set(fault.expected_rules) & set(outcome["rules_fired"]))
                or outcome["outcome"] == "parse_error",
                "miss_analysis": fault.miss_analysis,
                **outcome,
            }
        )

    def summarise(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        injected = len(rows)
        caught_error = sum(1 for row in rows if row["outcome"] in ("caught_error", "parse_error"))
        caught_warning = sum(1 for row in rows if row["outcome"] == "caught_warning")
        missed = sum(1 for row in rows if row["outcome"] == "missed")
        return {
            "injected": injected,
            "caught_error": caught_error,
            "caught_warning_only": caught_warning,
            "caught": caught_error + caught_warning,
            "missed": missed,
            "catch_rate": round((caught_error + caught_warning) / injected, 4) if injected else 0.0,
            "error_catch_rate": round(caught_error / injected, 4) if injected else 0.0,
        }

    by_category = {
        category: summarise([row for row in results if row["category"] == category])
        for category in CATEGORIES
        if any(row["category"] == category for row in results)
    }
    return {
        "baseline": {
            "outcome": baseline["outcome"],
            "error_findings": baseline["error_findings"],
            "warning_findings": baseline["warning_findings"],
        },
        "summary": summarise(results),
        "by_category": by_category,
        "results": results,
    }


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def _pct(rate: float) -> str:
    return f"{rate * 100:.1f}%"


def render_benchmark(report: Mapping[str, Any]) -> str:
    """Plain-text summary for the CLI."""
    summary = report["summary"]
    lines = [
        "Fault-injection benchmark",
        f"Baseline seed: {report['baseline']['error_findings']} errors, "
        f"{report['baseline']['warning_findings']} warnings",
        f"Injected {summary['injected']} faults, one per variant: "
        f"{summary['caught_error']} caught with an error, "
        f"{summary['caught_warning_only']} caught with a warning only, "
        f"{summary['missed']} missed",
        f"Catch rate {_pct(summary['catch_rate'])} "
        f"(error-only {_pct(summary['error_catch_rate'])})",
        "",
        f"{'category':<32} {'injected':>8} {'error':>6} {'warn':>6} {'missed':>7} {'catch':>7}",
    ]
    for category, row in report["by_category"].items():
        lines.append(
            f"{category:<32} {row['injected']:>8} {row['caught_error']:>6} "
            f"{row['caught_warning_only']:>6} {row['missed']:>7} {_pct(row['catch_rate']):>7}"
        )
    misses = [row for row in report["results"] if row["outcome"] == "missed"]
    if misses:
        lines += ["", "Missed faults:"]
        for row in misses:
            lines.append(f"  {row['id']}: {row['description']}")
    return "\n".join(lines)


def render_benchmark_markdown(report: Mapping[str, Any]) -> str:
    """The committed report: method, table, misses with analysis, full listing."""
    summary = report["summary"]
    results = report["results"]
    misses = [row for row in results if row["outcome"] == "missed"]
    warning_only = [row for row in results if row["outcome"] == "caught_warning"]
    parse_errors = [row for row in results if row["outcome"] == "parse_error"]

    lines = [
        "# Fault-injection benchmark",
        "",
        "The corrected demo seed passes all 33 rules with 0 errors and 0 warnings. That proves",
        "the seed is clean; it says nothing about whether the rules would notice if it stopped",
        "being clean. This benchmark measures that: it injects exactly one realistic fault per",
        f"variant into `demo/factory_seed.json` ({summary['injected']} variants, ten categories of ten), runs the",
        "full engine on each variant, and records what fired.",
        "",
        "Reproduce it with:",
        "",
        "```bash",
        "make benchmark        # or: cd validation && python -m erp_validation.cli --benchmark",
        "```",
        "",
        "The generator is deterministic - same seed, same 100 variants, same order, no randomness",
        "and no clock - and lives in `validation/erp_validation/benchmark.py`.",
        "",
        "## Definitions",
        "",
        "- **Caught (error)**: at least one `ERROR` finding, or the seed no longer parses (a",
        "  required field removed is refused by the schema layer before any rule runs; those are",
        "  counted here and listed separately below).",
        "- **Caught (warning only)**: no error, at least one `WARN`. The engine noticed, but a",
        "  non-strict import gate would still let the data through.",
        "- **Missed**: no error and no warning. The corrupted seed validates clean.",
        "",
        "The catalogue deliberately includes faults a factory dataset really contains that this",
        "engine has no rule for - a reorder level too low for the forecast but above one order's",
        "draw, opening stock inflated by a misplaced zero, a BOM line that understates the",
        "recipe, a unit relabelled from kilograms to grams or tonnes, duplicate warehouse and",
        "workstation master records, a ten-times price typo. The score below is whatever it is;",
        "the faults were not tuned to flatter it.",
        "",
        "## Results",
        "",
        f"Baseline (uncorrupted seed): {report['baseline']['error_findings']} errors, "
        f"{report['baseline']['warning_findings']} warnings.",
        "",
        "| Category | Injected | Caught (error) | Caught (warning only) | Missed | Catch rate |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for category, row in report["by_category"].items():
        lines.append(
            f"| {category} | {row['injected']} | {row['caught_error']} | "
            f"{row['caught_warning_only']} | {row['missed']} | {_pct(row['catch_rate'])} |"
        )
    lines.append(
        f"| **Total** | **{summary['injected']}** | **{summary['caught_error']}** | "
        f"**{summary['caught_warning_only']}** | **{summary['missed']}** | "
        f"**{_pct(summary['catch_rate'])}** |"
    )
    lines += [
        "",
        f"Overall catch rate **{_pct(summary['catch_rate'])}** "
        f"({summary['caught']} of {summary['injected']}); "
        f"error-only catch rate **{_pct(summary['error_catch_rate'])}** "
        f"({summary['caught_error']} of {summary['injected']}). "
        f"{len(parse_errors)} of the error catches are schema-layer refusals, listed below.",
        "",
    ]

    explained = [row for row in results if row["outcome"] in ("caught_error", "caught_warning")]
    with_both = [row for row in explained if row["explanation_present"] and row["suggested_fix_present"]]
    lines += [
        f"Every caught variant's error/warning findings carried an explanation and a suggested "
        f"fix: {len(with_both)} of {len(explained)}.",
        "",
        "## Misses, and why",
        "",
    ]
    if misses:
        for row in misses:
            analysis = row["miss_analysis"] or (
                "No analysis was recorded for this fault; it was expected to be caught by "
                + ", ".join(row["expected_rules"])
                + " and was not."
            )
            lines.append(f"- **{row['id']}** ({row['category']}): {row['description']}. {analysis}")
    else:
        lines.append("No misses in this run.")
    lines += [
        "",
        "The pattern is consistent: the engine is strong on internal consistency - broken",
        "references, disagreeing quantities, impossible schedules, missing QC evidence - and",
        "blind to plausible-looking values that are simply wrong, because nothing else in the",
        "seed states the truth to compare them against. Closing those gaps needs either master",
        "data the seed does not carry (true recipe, true run times, warehouse capacity, price",
        "bands) or rules that consult the forecast and simulation, which the validator",
        "deliberately does not do today.",
        "",
        "## Caught with a warning only",
        "",
        "These were noticed, but a non-strict gate (`--strict` off) would import them:",
        "",
    ]
    for row in warning_only:
        lines.append(
            f"- **{row['id']}** ({row['category']}): {row['description']} "
            f"[{', '.join(row['rules_fired'])}]"
        )
    lines += [
        "",
        "## Schema-layer refusals",
        "",
        "These variants never reached the rules; the typed parser refused them and named the",
        "JSON path. They count as caught, but they measure the schema, not the 33 rules:",
        "",
    ]
    for row in parse_errors:
        lines.append(f"- **{row['id']}** ({row['category']}): {row['description']}. {row['detail']}")
    lines += [
        "",
        "## Full listing",
        "",
        "| Fault | Category | Outcome | Rules fired | Expected rule fired |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in results:
        rules = ", ".join(row["rules_fired"]) if row["rules_fired"] else "-"
        lines.append(
            f"| {row['id']} | {row['category']} | {row['outcome']} | {rules} | "
            f"{'yes' if row['expected_rule_fired'] else 'no'} |"
        )
    lines += [
        "",
        "## Limitations",
        "",
        "- One fault per variant, injected into one small synthetic seed. Real corruption is",
        "  often several faults at once, and interacting faults can mask each other.",
        "- The catalogue is hand-written around what the 33 rules claim to check, plus the",
        "  plausible-value faults listed above. It is a regression net and an honesty check,",
        "  not a proof of coverage against arbitrary corruption.",
        "- Catching a fault is not the same as diagnosing it: the listing records which rules",
        "  fired, and the expected-rule column shows whether the rule that should have caught",
        "  it was among them.",
        "",
    ]
    return "\n".join(lines)
