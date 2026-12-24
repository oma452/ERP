"""Material requirement, the demand chain and the shortage report."""
from __future__ import annotations

import copy

from conftest import errors_for, run, warnings_for
from erp_validation.calendar import double_shift
from erp_validation.context import Config


def test_gross_requirement_follows_the_order_quantity(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    rows = {row.item: row for row in result.context.requirements}
    assert result.context.batches == 12
    assert rows["RM-FLM-030"].gross == 576.0
    assert round(rows["RM-INK-BLK"].gross, 6) == 15.6
    assert rows["RM-FLM-030"].uom == "KG"


def test_partial_batch_rounds_up(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    for document in (
        data["commercial_flow"]["quotation"],
        data["commercial_flow"]["sales_order"],
        data["production_flow"]["material_request"],
        data["production_flow"]["work_order"],
        data["production_flow"]["delivery_note"],
    ):
        document["quantity"] = 11500
    result = run(data, Config(calendar=double_shift()), tmp_path)
    rows = {row.item: row for row in result.context.requirements}
    assert result.context.batches == 12
    assert rows["RM-FLM-030"].gross == 576.0
    assert any("rounds up" in finding.message for finding in result.findings.infos)


def test_scrap_allowance_increases_the_requirement(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    result = run(data, Config(calendar=double_shift(), scrap_percent=0.05), tmp_path)
    rows = {row.item: row for row in result.context.requirements}
    assert round(rows["RM-FLM-030"].gross, 4) == round(576.0 * 1.05, 4)
    assert round(rows["RM-INK-BLK"].gross, 4) == round(15.6 * 1.05, 4)


def test_quantity_disagreement_in_the_chain_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["material_request"]["quantity"] = 10000
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QTY-003")
    assert [finding.subject for finding in findings] == ["MR-DEMO-2609-01"]
    assert "12,000" in findings[0].message


def test_negative_quantity_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["delivery_note"]["quantity"] = -12000
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert errors_for(result, "QTY-003")


def test_material_request_short_of_the_order_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    for document in (
        data["commercial_flow"]["quotation"],
        data["commercial_flow"]["sales_order"],
        data["production_flow"]["material_request"],
        data["production_flow"]["work_order"],
        data["production_flow"]["delivery_note"],
    ):
        document["quantity"] = 12000
    data["production_flow"]["material_request"]["quantity"] = 11000
    result = run(data, Config(calendar=double_shift(), quantity_tolerance=1500), tmp_path)
    findings = errors_for(result, "QTY-004")
    assert findings and "covers 11,000 units" in findings[0].message


def test_material_request_purpose_must_be_manufacture(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["material_request"]["purpose"] = "Purchase"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QTY-004")
    assert findings and "Manufacture" in findings[0].message


def test_zero_based_bom_is_rejected(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["bom"]["quantity"] = 0
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert errors_for(result, "QTY-001")
    assert errors_for(result, "QTY-002")


def test_zero_component_quantity_is_rejected(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["bom"]["materials"][0]["quantity"] = 0
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QTY-001")
    assert [finding.subject for finding in findings] == ["RM-FLM-030"]


def test_duplicate_bom_line_is_rejected(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["bom"]["materials"].append({"item": "RM-FLM-030", "quantity": 2.0})
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any("two BOM lines" in finding.message for finding in errors_for(result, "QTY-001"))


def test_missing_stock_is_reported_as_unknown_not_zero(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    rows = {row.item: row for row in result.context.shortages}
    assert rows["RM-FLM-030"].status == "UNKNOWN"
    assert rows["RM-FLM-030"].on_hand is None
    assert rows["RM-FLM-030"].required == 576.0
    assert rows["RM-FLM-030"].reorder_level == 180
    assert not errors_for(result, "QTY-005")
    assert any("no opening stock" in finding.message for finding in warnings_for(result, "QTY-005"))


def test_zero_stock_assumption_turns_the_requirement_into_a_shortage(raw_data, tmp_path):
    result = run(raw_data, Config(assume_zero_stock=True), tmp_path)
    rows = {row.item: row for row in result.context.shortages}
    assert rows["RM-FLM-030"].status == "SHORT"
    assert rows["RM-FLM-030"].projected_balance == -576.0
    assert len(errors_for(result, "QTY-005")) == 2


def test_stock_that_covers_the_requirement_is_reported_as_covered(baseline_data, tmp_path):
    result = run(baseline_data, Config(calendar=double_shift()), tmp_path)
    rows = {row.item: row for row in result.context.shortages}
    assert rows["RM-FLM-030"].status == "COVERED"
    assert rows["RM-FLM-030"].projected_balance == 1424.0
    assert not errors_for(result, "QTY-005")


def test_balance_below_the_reorder_level_is_flagged(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    for item in data["items"]:
        if item["code"] == "RM-FLM-030":
            item["on_hand"] = 700.0
            item["reorder_level"] = 180
    result = run(data, Config(calendar=double_shift()), tmp_path)
    rows = {row.item: row for row in result.context.shortages}
    assert rows["RM-FLM-030"].status == "BELOW_REORDER"
    assert rows["RM-FLM-030"].projected_balance == 124.0
    assert any("falls below the reorder level" in finding.message for finding in warnings_for(result, "QTY-005"))


def test_delivery_note_cannot_exceed_production(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["work_order"]["quantity"] = 9000
    result = run(data, Config(calendar=double_shift(), quantity_tolerance=3000), tmp_path)
    findings = errors_for(result, "QTY-006")
    assert findings and "only produced" in findings[0].message


def test_delivery_note_cannot_exceed_units_that_passed_inspection(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["rejected_quantity"] = 500
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QTY-006")
    assert findings and "rejected" in findings[0].message
