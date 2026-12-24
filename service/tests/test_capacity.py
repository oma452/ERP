"""Capacity against the work-order window."""
from __future__ import annotations


def test_capacity_fits_the_window(client):
    body = client.get("/capacity").json()
    assert body["order_reference"] == "WO-DEMO-2609-01"
    assert body["window_start"] == "2026-09-21"
    assert body["window_end"] == "2026-09-23"
    assert body["working_days"] == 3
    assert body["available_minutes"] == 1440.0
    assert body["route_minutes"] == 1128.0
    assert body["required_days"] == 0.95
    assert body["feasible"] is True
    assert body["bottleneck"] == "PRN-01"  # the tightest station, not the longest load
    assert body["bottleneck_minutes"] == 456.0


def test_capacity_names_each_workstation_and_its_own_day(client):
    body = client.get("/capacity").json()
    loads = {entry["workstation"]: entry for entry in body["by_workstation"]}
    assert loads["PRN-01"]["minutes"] == 456.0
    assert loads["CVR-02"]["minutes"] == 528.0
    assert loads["QC-01"]["minutes"] == 144.0
    assert loads["CVR-02"]["minutes_per_day"] == 600
    assert round(loads["CVR-02"]["days"], 4) == 0.88
    assert loads["PRN-01"]["minutes_per_day"] == 480


def test_the_calendar_moves_the_window_and_not_the_load(client):
    """A second shift doubles the time available; it does not change the work."""
    single = client.get("/capacity", params={"calendar": "single"}).json()
    double = client.get("/capacity", params={"calendar": "double"}).json()
    assert double["available_minutes"] == 2 * single["available_minutes"]
    assert double["route_minutes"] == single["route_minutes"] == 1128.0
    assert double["required_days"] == single["required_days"]
