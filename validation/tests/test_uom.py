"""Unit of measure: finished goods in counts, components in kilograms."""
from __future__ import annotations

import copy

import pytest
from conftest import errors_for, run, warnings_for
from erp_validation.calendar import double_shift
from erp_validation.context import Config
from erp_validation.units import DeclaredConversion, UnitError, convert, family


def test_same_family_conversion():
    assert convert(1, "KG", "G") == 1000
    assert convert(48, "KG", "G") == 48000
    assert convert(24, "DOZEN", "Nos") == 288


def test_cross_family_conversion_is_refused():
    with pytest.raises(UnitError) as excinfo:
        convert(1, "KG", "Nos")
    assert "different families" in str(excinfo.value)


def test_unknown_unit_is_refused():
    with pytest.raises(UnitError):
        family("Furlong")


def test_declared_conversion_gives_a_per_unit_factor():
    conversion = DeclaredConversion("Nos", "KG", 1000, 48.0)
    assert conversion.per_finished_unit() == 0.048
    assert conversion.cross_family is True


def test_declared_conversion_needs_a_positive_base():
    with pytest.raises(UnitError):
        DeclaredConversion("Nos", "KG", 0, 48.0).per_finished_unit()


def test_repository_bom_states_a_cross_family_conversion(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    infos = {finding.subject: finding.message for finding in result.findings.infos if finding.rule == "UOM-003"}
    assert "0.048 KG per 1 NOS" in infos["RM-FLM-030"]
    assert "0.0013 KG per 1 NOS" in infos["RM-INK-BLK"]


def test_unknown_item_unit_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["items"][0]["uom"] = "Kgs"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "UOM-001")
    assert [finding.subject for finding in findings] == ["RM-FLM-030"]
    assert "unknown unit" in findings[0].message


def test_bom_base_unit_must_match_the_finished_good(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["bom"]["uom"] = "KG"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "UOM-002")
    assert findings and "wrong factor" in findings[0].message


def test_missing_bom_unit_is_an_assumption_not_a_failure(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    findings = warnings_for(result, "UOM-002")
    assert findings and "assumed NOS" in findings[0].message
    assert not errors_for(result, "UOM-002")


def test_order_stated_in_a_different_unit_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["commercial_flow"]["sales_order"]["uom"] = "KG"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "UOM-004")
    assert [finding.subject for finding in findings] == ["SO-DEMO-2609-01"]
    assert "stocked in NOS" in findings[0].message


def test_missing_order_units_are_reported_as_assumptions(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    findings = warnings_for(result, "UOM-004")
    assert findings and "no unit is stated" in findings[0].message


def test_finished_good_group_is_flagged_when_wrong(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    for item in data["items"]:
        if item["code"] == "FG-POUCH-500":
            item["group"] = "Raw Material"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any("grouped as 'Raw Material'" in finding.message for finding in warnings_for(result, "UOM-002"))
