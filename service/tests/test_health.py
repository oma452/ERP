"""Health endpoint and the state it reports."""
from __future__ import annotations

DOCUMENTS = [
    "quotation",
    "sales_order",
    "material_request",
    "work_order",
    "quality_checkpoint",
    "delivery_note",
]


def test_health_reports_a_loaded_seed(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["seed"]["loaded"] is True
    assert body["seed"]["dataset"] == "Shibl Factory Demonstrator"
    assert body["engine_version"] == "1.0.0"


def test_health_counts_every_document_and_table(client):
    body = client.get("/health").json()
    assert set(body["seed"]["documents"]) == set(DOCUMENTS)
    assert all(count == 1 for count in body["seed"]["documents"].values())
    tables = body["seed"]["tables"]
    assert tables["item"] == 3
    assert tables["warehouse"] == 3
    assert tables["workstation"] == 3
    assert tables["routing_operation"] == 3
    assert tables["qc_measurement"] == 3
    assert tables["control_role"] == 5
    assert sum(tables.values()) == 37


def test_root_lists_the_endpoints(client):
    body = client.get("/").json()
    assert body["docs"] == "/docs"
    assert "/validation" in body["endpoints"]


def test_openapi_schema_builds(client):
    schema = client.get("/openapi.json").json()
    assert schema["info"]["title"] == "Shibl Factory API"
    assert "/capacity" in schema["paths"]
