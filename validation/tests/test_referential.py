"""Referential integrity, including the demand chain."""
from __future__ import annotations

import copy

from conftest import errors_for, run, warnings_for
from erp_validation.calendar import double_shift
from erp_validation.context import Config


def test_repository_seed_has_no_workstation_master(raw_data):
    result = run(raw_data, Config())
    findings = errors_for(result, "REF-003")
    assert {finding.subject for finding in findings} == {"PRN-01", "CVR-02", "QC-01"}
    assert all("declares no workstation master" in finding.message for finding in findings)


def test_unknown_workstation_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["workstations"] = [station for station in data["workstations"] if station["name"] != "CVR-02"]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "REF-003")
    assert len(findings) == 1
    assert findings[0].subject == "CVR-02"
    assert "not declared" in findings[0].message


def test_unknown_item_in_bom_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["bom"]["materials"][1]["item"] = "RM-INK-BLK-V2"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "REF-001")
    assert [finding.subject for finding in findings] == ["RM-INK-BLK-V2"]
    assert "bom.materials[1].item" in findings[0].message


def test_quotation_for_unknown_item_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["commercial_flow"]["quotation"]["item"] = "FG-POUCH-750"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert [finding.subject for finding in errors_for(result, "REF-001")] == ["FG-POUCH-750"]


def test_unknown_dispatch_warehouse_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["delivery_note"]["warehouse"] = "FG - CAI"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "REF-002")
    assert [finding.subject for finding in findings] == ["FG - CAI"]
    assert "not declared" in findings[0].message


def test_dispatch_from_a_raw_material_store_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["delivery_note"]["warehouse"] = "RAW - SHD"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "REF-002")
    assert findings and "Finished Goods" in findings[0].message


def test_broken_chain_link_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["work_order"]["material_request"] = "MR-DEMO-2608-99"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "REF-006")
    assert any("MR-DEMO-2608-99" in finding.message for finding in findings)


def test_chain_without_links_warns_but_keeps_the_chain(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    warnings = warnings_for(result, "REF-006")
    assert len(warnings) == 5
    assert not errors_for(result, "REF-006")


def test_chain_without_links_fails_when_positional_links_are_refused(raw_data, tmp_path):
    result = run(raw_data, Config(allow_positional_links=False), tmp_path)
    findings = errors_for(result, "REF-006")
    assert len(findings) == 5
    assert result.exit_code() == 1


def test_duplicate_document_reference_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["delivery_note"]["reference"] = "WO-DEMO-2609-01"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "SEED-003")
    assert findings and "reuses the reference" in findings[0].message


def test_work_order_pointing_at_a_missing_routing_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["work_order"]["routing"] = "RT-POUCH-99"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert [finding.subject for finding in errors_for(result, "REF-004")] == ["WO-DEMO-2609-01"]


def test_missing_customer_reference_warns(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    assert len(warnings_for(result, "REF-007")) == 2


def test_warehouse_with_unknown_type_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["warehouses"][1]["type"] = "Staging"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "REF-002")
    assert any("Staging" in finding.message for finding in findings)


def test_repaired_baseline_passes_every_rule(baseline_data, tmp_path):
    result = run(baseline_data, Config(calendar=double_shift()), tmp_path)
    assert result.findings.errors == []
    assert result.findings.warnings == []
    assert result.ok is True
    assert result.exit_code() == 0


def test_the_chain_must_sell_the_item_the_bom_builds(baseline_data, tmp_path):
    """The film exists, so REF-001 is happy; the chain still sells the wrong thing."""
    data = copy.deepcopy(baseline_data)
    data["commercial_flow"]["quotation"]["item"] = "RM-FLM-030"
    data["commercial_flow"]["sales_order"]["item"] = "RM-FLM-030"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "REF-008")
    assert {finding.subject for finding in findings} == {"QTN-DEMO-2609-01", "SO-DEMO-2609-01"}
    assert "builds 'FG-POUCH-500'" in findings[0].message
    assert not errors_for(result, "REF-001")


def test_a_chain_that_sells_what_it_builds_is_quiet(baseline_data, tmp_path):
    result = run(baseline_data, Config(calendar=double_shift()), tmp_path)
    assert not errors_for(result, "REF-008")
