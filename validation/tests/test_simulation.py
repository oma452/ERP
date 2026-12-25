"""What-if simulation: stockouts, reorder triggers, multipliers, edges."""
from __future__ import annotations

import pytest
from conftest import corrected_seed_path
from erp_validation.engine import load_seed
from erp_validation.simulation import SimulationParams, render_simulation, simulate


@pytest.fixture()
def seed():
    return load_seed(corrected_seed_path())


def _material(report, item="RM-FLM-030"):
    return next(entry for entry in report["materials"] if entry["item"] == item)


def test_baseline_uses_seed_stock_levels_and_lot(seed):
    report = simulate(seed, SimulationParams(days=30))
    film = _material(report)
    assert film["opening_stock"] == 1400
    assert film["reorder_level"] == 750
    assert film["order_quantity"] == pytest.approx(576)  # one order's gross requirement
    assert film["daily_demand"] == pytest.approx(192)
    assert len(film["daily"]) == 30


def test_stockout_when_opening_stock_cannot_cover_lead_time(seed):
    report = simulate(
        seed,
        SimulationParams(
            days=10,
            lead_time_days=5,
            opening_stock={"RM-FLM-030": 100.0},
            reorder_levels={"RM-FLM-030": 750.0},
        ),
    )
    film = _material(report)
    # 100 kg against 192 kg/day: day 1 already unmet, arrival lands day 6
    assert film["summary"]["stockout_days"][0] == 1
    assert film["daily"][0]["unmet"] == pytest.approx(92)
    assert film["summary"]["purchase_orders"][0]["placed_day"] == 1
    assert film["summary"]["purchase_orders"][0]["arrival_day"] == 6
    assert film["daily"][5]["arrivals"] > 0


def test_reorder_trigger_orders_up_to_level_plus_lot(seed):
    report = simulate(
        seed,
        SimulationParams(
            days=5,
            lead_time_days=2,
            demand_multiplier=0.0,
            opening_stock={"RM-FLM-030": 700.0},
            reorder_levels={"RM-FLM-030": 750.0},
            order_quantities={"RM-FLM-030": 576.0},
        ),
    )
    film = _material(report)
    orders = film["summary"]["purchase_orders"]
    assert len(orders) == 1
    assert orders[0]["placed_day"] == 1
    assert orders[0]["quantity"] == pytest.approx(750 + 576 - 700)
    assert film["summary"]["ending_stock"] == pytest.approx(700 + 626)


def test_no_order_while_position_is_above_the_level(seed):
    report = simulate(
        seed,
        SimulationParams(days=3, demand_multiplier=0.0),
    )
    for entry in report["materials"]:
        assert entry["summary"]["purchase_order_count"] == 0
        assert entry["summary"]["stockout_day_count"] == 0
        assert entry["summary"]["fill_rate"] == 1.0


def test_demand_multiplier_scales_demand_and_stockouts(seed):
    base = simulate(seed, SimulationParams(days=90))
    doubled = simulate(seed, SimulationParams(days=90, demand_multiplier=2.0))
    assert _material(doubled)["daily_demand"] == pytest.approx(
        2 * _material(base)["daily_demand"]
    )
    assert (
        _material(doubled)["summary"]["stockout_day_count"]
        > _material(base)["summary"]["stockout_day_count"]
    )
    assert _material(doubled)["summary"]["fill_rate"] < _material(base)["summary"]["fill_rate"]


def test_higher_reorder_level_removes_baseline_stockouts(seed):
    base = simulate(seed, SimulationParams(days=90))
    raised = simulate(
        seed,
        SimulationParams(
            days=90, reorder_levels={"RM-FLM-030": 992.0, "RM-INK-BLK": 29.0}
        ),
    )
    assert base["totals"]["stockout_day_count"] > 0
    assert raised["totals"]["stockout_day_count"] == 0
    # the trade-off is visible: no stockouts, more value tied up on average
    assert (
        raised["totals"]["average_inventory_value"]
        > base["totals"]["average_inventory_value"]
    )


def test_inventory_value_is_stock_times_unit_cost(seed):
    report = simulate(
        seed,
        SimulationParams(days=5, demand_multiplier=0.0, unit_costs={"RM-FLM-030": 10.0}),
    )
    film = _material(report)
    assert film["unit_cost"] == 10.0
    assert film["summary"]["average_inventory_value"] == pytest.approx(1400 * 10)
    assert report["currency"] == "EGP"


def test_zero_lead_time_arrives_next_morning(seed):
    report = simulate(
        seed,
        SimulationParams(
            days=3,
            lead_time_days=0,
            opening_stock={"RM-FLM-030": 0.0},
            reorder_levels={"RM-FLM-030": 750.0},
        ),
    )
    film = _material(report)
    assert film["summary"]["purchase_orders"][0]["arrival_day"] == 2
    assert film["daily"][1]["arrivals"] > 0


def test_daily_rows_balance(seed):
    report = simulate(seed, SimulationParams(days=45))
    for entry in report["materials"]:
        previous_end = entry["opening_stock"]
        for row in entry["daily"]:
            assert row["fulfilled"] + row["unmet"] == pytest.approx(row["demand"])
            assert row["stock_end"] == pytest.approx(
                previous_end + row["arrivals"] - row["fulfilled"]
            )
            assert row["stock_end"] >= 0
            previous_end = row["stock_end"]
        assert entry["summary"]["ending_stock"] == pytest.approx(previous_end)


def test_unknown_material_override_is_rejected(seed):
    with pytest.raises(ValueError, match="unknown material"):
        simulate(seed, SimulationParams(reorder_levels={"RM-NOPE": 1.0}))


def test_invalid_parameters_are_rejected():
    with pytest.raises(ValueError):
        SimulationParams(days=0)
    with pytest.raises(ValueError):
        SimulationParams(days=366)
    with pytest.raises(ValueError):
        SimulationParams(demand_multiplier=-1)
    with pytest.raises(ValueError):
        SimulationParams(opening_stock={"RM-FLM-030": -5})
    with pytest.raises(ValueError):
        SimulationParams(order_quantities={"RM-FLM-030": 0})


def test_render_summarises_stockouts_and_value(seed):
    text = render_simulation(simulate(seed, SimulationParams(days=90)))
    assert "stockout days" in text
    assert "purchase orders" in text
    assert "average inventory value" in text


def test_recommended_levels_rounded_up_match_documented_value(seed):
    # Docs claim: recommended levels rounded up to whole kg (992 film,
    # 29 ink) stock out on 0 days at 41,509 EGP average inventory value
    # over 90 days. Pin both numbers so the claim cannot drift.
    report = simulate(
        seed,
        SimulationParams(
            days=90, reorder_levels={"RM-FLM-030": 992.0, "RM-INK-BLK": 29.0}
        ),
    )
    assert report["totals"]["stockout_day_count"] == 0
    assert report["totals"]["average_inventory_value"] == pytest.approx(
        41509.07, abs=1.0
    )
