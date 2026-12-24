"""The quality gate: measured evidence, and no dispatch before it passes."""
from __future__ import annotations

import copy

from conftest import errors_for, run, warnings_for
from erp_validation.calendar import double_shift
from erp_validation.context import Config


def test_repository_checkpoint_is_a_hardcoded_pass(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    findings = errors_for(result, "QC-002")
    assert len(findings) == 1
    message = findings[0].message
    assert "PASS — illustrative" in message
    assert "placeholder" in message
    assert "no measurement" in message
    assert "no inspector" in message
    assert "no inspection timestamp" in message


def test_repository_dispatch_is_blocked_by_the_failed_gate(raw_data, tmp_path):
    result = run(raw_data, Config(), tmp_path)
    findings = errors_for(result, "QC-003")
    assert len(findings) == 1
    assert findings[0].subject == "DN-DEMO-2609-01"
    assert "Dispatch is blocked" in findings[0].message


def test_valid_evidence_releases_the_gate(baseline_data, tmp_path):
    result = run(baseline_data, Config(calendar=double_shift()), tmp_path)
    assert not errors_for(result, "QC-002")
    assert not errors_for(result, "QC-003")


def test_missing_measurements_are_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["measurements"] = []
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any("no measurement" in finding.message for finding in errors_for(result, "QC-002"))


def test_one_unmeasured_criterion_is_named(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["measurements"] = data["production_flow"]["quality_checkpoint"][
        "measurements"
    ][:2]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QC-002")
    assert findings and "net count" in findings[0].message


def test_missing_inspector_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["inspector"] = ""
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any("no inspector" in finding.message for finding in errors_for(result, "QC-002"))


def test_inspector_must_hold_a_declared_role(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["inspector"] = "Sales Coordinator"
    data["controls"]["roles"] = ["Sales Coordinator", "Production Planner", "Warehouse Controller"]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QC-002")
    assert findings and "not an inspection role" in findings[0].message


def test_outcome_must_be_pass_or_fail(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["outcome"] = "OK"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any("neither PASS nor FAIL" in finding.message for finding in errors_for(result, "QC-002"))


def test_failed_inspection_blocks_dispatch(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["outcome"] = "FAIL"
    data["production_flow"]["quality_checkpoint"]["rejected_quantity"] = 12000
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QC-003")
    assert findings and "after a failed inspection" in findings[0].message


def test_dispatch_dated_before_the_inspection_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["delivery_note"]["posting_date"] = "2026-09-22"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QC-003")
    assert findings and "precedes the quality gate" in findings[0].message


def test_dispatch_without_a_posting_date_warns(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    del data["production_flow"]["delivery_note"]["posting_date"]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert warnings_for(result, "QC-003")


def test_route_without_an_inspection_step_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["routing"]["operations"] = [
        operation for operation in data["routing"]["operations"] if operation["operation"] != "Final QC"
    ]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QC-001")
    assert findings and "no inspection operation" in findings[0].message


def test_duplicate_inspection_criteria_are_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["criteria"] = ["seal integrity", "Seal Integrity", "net count"]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any("listed twice" in finding.message for finding in errors_for(result, "QC-001"))


def test_measurements_are_checked_against_their_limits(baseline_data, tmp_path):
    """A PASS whose readings contradict their own limits is a claim, not evidence.

    The seed below is internally contradictory on purpose: every reading breaks
    the limit written next to it, and the outcome still says PASS.
    """
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["measurements"] = [
        {"criterion": "seal integrity", "value": 1.0, "unit": "N/15mm", "limit": ">= 8"},
        {"criterion": "print registration", "value": 4.2, "unit": "mm", "limit": "<= 0.5"},
        {"criterion": "net count", "value": 9000, "unit": "Nos", "limit": "= 12000"},
    ]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "QC-002")
    assert findings
    message = findings[0].message
    assert "violates its own limit >= 8" in message
    assert "violates its own limit <= 0.5" in message
    assert "violates its own limit = 12000" in message
    # the same evidence blocks the dispatch the pass would have released
    assert errors_for(result, "QC-003")


def test_a_limit_the_engine_cannot_read_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["quality_checkpoint"]["measurements"][0]["limit"] = "between 8 and 12"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any(
        "is not a comparison this engine can read" in finding.message for finding in errors_for(result, "QC-002")
    )


def test_a_measurement_without_a_limit_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    del data["production_flow"]["quality_checkpoint"]["measurements"][1]["limit"]
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any(
        "states no acceptance limit" in finding.message for finding in errors_for(result, "QC-002")
    )
