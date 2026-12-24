"""The engine-backed endpoints."""
from __future__ import annotations

from conftest import SEED


def test_validation_passes_on_the_stored_seed(client):
    body = client.get("/validation").json()
    assert body["ok"] is True
    assert body["exit_code"] == 0
    assert body["counts"] == {"total": 11, "errors": 0, "warnings": 0, "infos": 11}
    assert body["dataset"] == "Shibl Factory Demonstrator"
    assert body["source"] == str(SEED.resolve())
    assert len(body["rules"]) == 33


def test_validation_reports_every_rule_as_passing(client):
    rules = client.get("/validation/rules").json()
    assert len(rules) == 33
    assert {rule["status"] for rule in rules} == {"PASS"}
    assert {rule["section"] for rule in rules} == {
        "seed",
        "referential",
        "quantity",
        "uom",
        "capacity",
        "quality",
        "dates",
        "commercial",
    }


def test_validation_carries_the_findings_and_assumptions(client):
    body = client.get("/validation").json()
    assert body["findings"]
    assert all(finding["severity"] == "INFO" for finding in body["findings"])
    assert any("single shift" in note for note in body["assumptions"])


def test_calendar_query_changes_the_capacity_verdict(client):
    single = client.get("/validation", params={"calendar": "single"}).json()
    double = client.get("/validation", params={"calendar": "double"}).json()
    assert single["capacity"]["available_minutes"] == 1440.0
    assert double["capacity"]["available_minutes"] == 2880.0
    assert single["capacity"]["route_minutes"] == double["capacity"]["route_minutes"] == 1128.0
    assert single["calendar"] != double["calendar"]


def test_unknown_calendar_is_rejected(client):
    response = client.get("/validation", params={"calendar": "triple"})
    assert response.status_code == 422


def test_the_api_validates_the_database_not_the_file(client, seeded_session):
    """The report is built from the stored rows, so a field the repository drops shows up here."""
    from dataclasses import replace

    from app.repository import seed_from_db
    from erp_validation.context import Config
    from erp_validation.engine import run_rules

    stored = replace(seed_from_db(seeded_session), source_path=str(SEED.resolve()))
    expected = run_rules(stored, Config()).to_dict()
    assert client.get("/validation").json() == expected
