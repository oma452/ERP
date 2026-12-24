"""Forecasting: seed-derived demand, two methods, held-out backtest, reorder."""
from __future__ import annotations

import math

import pytest
from conftest import corrected_seed_path
from erp_validation.engine import load_seed
from erp_validation.forecasting import (
    ForecastParams,
    demand_profile,
    forecast_report,
    holt_forecast,
    moving_average_forecast,
    render_forecast,
    working_day_series,
)


@pytest.fixture()
def seed():
    return load_seed(corrected_seed_path())


def test_demand_rate_is_derived_from_the_seed(seed):
    materials, derivation = demand_profile(seed)
    by_item = {material.item: material for material in materials}
    # 12,000 units over 3 working days = 4,000/day; film 48 kg and ink 1.3 kg per 1,000
    assert derivation["finished_units_per_working_day"] == 4000
    assert by_item["RM-FLM-030"].base_daily_demand == pytest.approx(192.0)
    assert by_item["RM-INK-BLK"].base_daily_demand == pytest.approx(5.2)
    assert by_item["RM-FLM-030"].current_reorder_level == 750


def test_history_is_deterministic_and_working_days_only(seed):
    materials, _ = demand_profile(seed)
    params = ForecastParams()
    first = working_day_series(seed, materials[0], params)
    second = working_day_series(seed, materials[0], params)
    assert first == second
    assert len(first) == params.history_days
    assert all(day.weekday() < 5 for day, _value in first)
    assert all(value > 0 for _day, value in first)


def test_moving_average_is_the_tail_mean():
    assert moving_average_forecast([1.0, 2.0, 3.0, 4.0], 3, window=2) == [3.5, 3.5, 3.5]
    with pytest.raises(ValueError):
        moving_average_forecast([], 1)


def test_holt_tracks_a_linear_trend_better_than_the_baseline():
    series = [float(value) for value in range(1, 41)]
    actual = [41.0, 42.0, 43.0, 44.0, 45.0]
    holt = holt_forecast(series, 5)
    baseline = moving_average_forecast(series, 5, window=14)
    holt_mae = sum(abs(a - p) for a, p in zip(actual, holt, strict=True)) / len(actual)
    baseline_mae = sum(abs(a - p) for a, p in zip(actual, baseline, strict=True)) / len(actual)
    assert holt_mae < baseline_mae
    assert holt_mae < 1.0
    with pytest.raises(ValueError):
        holt_forecast([], 1)


def test_backtest_reports_mae_for_both_methods(seed):
    report = forecast_report(seed)
    assert {entry["item"] for entry in report["materials"]} == {"RM-FLM-030", "RM-INK-BLK"}
    for entry in report["materials"]:
        methods = entry["backtest"]["methods"]
        assert set(methods) == {"moving_average", "holt"}
        for scores in methods.values():
            assert scores["mae"] > 0
            assert scores["rmse"] >= scores["mae"]
        best = entry["backtest"]["best_method"]
        assert methods[best]["mae"] == min(scores["mae"] for scores in methods.values())
        assert len(entry["forecast"]["daily"]) == report["parameters"]["horizon_days"]


def test_recommended_reorder_level_arithmetic(seed):
    params = ForecastParams(lead_time_days=5, service_z=1.65)
    report = forecast_report(seed, params)
    for entry in report["materials"]:
        reorder = entry["reorder"]
        mean_daily = entry["forecast"]["mean_daily_demand"]
        rmse = entry["backtest"]["methods"][entry["backtest"]["best_method"]]["rmse"]
        expected_safety = 1.65 * rmse * math.sqrt(5)
        assert reorder["safety_stock"] == pytest.approx(expected_safety)
        assert reorder["recommended_level"] == pytest.approx(mean_daily * 5 + expected_safety)
        assert reorder["current_coverage_days"] == pytest.approx(
            reorder["current_level"] / mean_daily
        )
        assert reorder["difference"] == pytest.approx(
            reorder["recommended_level"] - reorder["current_level"]
        )


def test_longer_lead_time_raises_the_recommendation(seed):
    short = forecast_report(seed, ForecastParams(lead_time_days=2))
    long = forecast_report(seed, ForecastParams(lead_time_days=10))
    for short_entry, long_entry in zip(short["materials"], long["materials"], strict=True):
        assert (
            long_entry["reorder"]["recommended_level"]
            > short_entry["reorder"]["recommended_level"]
        )


def test_assumptions_state_the_modelled_history_plainly(seed):
    report = forecast_report(seed)
    joined = " ".join(report["assumptions"])
    assert "not a demand history" in joined
    assert "modelled" in joined


def test_invalid_parameters_are_rejected():
    with pytest.raises(ValueError):
        ForecastParams(history_days=10)
    with pytest.raises(ValueError):
        ForecastParams(holdout_days=60)
    with pytest.raises(ValueError):
        ForecastParams(lead_time_days=61)
    with pytest.raises(ValueError):
        ForecastParams(ma_window=100)


def test_render_names_methods_and_levels(seed):
    text = render_forecast(forecast_report(seed))
    assert "moving_average" in text
    assert "holt" in text
    assert "MAE" in text
    assert "RM-FLM-030" in text
    assert "recommended" in text
