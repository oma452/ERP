"""Regression tests for the 2026-12-25 adversarial audit findings.

The audit fuzzed the seed (every leaf x bad values) and found tracebacks on
non-finite/huge numbers, absurd values validating clean, and duplicate master
records passing silently. Each test here pins one of those holes shut.
"""
from __future__ import annotations

import copy
import json

import pytest
from conftest import REPO_FIXTURE
from erp_validation.cli import main
from erp_validation.engine import run_rules
from erp_validation.models import Seed, SeedError
from erp_validation.report import render
from erp_validation.simulation import SimulationParams


def corrected() -> dict:
    return json.loads(REPO_FIXTURE.read_text(encoding="utf-8"))


def validate(data: dict):
    return run_rules(Seed.parse(data))


def errors_for(result, rule: str):
    return [f for f in result.findings.errors if f.rule == rule]


# -- non-finite and absurd magnitudes: clean schema errors, never tracebacks --


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan"), 1e308, 10**30])
@pytest.mark.parametrize(
    "path",
    [
        ("commercial_flow", "sales_order", "quantity"),
        ("routing", "operations", 0, "minutes_per_1000"),
        ("routing", "operations", 0, "sequence"),
        ("production_flow", "quality_checkpoint", "measurements", 0, "value"),
        ("production_flow", "delivery_note", "quantity"),
        ("items", 0, "on_hand"),
    ],
)
def test_non_finite_or_huge_seed_values_are_schema_errors(path, bad):
    data = corrected()
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = bad
    with pytest.raises(SeedError):
        Seed.parse(data)


def test_tiny_declared_capacity_does_not_crash_the_report():
    """minutes_per_day 1e-300 used to overflow the suggested-end-date walk."""
    data = corrected()
    data["workstations"][0]["minutes_per_day"] = 1e-300
    result = validate(data)
    assert not result.ok
    render(result)  # must not raise
    json.dumps(result.to_dict())


def test_cli_rejects_non_finite_seed_without_traceback(tmp_path, capsys):
    data = corrected()
    data["commercial_flow"]["sales_order"]["quantity"] = float("inf")
    seed_file = tmp_path / "seed.json"
    seed_file.write_text(json.dumps(data), encoding="utf-8")
    assert main(["--seed", str(seed_file)]) == 2
    assert "finite" in capsys.readouterr().err


# -- absurd values that used to validate clean --------------------------------


@pytest.mark.parametrize("rate", [0, -6.2])
def test_non_positive_quotation_rate_is_an_error(rate):
    data = corrected()
    data["commercial_flow"]["quotation"]["rate"] = rate
    assert errors_for(validate(data), "COST-001")


@pytest.mark.parametrize("rate", [0, -1])
def test_non_positive_standard_rate_is_an_error(rate):
    data = corrected()
    pouch = next(item for item in data["items"] if item["code"] == "FG-POUCH-500")
    pouch["standard_rate"] = rate
    assert errors_for(validate(data), "COST-001")


def test_negative_rejected_quantity_is_an_error():
    data = corrected()
    data["production_flow"]["quality_checkpoint"]["rejected_quantity"] = -5
    assert errors_for(validate(data), "QTY-006")


def test_negative_finished_goods_stock_is_an_error():
    data = corrected()
    pouch = next(item for item in data["items"] if item["code"] == "FG-POUCH-500")
    pouch["on_hand"] = -10
    assert errors_for(validate(data), "QTY-005")


def test_negative_reorder_level_is_an_error():
    data = corrected()
    data["items"][0]["reorder_level"] = -1
    assert errors_for(validate(data), "QTY-005")


def test_negative_routing_sequence_is_an_error():
    data = corrected()
    data["routing"]["operations"][0]["sequence"] = -1
    assert errors_for(validate(data), "CAP-001")


# -- duplicate master records ---------------------------------------------------


def test_duplicate_item_code_is_an_error():
    data = corrected()
    data["items"] = data["items"] * 50
    assert errors_for(validate(data), "REF-001")


def test_duplicate_warehouse_is_an_error():
    data = corrected()
    data["warehouses"].append({"name": "FG - SHD", "type": "Finished Goods"})
    assert errors_for(validate(data), "REF-002")


