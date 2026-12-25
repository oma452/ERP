"""Planning endpoints: forecast, simulation, dashboard, validation findings."""
from __future__ import annotations

import pytest


def test_forecast_endpoint_reports_both_methods(client):
    response = client.get("/forecast")
    assert response.status_code == 200
    body = response.json()
    assert body["derivation"]["finished_units_per_working_day"] == 4000
    items = {entry["item"]: entry for entry in body["materials"]}
    assert set(items) == {"RM-FLM-030", "RM-INK-BLK"}
    film = items["RM-FLM-030"]
    assert film["base_daily_demand"] == 192
    methods = film["backtest"]["methods"]
    assert set(methods) == {"moving_average", "holt"}
    assert all(scores["mae"] > 0 for scores in methods.values())
    assert film["reorder"]["current_level"] == 750
    assert film["reorder"]["recommended_level"] > 0
    assert any("not a demand history" in note for note in body["assumptions"])


def test_forecast_lead_time_parameter_moves_the_recommendation(client):
    short = client.get("/forecast", params={"lead_time_days": 2}).json()
    long = client.get("/forecast", params={"lead_time_days": 10}).json()
    for short_entry, long_entry in zip(short["materials"], long["materials"], strict=True):
        assert (
            long_entry["reorder"]["recommended_level"]
            > short_entry["reorder"]["recommended_level"]
        )


def test_forecast_rejects_an_out_of_range_lead_time(client):
    assert client.get("/forecast", params={"lead_time_days": 61}).status_code == 422
    assert client.get("/forecast", params={"calendar": "triple"}).status_code == 422


def test_simulate_baseline_shape(client):
    response = client.post("/simulate", json={"days": 90})
    assert response.status_code == 200
    body = response.json()
    assert body["parameters"]["days"] == 90
    film = next(entry for entry in body["materials"] if entry["item"] == "RM-FLM-030")
    assert len(film["daily"]) == 90
    assert film["summary"]["stockout_day_count"] > 0
    assert film["summary"]["purchase_orders"]
    assert body["totals"]["average_inventory_value"] > 0
    assert body["currency"] == "EGP"


def test_simulate_demand_multiplier_and_reorder_levels(client):
    doubled = client.post(
        "/simulate", json={"days": 90, "demand_multiplier": 2.0}
    ).json()
    raised = client.post(
        "/simulate",
        json={
            "days": 90,
            "reorder_levels": {"RM-FLM-030": 992, "RM-INK-BLK": 29},
        },
    ).json()
    baseline = client.post("/simulate", json={"days": 90}).json()
    assert (
        doubled["totals"]["stockout_day_count"]
        > baseline["totals"]["stockout_day_count"]
    )
    assert raised["totals"]["stockout_day_count"] == 0


def test_simulate_rejects_invalid_parameters(client):
    assert client.post("/simulate", json={"days": 0}).status_code == 422
    assert client.post("/simulate", json={"days": 366}).status_code == 422
    assert client.post("/simulate", json={"demand_multiplier": -1}).status_code == 422
    assert client.post("/simulate", json={"lead_time_days": 61}).status_code == 422
    unknown = client.post(
        "/simulate", json={"reorder_levels": {"RM-NOPE": 10}}
    )
    assert unknown.status_code == 422
    assert "unknown material" in unknown.json()["detail"]
    negative = client.post(
        "/simulate", json={"opening_stock": {"RM-FLM-030": -5}}
    )
    assert negative.status_code == 422


def test_dashboard_is_self_contained(client):
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    page = response.text
    assert "/simulate" in page
    assert "/forecast" in page
    assert 'type="range"' in page
    assert "<canvas" in page or "canvas" in page
    # no external assets of any kind
    assert "http://" not in page
    assert "https://" not in page
    assert "src=" not in page


def test_index_lists_the_planning_endpoints(client):
    body = client.get("/").json()
    for endpoint in ("/forecast", "/simulate", "/dashboard"):
        assert endpoint in body["endpoints"]


