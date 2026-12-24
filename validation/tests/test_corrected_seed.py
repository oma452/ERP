"""The corrected seed that ships in demo/factory_seed.json.

These tests are the contract for the repair: the data must pass the engine, the
business facts must be unchanged, and the set of edited fields must be exactly
the documented list. Any future edit to the seed that is not on that list fails
here.
"""
from __future__ import annotations

import json

from conftest import FIXTURE, corrected_seed_path
from erp_validation.context import Config
from erp_validation.engine import load_seed, run_rules
from erp_validation.rules import qc_evidence


def flat(node, prefix=""):
    out = {}
    if isinstance(node, dict):
        for key, value in node.items():
            out.update(flat(value, f"{prefix}.{key}" if prefix else key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            out.update(flat(value, f"{prefix}[{index}]"))
    else:
        out[prefix] = node
    return out


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate(config=None):
    return run_rules(load_seed(corrected_seed_path()), config or Config())


EXPECTED_ADDED_PATHS = frozenset({
    "bom.uom",
    "commercial_flow.quotation.customer",
    "commercial_flow.quotation.uom",
    "commercial_flow.sales_order.customer",
    "commercial_flow.sales_order.item",
    "commercial_flow.sales_order.order_date",
    "commercial_flow.sales_order.quotation",
    "commercial_flow.sales_order.uom",
    "items[0].on_hand",
    "items[1].on_hand",
    "items[2].on_hand",
    "production_flow.delivery_note.posting_date",
    "production_flow.delivery_note.sales_order",
    "production_flow.delivery_note.uom",
    "production_flow.delivery_note.work_order",
    "production_flow.material_request.bom",
    "production_flow.material_request.item",
    "production_flow.material_request.sales_order",
    "production_flow.material_request.uom",
    "production_flow.quality_checkpoint.checked_at",
    "production_flow.quality_checkpoint.inspector",
    "production_flow.quality_checkpoint.measurements[0].criterion",
    "production_flow.quality_checkpoint.measurements[0].limit",
    "production_flow.quality_checkpoint.measurements[0].unit",
    "production_flow.quality_checkpoint.measurements[0].value",
    "production_flow.quality_checkpoint.measurements[1].criterion",
    "production_flow.quality_checkpoint.measurements[1].limit",
    "production_flow.quality_checkpoint.measurements[1].unit",
    "production_flow.quality_checkpoint.measurements[1].value",
    "production_flow.quality_checkpoint.measurements[2].criterion",
    "production_flow.quality_checkpoint.measurements[2].limit",
    "production_flow.quality_checkpoint.measurements[2].unit",
    "production_flow.quality_checkpoint.measurements[2].value",
    "production_flow.quality_checkpoint.outcome",
    "production_flow.quality_checkpoint.rejected_quantity",
    "production_flow.quality_checkpoint.work_order",
    "production_flow.work_order.bom",
    "production_flow.work_order.item",
    "production_flow.work_order.material_request",
    "production_flow.work_order.routing",
    "production_flow.work_order.uom",
    "workstations[0].description",
    "workstations[0].minutes_per_day",
    "workstations[0].name",
    "workstations[1].description",
    "workstations[1].minutes_per_day",
    "workstations[1].name",
    "workstations[2].description",
    "workstations[2].minutes_per_day",
    "workstations[2].name",
})
CHANGED_PATHS = frozenset(
    {
        "production_flow.work_order.planned_end",
        "production_flow.quality_checkpoint.result",
        "items[0].reorder_level",
        "items[1].reorder_level",
    }
)

#: fields that must survive the repair untouched
PRESERVED_PATHS = (
    "dataset",
    "classification",
    "generated_for",
    "company.name",
    "company.currency",
    "company.fiscal_year",
    "warehouses[0].name",
    "warehouses[0].type",
    "warehouses[1].name",
    "warehouses[1].type",
    "warehouses[2].name",
    "warehouses[2].type",
    "items[0].code",
    "items[0].name",
    "items[0].group",
    "items[0].uom",
    "items[1].code",
    "items[1].name",
    "items[1].group",
    "items[1].uom",
    "items[2].code",
    "items[2].name",
    "items[2].group",
    "items[2].uom",
    "items[2].standard_rate",
    "routing.name",
    "routing.operations[0].sequence",
    "routing.operations[0].operation",
    "routing.operations[0].workstation",
    "routing.operations[0].minutes_per_1000",
    "routing.operations[1].sequence",
    "routing.operations[1].operation",
    "routing.operations[1].workstation",
    "routing.operations[1].minutes_per_1000",
    "routing.operations[2].sequence",
    "routing.operations[2].operation",
    "routing.operations[2].workstation",
    "routing.operations[2].minutes_per_1000",
    "bom.name",
    "bom.finished_item",
    "bom.quantity",
    "bom.materials[0].item",
    "bom.materials[0].quantity",
    "bom.materials[1].item",
    "bom.materials[1].quantity",
    "commercial_flow.customer.code",
    "commercial_flow.customer.name",
    "commercial_flow.customer.territory",
    "commercial_flow.quotation.reference",
    "commercial_flow.quotation.date",
    "commercial_flow.quotation.item",
    "commercial_flow.quotation.quantity",
    "commercial_flow.quotation.rate",
    "commercial_flow.sales_order.reference",
    "commercial_flow.sales_order.delivery_date",
    "commercial_flow.sales_order.quantity",
    "production_flow.material_request.reference",
    "production_flow.material_request.purpose",
    "production_flow.material_request.quantity",
    "production_flow.work_order.reference",
    "production_flow.work_order.planned_start",
    "production_flow.work_order.quantity",
    "production_flow.quality_checkpoint.reference",
    "production_flow.quality_checkpoint.criteria[0]",
    "production_flow.quality_checkpoint.criteria[1]",
    "production_flow.quality_checkpoint.criteria[2]",
    "production_flow.delivery_note.reference",
    "production_flow.delivery_note.warehouse",
    "production_flow.delivery_note.quantity",
    "controls.roles[0]",
    "controls.roles[1]",
    "controls.roles[2]",
    "controls.roles[3]",
    "controls.roles[4]",
    "controls.posting_policy",
)


def test_the_shipped_seed_still_produces_this_report():
    """A golden-file regression, not a proof that the seed is right.

    The seed was edited until this passed, so what it demonstrates is that the
    seed and the engine still agree - not that either of them is correct. It is
    here to catch an accidental edit to either one.
    """
    result = validate()
    assert result.findings.errors == []
    assert result.findings.warnings == []
    assert result.findings.counts() == {"total": 11, "errors": 0, "warnings": 0, "infos": 11}
    assert result.exit_code() == 0
    assert result.ok is True


def test_corrected_seed_has_no_warnings_at_all():
    result = validate()
    assert [finding.rule for finding in result.findings.warnings] == []
    for rule in ("QTY-005", "CAP-004"):
        status = next(entry["status"] for entry in result.rule_status() if entry["rule"] == rule)
        assert status == "PASS", f"{rule} should pass on the corrected seed"


def test_corrected_seed_also_passes_strict_mode():
    from dataclasses import replace

    result = validate(replace(Config(), strict=True))
    assert result.ok is True
    assert result.exit_code() == 0


def test_business_facts_are_unchanged():
    before = flat(load(FIXTURE))
    after = flat(load(corrected_seed_path()))
    for path in PRESERVED_PATHS:
        assert path in before, f"{path} is missing from the original seed"
        assert path in after, f"{path} was dropped from the corrected seed"
        assert before[path] == after[path], f"{path} changed: {before[path]!r} -> {after[path]!r}"


def test_nothing_was_removed_and_only_documented_paths_changed():
    before = flat(load(FIXTURE))
    after = flat(load(corrected_seed_path()))
    assert sorted(set(before) - set(after)) == []
    assert set(after) - set(before) == EXPECTED_ADDED_PATHS
    assert {path for path in set(before) & set(after) if before[path] != after[path]} == CHANGED_PATHS


def test_corrected_plan_blocks_nothing():
    result = validate()
    counts = result.plan_status()
    assert counts["blocked"] == 0
    assert counts["warning"] == 0
    assert counts["ready"] == len(result.plan)
    references = {step.reference: step for step in result.plan}
    assert references["RT-POUCH-01"].depends_on == ("workstation:PRN-01", "workstation:CVR-02", "workstation:QC-01")
    assert references["PRN-01"].payload["minutes_per_day"] == 480


def test_corrected_work_order_fits_its_window():
    result = validate()
    capacity = result.context.capacity
    assert capacity.feasible is True
    assert capacity.working_days == 3
    assert capacity.available_minutes == 1440.0
    assert capacity.route_minutes == 1128.0
    assert capacity.available_minutes - capacity.route_minutes == 312.0


def test_corrected_quality_record_is_real_evidence():
    result = validate()
    evidence = qc_evidence(result.context)
    assert evidence.valid is True
    assert evidence.outcome == "PASS"
    assert evidence.problems == ()


def test_corrected_stock_covers_the_requirement():
    result = validate()
    rows = {row.item: row for row in result.context.shortages}
    assert rows["RM-FLM-030"].status == "COVERED"
    assert rows["RM-FLM-030"].on_hand == 1400.0
    assert rows["RM-FLM-030"].projected_balance == 824.0
    assert rows["RM-INK-BLK"].status == "COVERED"
    assert rows["RM-INK-BLK"].on_hand == 45.0
    assert round(rows["RM-INK-BLK"].projected_balance, 6) == 29.4


def test_reorder_levels_hold_one_orders_draw():
    """The property that matters: one order does not trip the trigger by itself.

    An earlier version asserted the headroom sat between 20 and 50 per cent, a band
    drawn around the numbers the seed had just been given. This asserts the reason
    the numbers were chosen instead.
    """
    result = validate()
    for requirement in result.context.requirements:
        item = result.context.items[requirement.item]
        assert item.reorder_level > requirement.gross, f"{item.code} reorder level is below one order's draw"
        assert item.on_hand - requirement.gross >= item.reorder_level, f"{item.code} stock would dip below its level"


def test_bottleneck_station_capacity_covers_its_load():
    result = validate()
    station = next(entry for entry in result.seed.workstations if entry.name == "CVR-02")
    load = result.context.capacity.by_workstation["CVR-02"]
    assert station.minutes_per_day == 600
    assert station.minutes_per_day > load
    assert load == 528.0


def test_corrected_chain_is_explicit_end_to_end():
    result = validate()
    seed = result.seed
    assert seed.commercial_flow.sales_order.quotation == seed.commercial_flow.quotation.reference
    assert seed.production_flow.material_request.sales_order == seed.commercial_flow.sales_order.reference
    assert seed.production_flow.work_order.material_request == seed.production_flow.material_request.reference
    assert seed.production_flow.quality_checkpoint.work_order == seed.production_flow.work_order.reference
    assert seed.production_flow.delivery_note.work_order == seed.production_flow.work_order.reference
    assert not [f for f in result.findings.warnings if f.rule == "REF-006"]


def test_corrected_seed_dates_still_sit_before_the_promise_date():
    seed = load_seed(corrected_seed_path())
    order = seed.commercial_flow.sales_order
    work = seed.production_flow.work_order
    note = seed.production_flow.delivery_note
    assert seed.commercial_flow.quotation.date.isoformat() == "2026-09-14"
    assert order.order_date.isoformat() == "2026-09-15"
    assert work.planned_start.isoformat() == "2026-09-21"
    assert work.planned_end.isoformat() == "2026-09-23"
    assert seed.production_flow.quality_checkpoint.checked_at.date().isoformat() == "2026-09-24"
    assert note.posting_date.isoformat() == "2026-09-25"
    assert order.delivery_date.isoformat() == "2026-09-28"
