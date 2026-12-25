"""Fault-injection benchmark: catalogue shape, determinism, accounting, report."""
from __future__ import annotations

import copy
import json

import pytest
from conftest import corrected_seed_path
from erp_validation.benchmark import (
    CATEGORIES,
    fault_catalogue,
    inject,
    render_benchmark,
    render_benchmark_markdown,
    run_benchmark,
)
from erp_validation.rules import RULES


@pytest.fixture(scope="module")
def seed_data():
    return json.loads(corrected_seed_path().read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def report(seed_data):
    return run_benchmark(seed_data)


def test_catalogue_is_one_hundred_faults_ten_per_category():
    catalogue = fault_catalogue()
    assert len(catalogue) == 100
    assert len({fault.id for fault in catalogue}) == 100
    for category in CATEGORIES:
        assert sum(1 for fault in catalogue if fault.category == category) == 10


def test_every_fault_maps_to_real_rules():
    known = {rule.id for rule in RULES}
    for fault in fault_catalogue():
        assert fault.expected_rules, fault.id
        assert set(fault.expected_rules) <= known, fault.id


def test_generator_is_deterministic(seed_data):
    first = [inject(seed_data, fault) for fault in fault_catalogue()]
    second = [inject(seed_data, fault) for fault in fault_catalogue()]
    assert first == second
    assert [fault.id for fault in fault_catalogue()] == [fault.id for fault in fault_catalogue()]


def test_injection_does_not_mutate_the_seed(seed_data):
    original = copy.deepcopy(seed_data)
    for fault in fault_catalogue():
        inject(seed_data, fault)
    assert seed_data == original


def test_each_variant_differs_from_the_seed(seed_data):
    for fault in fault_catalogue():
        assert inject(seed_data, fault) != seed_data, fault.id


def test_baseline_seed_is_clean(report):
    assert report["baseline"] == {"outcome": "missed", "error_findings": 0, "warning_findings": 0}


def test_runner_accounting_sums_to_one_hundred(report):
    summary = report["summary"]
    assert summary["injected"] == 100
    assert summary["caught"] + summary["missed"] == 100
    assert summary["caught_error"] + summary["caught_warning_only"] + summary["missed"] == 100
    assert len(report["results"]) == 100


def test_category_accounting_sums_to_the_total(report):
    by_category = report["by_category"]
    assert set(by_category) == set(CATEGORIES)
    for row in by_category.values():
        assert row["injected"] == 10
        assert row["caught"] + row["missed"] == 10
    assert sum(row["caught"] for row in by_category.values()) == report["summary"]["caught"]
    assert sum(row["missed"] for row in by_category.values()) == report["summary"]["missed"]


def test_catch_rates_are_the_measured_ones(report):
    # Pinned so a rule change that alters detection is a deliberate, reviewed
    # change to the published number, not a silent drift.
    summary = report["summary"]
    assert summary["caught_error"] == 73
    assert summary["caught_warning_only"] == 15
    assert summary["missed"] == 12
    assert summary["catch_rate"] == 0.88
    assert summary["error_catch_rate"] == 0.73


def test_every_miss_carries_an_honest_analysis(report):
    misses = [row for row in report["results"] if row["outcome"] == "missed"]
    assert misses
    for row in misses:
        assert row["miss_analysis"], row["id"]
        assert row["rules_fired"] == []


def test_caught_variants_carry_explanation_and_fix(report):
    caught = [row for row in report["results"] if row["outcome"] in ("caught_error", "caught_warning")]
    assert caught
    for row in caught:
        assert row["explanation_present"], row["id"]
        assert row["suggested_fix_present"], row["id"]
        assert row["rules_fired"], row["id"]


def test_parse_errors_are_recorded_separately(report):
    parse_errors = [row for row in report["results"] if row["outcome"] == "parse_error"]
    assert len(parse_errors) == 3
    for row in parse_errors:
        assert row["caught"] is True
        assert "schema layer refused" in row["detail"]


def test_expected_rule_fired_for_every_error_catch(report):
    for row in report["results"]:
        if row["outcome"] == "caught_error":
            assert row["expected_rule_fired"], row["id"]


def test_markdown_report_contains_table_misses_and_limitations(report):
    markdown = render_benchmark_markdown(report)
    assert "| **Total** | **100** | **73** | **15** | **12** | **88.0%** |" in markdown
    assert "## Misses, and why" in markdown
    assert "## Limitations" in markdown
    for category in CATEGORIES:
        assert category in markdown
    for row in report["results"]:
        assert row["id"] in markdown


def test_text_report_summarises_the_run(report):
    text = render_benchmark(report)
    assert "Catch rate 88.0%" in text
    assert "12 missed" in text