def test_validation_findings_carry_explanation_and_fix(client):
    body = client.get("/validation").json()
    assert body["findings"]
    for finding in body["findings"]:
        assert finding["explanation"]
        assert finding["suggested_fix"]


def test_dashboard_apply_rounds_recommended_levels_up(client):
    # The documented 41,509 EGP figure is at recommended levels rounded
    # up to whole kg (992 film, 29 ink), so Apply must ceil, not round,
    # and the film slider must be able to represent 992 (step 1).
    page = client.get("/dashboard").text
    assert "Math.ceil(recommended[FILM])" in page
    assert "Math.ceil(recommended[INK])" in page
    assert 'id="film-reorder" min="0" max="2000" step="1"' in page


@pytest.mark.parametrize(
    "payload",
    [
        '{"demand_multiplier": Infinity}',
        '{"demand_multiplier": NaN}',
        '{"days": 1e999}',
        '{"reorder_levels": {"RM-FLM-030": 1e999}}',
        '{"unit_costs": {"RM-FLM-030": NaN}}',
        '{"opening_stock": {"RM-FLM-030": -Infinity}}',
        '{"order_quantities": {"RM-FLM-030": Infinity}}',
    ],
)
def test_simulate_rejects_non_finite_parameters(client, payload):
    """Infinity/NaN must be a 422 at the boundary, never a 500 or silent accept."""
    response = client.post(
        "/simulate", content=payload, headers={"content-type": "application/json"}
    )
    assert response.status_code == 422


# -- silent accepts: unknown fields/params, bool coercion, absurd dict values --


def test_simulate_rejects_unknown_fields(client):
    """A misspelled lever is a 422, not a 200 that simulates without it."""
    assert client.post("/simulate", json={"lot_sizes": {"RM-FLM-030": 10}}).status_code == 422
    assert client.post("/simulate", json={"days": 90, "dayz": 30}).status_code == 422


def test_query_rejects_unknown_fields(client):
    response = client.post("/query", json={"question": "how much film", "engien": "model"})
    assert response.status_code == 422


def test_unknown_query_params_are_rejected(client):
    assert client.get("/forecast?lead_time_day=9").status_code == 422
    assert client.get("/health?verbose=1").status_code == 422
    assert client.post("/simulate?calender=double", json={"days": 90}).status_code == 422
    # declared parameters still work
    assert client.get("/forecast?lead_time_days=9&calendar=double").status_code == 200
    assert client.post("/simulate?calendar=double", json={"days": 90}).status_code == 200
    assert client.get("/health").status_code == 200


def test_simulate_rejects_booleans_as_numbers(client):
    """JSON true is not the number 1."""
    assert client.post("/simulate", json={"days": True}).status_code == 422
    assert client.post("/simulate", json={"lead_time_days": False}).status_code == 422
    assert client.post("/simulate", json={"demand_multiplier": True}).status_code == 422
    assert client.post(
        "/simulate", json={"reorder_levels": {"RM-FLM-030": True}}
    ).status_code == 422


def test_simulate_rejects_absurd_dict_values(client):
    """1e308 is finite; it used to return 200 with null totals."""
    for field in ("reorder_levels", "opening_stock", "order_quantities", "unit_costs"):
        response = client.post("/simulate", json={field: {"RM-FLM-030": 1e308}})
        assert response.status_code == 422, field
    # a large but bounded value still simulates with real totals
    response = client.post("/simulate", json={"opening_stock": {"RM-FLM-030": 1e6}})
    assert response.status_code == 200
    assert response.json()["totals"]["average_inventory_value"] is not None


def test_dashboard_payload_is_still_accepted(client):
    """The exact shape dashboard.py sends must keep working."""
    payload = {
        "days": 90,
        "demand_multiplier": 1.0,
        "lead_time_days": 5,
        "reorder_levels": {"RM-FLM-030": 750, "RM-INK-BLK": 20},
        "opening_stock": {"RM-FLM-030": 1400, "RM-INK-BLK": 45},
    }
    assert client.post("/simulate", json=payload).status_code == 200
