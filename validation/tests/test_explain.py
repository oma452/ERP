"""Explainable findings: why a rule failed and the smallest fix that passes."""
from __future__ import annotations

import copy

from conftest import baseline, corrected_seed_path, run, seed_path
from erp_validation.engine import load_seed, run_rules
from erp_validation.report import render


def _finding(result, rule, severity=None):
    matches = [f for f in result.findings if f.rule == rule and (severity is None or f.severity == severity)]
    assert matches, f"no {rule} finding in {[(f.rule, f.severity) for f in result.findings]}"
    return matches[0]


def test_every_finding_on_the_original_seed_is_explained():
    result = run_rules(load_seed(seed_path()))
    assert result.findings.errors
    for finding in result.findings:
        assert finding.explanation, finding
        assert finding.suggested_fix, finding
        payload = finding.as_dict()
        assert payload["explanation"] == finding.explanation
        assert payload["suggested_fix"] == finding.suggested_fix


def test_clean_seed_info_findings_need_no_action():
    result = run_rules(load_seed(corrected_seed_path()))
    assert result.ok
    for finding in result.findings:
        assert finding.explanation
        assert finding.suggested_fix == "No action needed."


def test_referential_fix_names_the_missing_workstation():
    result = run_rules(load_seed(seed_path()))
    finding = _finding(result, "REF-003", "ERROR")
    assert finding.subject in finding.suggested_fix
    assert "minutes_per_day" in finding.suggested_fix
    assert "workstation master" in finding.explanation


def test_qc_evidence_fix_lists_the_evidence_to_record():
    result = run_rules(load_seed(seed_path()))
    finding = _finding(result, "QC-002", "ERROR")
    assert "illustrative" in finding.explanation
    for phrase in ("outcome", "inspector", "checked_at", "measurement per criterion"):
        assert phrase in finding.suggested_fix
    gate = _finding(result, "QC-003", "ERROR")
    assert "QC-002" in gate.suggested_fix


def test_chain_fix_names_the_expected_reference():
    data = baseline()
    del data["commercial_flow"]["sales_order"]["quotation"]
    result = run(data)
    finding = _finding(result, "REF-006", "WARN")
    assert "QTN-DEMO-2609-01" in finding.suggested_fix
    assert "SO-DEMO-2609-01" in finding.explanation


def test_missing_item_fix_offers_master_or_correction():
    data = baseline()
    data["bom"]["materials"][0]["item"] = "RM-UNKNOWN"
    result = run(data)
    finding = _finding(result, "REF-001", "ERROR")
    assert "RM-UNKNOWN" in finding.suggested_fix
    assert "item master" in finding.explanation


def test_shortage_fix_is_the_smallest_stock_addition(tmp_path):
    data = baseline()
    for item in data["items"]:
        if item["code"] == "RM-FLM-030":
            item["on_hand"] = 500.0  # requirement is 576 kg: short by 76
    result = run(data, tmp_path=tmp_path)
    finding = _finding(result, "QTY-005", "ERROR")
    assert "576" in finding.explanation
    assert "500" in finding.explanation
    assert "76" in finding.suggested_fix


def test_below_reorder_fix_closes_the_gap_to_the_level(tmp_path):
    data = baseline()
    for item in data["items"]:
        if item["code"] == "RM-FLM-030":
            item["on_hand"] = 1200.0  # 1200 - 576 = 624, reorder level 700: gap 76
            item["reorder_level"] = 700
    result = run(data, tmp_path=tmp_path)
    warnings = [f for f in result.findings.warnings if f.rule == "QTY-005" and f.subject == "RM-FLM-030"]
    assert warnings
    assert any("76" in f.suggested_fix for f in warnings)


def test_reorder_below_one_order_draw_fix_raises_the_level(tmp_path):
    data = baseline()
    for item in data["items"]:
        if item["code"] == "RM-FLM-030":
            item["reorder_level"] = 180  # one order draws 576 kg
    result = run(data, tmp_path=tmp_path)
    warnings = [f for f in result.findings.warnings if f.rule == "QTY-005"]
    assert any("576" in f.suggested_fix and "180" in f.explanation for f in warnings)


def test_capacity_fix_extends_the_window_by_working_days(tmp_path):
    data = baseline()
    for station in data["workstations"]:
        station["minutes_per_day"] = 200
    data["production_flow"]["work_order"]["planned_end"] = "2026-09-22"
    result = run(data, tmp_path=tmp_path)
    finding = _finding(result, "CAP-003", "ERROR")
    assert "CVR-02" in finding.explanation
    assert "planned_end" in finding.suggested_fix
    assert "working day" in finding.suggested_fix


def test_delivery_excess_fix_reduces_the_note(tmp_path):
    data = baseline()
    data["production_flow"]["delivery_note"]["quantity"] = 13000
    result = run(data, tmp_path=tmp_path)
    finding = _finding(result, "QTY-006", "ERROR")
    assert "13,000" in finding.explanation
    assert "12,000" in finding.suggested_fix


def test_generic_rule_still_gets_an_explanation(tmp_path):
    data = baseline()
    data["classification"] = "REAL DATA"
    result = run(data, tmp_path=tmp_path)
    finding = _finding(result, "SEED-001", "ERROR")
    assert "synthetic" in finding.explanation
    assert finding.suggested_fix


def test_report_shows_why_and_fix_lines():
    result = run_rules(load_seed(seed_path()))
    text = render(result)
    assert "Why:" in text
    assert "Fix:" in text
    assert "Add workstation 'PRN-01'" in text


def test_explanations_do_not_change_verdicts():
    original = run_rules(load_seed(seed_path()))
    corrected = run_rules(load_seed(corrected_seed_path()))
    assert len(original.findings.errors) == 5
    assert corrected.ok
    assert copy.deepcopy(original.findings.counts())["errors"] == 5
