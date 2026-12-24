"""Capacity: routing minutes scaled to what the plan builds, judged per station."""
from __future__ import annotations

import copy

from conftest import errors_for, run, warnings_for
from erp_validation.calendar import ShiftCalendar, double_shift, single_shift
from erp_validation.context import Config


def _quantities(data, quantity):
    for document in (
        data["commercial_flow"]["quotation"],
        data["commercial_flow"]["sales_order"],
        data["production_flow"]["material_request"],
        data["production_flow"]["work_order"],
        data["production_flow"]["delivery_note"],
    ):
        document["quantity"] = quantity
    return data


def test_repository_seed_fits_two_days_station_by_station(raw_data, tmp_path):
    """The two-day window is 960 min per station; no station is asked for more.

    The pre-correction seed fails on referential and quality grounds, not on
    capacity: 456, 528 and 144 minutes against 960 minutes each is a plan that
    fits. An earlier version compared the 1128 min route total to the 960 min
    single-shift day and called it infeasible.
    """
    result = run(raw_data, Config(calendar=single_shift()), tmp_path)
    assert not errors_for(result, "CAP-003")
    capacity = result.context.capacity
    assert capacity.route_minutes == 1128.0
    assert capacity.production_quantity == 12000.0
    assert capacity.working_days == 2
    assert capacity.available_minutes == 960.0
    assert capacity.feasible is True
    assert capacity.by_workstation == {"PRN-01": 456.0, "CVR-02": 528.0, "QC-01": 144.0}
    assert capacity.bottleneck == "CVR-02"
    assert round(capacity.required_days, 3) == 1.1


def test_the_same_window_fits_a_double_shift(raw_data, tmp_path):
    result = run(raw_data, Config(calendar=double_shift()), tmp_path)
    assert not errors_for(result, "CAP-003")
    assert result.context.capacity.feasible is True
    assert result.context.capacity.available_minutes == 1920.0


def test_bottleneck_is_reported_against_its_own_capacity(raw_data, tmp_path):
    result = run(raw_data, Config(calendar=single_shift()), tmp_path)
    notes = [finding for finding in result.findings.infos if finding.rule == "CAP-004"]
    assert [finding.subject for finding in notes] == ["CVR-02"]
    assert "528 min of the 1,128 min route" in notes[0].message
    assert "1.10 of the 2 day(s) available at 480 min/day" in notes[0].message


def test_a_declared_station_capacity_is_used(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    for station in data["workstations"]:
        if station["name"] == "CVR-02":
            station["minutes_per_day"] = 480
    result = run(data, Config(calendar=double_shift()), tmp_path)
    capacity = result.context.capacity
    assert capacity.by_workstation["CVR-02"] == 528.0
    assert round(capacity.required_days, 3) == 1.1  # 528 / 480, not 528 / 960
    assert capacity.feasible is True  # two days at 480 still covers it


def test_route_is_sized_on_the_production_quantity(baseline_data, tmp_path):
    """10200 ordered rounds up to 11 batches of 1000, so the route is 11000 units.

    The old route load used the ordered 10200 and reported 387.6 min on PRN-01;
    the plan actually prints 11000 units, which is 418 min.
    """
    data = _quantities(copy.deepcopy(baseline_data), 10200)
    result = run(data, Config(calendar=double_shift()), tmp_path)
    capacity = result.context.capacity
    assert result.context.batches == 11
    assert capacity.order_quantity == 10200.0
    assert capacity.production_quantity == 11000.0
    assert capacity.by_workstation == {"PRN-01": 418.0, "CVR-02": 484.0, "QC-01": 132.0}
    assert capacity.route_minutes == 1034.0


def test_a_station_that_cannot_carry_its_load_is_reported(baseline_data, tmp_path):
    """2256 min of route against a five-day window looks fine in total.

    CVR-02 declares 200 min/day, so five days give it 1000 min against the 1056
    it needs. A route-total check passes this; a per-station check does not.
    """
    data = _quantities(copy.deepcopy(baseline_data), 24000)
    data["production_flow"]["work_order"]["planned_end"] = "2026-09-25"
    for station in data["workstations"]:
        if station["name"] == "CVR-02":
            station["minutes_per_day"] = 200
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "CAP-003")
    assert findings and "CVR-02 needs 5.28 day(s) at 200 min/day" in findings[0].message
    assert result.context.capacity.feasible is False


def test_a_multi_day_window_does_not_warn_about_the_bottleneck(baseline_data, tmp_path):
    """A station needing 1.9 days of work in a five-day window is not a warning."""
    data = _quantities(copy.deepcopy(baseline_data), 24000)
    data["production_flow"]["work_order"]["planned_end"] = "2026-09-25"
    for station, minutes in zip(data["workstations"], (480, 600, 480), strict=True):
        station["minutes_per_day"] = minutes
    result = run(data, Config(calendar=single_shift()), tmp_path)
    assert not errors_for(result, "CAP-003")
    assert not warnings_for(result, "CAP-004")
    assert result.context.capacity.by_workstation["PRN-01"] == 912.0


def test_a_station_that_declares_no_capacity_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    for station in data["workstations"]:
        if station["name"] == "CVR-02":
            station["minutes_per_day"] = 0
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert [finding.subject for finding in errors_for(result, "CAP-004")] == ["CVR-02"]


def test_window_without_a_working_day_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["work_order"]["planned_start"] = "2026-09-26"
    data["production_flow"]["work_order"]["planned_end"] = "2026-09-27"
    result = run(data, Config(calendar=single_shift()), tmp_path)
    findings = errors_for(result, "CAP-002")
    assert findings and "no working day" in findings[0].message


def test_weekend_planning_is_flagged(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["work_order"]["planned_start"] = "2026-09-26"
    data["production_flow"]["work_order"]["planned_end"] = "2026-09-29"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert warnings_for(result, "DATE-003")


def test_window_that_ends_before_it_starts_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["production_flow"]["work_order"]["planned_end"] = "2026-09-20"
    result = run(data, Config(calendar=double_shift()), tmp_path)
    findings = errors_for(result, "CAP-002")
    assert findings and "before planned start" in findings[0].message


def test_longer_order_needs_more_days(baseline_data, tmp_path):
    data = _quantities(copy.deepcopy(baseline_data), 36000)
    result = run(data, Config(calendar=double_shift()), tmp_path)
    capacity = result.context.capacity
    assert capacity.route_minutes == 3384.0
    assert capacity.production_quantity == 36000.0
    # two days at 960 min/station covers the busiest station (1584 min) but not one
    assert capacity.feasible is True
    assert round(capacity.required_days, 3) == 1.65

    data["production_flow"]["work_order"]["planned_end"] = "2026-09-21"
    one_day = run(data, Config(calendar=double_shift()), tmp_path)
    assert errors_for(one_day, "CAP-003")
    assert one_day.context.capacity.feasible is False


def test_efficiency_reduces_available_minutes(raw_data, tmp_path):
    calendar = ShiftCalendar(efficiency=0.75)
    result = run(raw_data, Config(calendar=calendar), tmp_path)
    assert result.context.capacity.available_minutes == 720.0


def test_duplicate_operation_sequence_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["routing"]["operations"][1]["sequence"] = 10
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert any("duplicate operation sequences" in finding.message for finding in errors_for(result, "CAP-001"))


def test_negative_run_time_is_reported(baseline_data, tmp_path):
    data = copy.deepcopy(baseline_data)
    data["routing"]["operations"][0]["minutes_per_1000"] = -38
    result = run(data, Config(calendar=double_shift()), tmp_path)
    assert errors_for(result, "CAP-001")