def test_duplicate_workstation_is_an_error():
    data = corrected()
    data["workstations"].append(copy.deepcopy(data["workstations"][0]))
    assert errors_for(validate(data), "REF-003")


# -- unknown fields warn instead of vanishing -----------------------------------


def test_unknown_fields_warn():
    data = corrected()
    data["surprise"] = 1
    data["items"][0]["reorder_levl"] = 5
    result = validate(data)
    warnings = [f for f in result.findings.warnings if f.rule == "SEED-002"]
    assert warnings
    assert "surprise" in warnings[0].message
    assert "items[].reorder_levl" in warnings[0].message


def test_corrected_seed_has_no_unknown_fields():
    assert Seed.parse(corrected()).unknown_fields == ()


# -- simulation parameters and CLI calendar flags -------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"demand_multiplier": float("inf")},
        {"demand_multiplier": float("nan")},
        {"reorder_levels": {"RM-FLM-030": float("inf")}},
        {"unit_costs": {"RM-FLM-030": float("nan")}},
        {"opening_stock": {"RM-FLM-030": float("-inf")}},
    ],
)
def test_simulation_params_reject_non_finite(kwargs):
    with pytest.raises(ValueError, match="finite"):
        SimulationParams(**kwargs)


@pytest.mark.parametrize("argv", [["--efficiency", "0"], ["--hours-per-shift", "0"],
                                  ["--efficiency", "inf"], ["--shifts", "0"]])
def test_cli_bad_calendar_flags_fail_cleanly(argv, capsys):
    assert main(argv) == 2
    assert capsys.readouterr().err.startswith("FAIL:")



# -- re-audit: CLI numeric flags bounded in every mode, QC negative reading --


@pytest.mark.parametrize(
    "argv",
    [
        ["--scrap", "inf"],
        ["--scrap", "nan"],
        ["--scrap", "1e308"],
        ["--scrap", "-0.1"],
        ["--scrap", "1"],
        ["--tolerance", "inf"],
        ["--tolerance", "nan"],
        ["--tolerance", "1e308"],
        ["--tolerance", "-1"],
        ["--hours-per-shift", "1e308"],
        ["--hours-per-shift", "25"],
        ["--hours-per-shift", "inf"],
        ["--shifts", "5"],
        ["--shifts", "3", "--hours-per-shift", "12"],
        ["--efficiency", "1e308"],
        ["--days", "0"],
        ["--days", "366"],
        ["--days", "-1"],
        ["--lead-time-days", "61"],
        ["--lead-time-days", "-1"],
        ["--demand-multiplier", "inf"],
        ["--demand-multiplier", "nan"],
        ["--demand-multiplier", "1e308"],
        ["--forecast", "--scrap", "inf"],
        ["--simulate", "--tolerance", "inf"],
        ["--benchmark", "--hours-per-shift", "1e308"],
    ],
)
def test_cli_absurd_numeric_flags_fail_cleanly(argv, capsys):
    """Every numeric flag, alone or in a mode: clean FAIL exit 2, no traceback."""
    assert main(argv) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("FAIL:")
    assert "Traceback" not in captured.err


def test_cli_reasonable_numeric_flags_still_run(capsys):
    assert main(["--scrap", "0.03", "--tolerance", "0.5", "--shifts", "2",
                 "--hours-per-shift", "7.5", "--efficiency", "0.85"]) == 0
    capsys.readouterr()


def test_negative_qc_measurement_is_not_evidence():
    """Print registration -1 mm against a <= 0.5 limit used to pass clean."""
    data = corrected()
    data["production_flow"]["quality_checkpoint"]["measurements"][1]["value"] = -1
    result = validate(data)
    assert not result.ok
    qc_errors = errors_for(result, "QC-002")
    assert qc_errors
    assert any("negative" in finding.message for finding in qc_errors)


def test_zero_qc_measurement_still_passes():
    data = corrected()
    data["production_flow"]["quality_checkpoint"]["measurements"][1]["value"] = 0
    result = validate(data)
    assert errors_for(result, "QC-002") == []


def test_simulation_params_reject_absurd_dict_values():
    with pytest.raises(ValueError, match="1e12"):
        SimulationParams(reorder_levels={"RM-FLM-030": 1e308})
    with pytest.raises(ValueError, match="1e12"):
        SimulationParams(unit_costs={"RM-FLM-030": 1e13})
