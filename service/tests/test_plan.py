"""The import plan endpoint."""
from __future__ import annotations


def test_plan_is_ordered_and_fully_ready(client):
    body = client.get("/import-plan").json()
    assert body["mode"].startswith("OFFLINE DRY RUN")
    assert body["ok"] is True
    assert len(body["steps"]) == 19
    assert [step["sequence"] for step in body["steps"]] == sorted(step["sequence"] for step in body["steps"])
    assert {step["status"] for step in body["steps"]} == {"ready"}


def test_plan_dependencies_point_at_real_steps(client):
    body = client.get("/import-plan").json()
    keys = {step["key"] for step in body["steps"]}
    for step in body["steps"]:
        for dependency in step["depends_on"]:
            assert dependency in keys, f"{step['key']} depends on unknown step {dependency}"


def test_plan_carries_the_routing_operations(client):
    body = client.get("/import-plan").json()
    routing = next(step for step in body["steps"] if step["doctype"] == "Routing")
    assert [operation["workstation"] for operation in routing["payload"]["operations"]] == [
        "PRN-01",
        "CVR-02",
        "QC-01",
    ]
