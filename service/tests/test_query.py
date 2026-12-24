"""The question endpoint and the intents behind it."""
from __future__ import annotations

import pytest


def ask(client, question, engine="deterministic"):
    response = client.post("/query", json={"question": question, "engine": engine})
    assert response.status_code == 200, response.text
    return response.json()


#: question, intent, and one value the answer has to contain. Without the value
#: this is a routing test wearing an answer test's name.
CASES = [
    ("how much film do we need for the order", "material_requirement", "required", 576.0),
    ("what is the bill of materials", "bom_components", "per_batch", 48.0),
    ("do we have enough ink", "shortage", "status", "COVERED"),
    ("how much ink is on hand", "stock_on_hand", "on_hand", 45.0),
    ("what is the reorder level for film", "reorder_level", "reorder_level", 750.0),
    ("can we make 12000 pouches in the window", "capacity", "workstation", "PRN-01"),
    ("did the quality inspection pass", "qc_status", "outcome", "PASS"),
    ("what did the inspector measure", "qc_measurements", "criterion", "seal integrity"),
    ("what is the order worth", "cost", "extended_value", 74400.0),
    ("who is the customer", "customer", "code", "CUST-DEMO-01"),
    ("show me the delivery note", "document_lookup", "reference", "DN-DEMO-2609-01"),
    ("what is the chain of documents", "documents_chain", "reference", "QTN-DEMO-2609-01"),
    ("what warehouses do we have", "warehouses", "name", "RAW - SHD"),
    ("which workstations are on the route", "workstations", "name", "PRN-01"),
    ("what roles are defined", "roles", "name", "Sales Coordinator"),
    ("what is the routing sequence", "routing", "sequence", 10),
    ("when does production start", "work_order_window", "planned_start", "2026-09-21"),
    ("tell me about the film item", "item_lookup", "code", "RM-FLM-030"),
]


@pytest.mark.parametrize("question,intent,column,value", CASES)
def test_every_intent_answers_with_the_value_it_should(client, question, intent, column, value):
    body = ask(client, question)
    assert body["refused"] is False, body
    assert body["intent"] == intent, (question, body["intent"])
    assert body["sql"].lower().startswith("select")
    assert body["engine"] == "deterministic"
    rows = body["answer"]["rows"]
    assert rows, question
    assert any(row.get(column) == value for row in rows), (question, column, value, rows)


def test_the_ordered_quantity_is_a_scalar(client):
    body = ask(client, "how many units did we order")
    assert body["intent"] == "order_quantity"
    assert body["answer"]["kind"] == "scalar"
    assert body["answer"]["value"] == 12000.0


def test_scalar_answer_for_order_quantity(client):
    body = ask(client, "how many units did we order")
    assert body["answer"]["kind"] == "scalar"
    assert body["answer"]["value"] == 12000.0


def test_chain_returns_the_six_documents_in_order(client):
    body = ask(client, "what is the chain of documents")
    references = [row["reference"] for row in body["answer"]["rows"]]
    assert references == [
        "QTN-DEMO-2609-01",
        "SO-DEMO-2609-01",
        "MR-DEMO-2609-01",
        "WO-DEMO-2609-01",
        "QC-DEMO-2609-01",
        "DN-DEMO-2609-01",
    ]


def test_requirement_matches_the_engine(client):
    both = ask(client, "what is the gross material requirement")
    rows = {row["item"]: row for row in both["answer"]["rows"]}
    assert rows["RM-FLM-030"]["required"] == 576.0
    assert rows["RM-INK-BLK"]["required"] == 15.6

    film_only = ask(client, "how much film do we need for the order")
    assert [row["item"] for row in film_only["answer"]["rows"]] == ["RM-FLM-030"]
    assert film_only["parameters"]["item_code"] == "RM-FLM-030"


def test_an_item_mention_narrows_the_shortage(client):
    body = ask(client, "do we have enough ink")
    assert [row["item"] for row in body["answer"]["rows"]] == ["RM-INK-BLK"]
    assert body["parameters"]["item_code"] == "RM-INK-BLK"
    assert body["notes"]


def test_document_lookup_resolves_the_type(client):
    body = ask(client, "show me the delivery note")
    assert body["parameters"]["doc_type"] == "delivery note"
    assert body["answer"]["rows"][0]["reference"] == "DN-DEMO-2609-01"


def test_document_lookup_by_reference(client):
    body = ask(client, "show me WO-DEMO-2609-01")
    assert body["answer"]["rows"][0]["reference"] == "WO-DEMO-2609-01"


def test_get_works_the_same_as_post(client):
    via_get = client.get("/query", params={"question": "what is the order worth"}).json()
    via_post = ask(client, "what is the order worth")
    # elapsed_ms is a measurement, not part of the answer
    via_get.pop("elapsed_ms")
    via_post.pop("elapsed_ms")
    assert via_get == via_post


def test_capabilities_describes_the_layer(client):
    body = client.get("/query/capabilities").json()
    assert body["default_engine"] == "deterministic"
    assert body["engines"] == ["deterministic", "model"]
    assert body["model_enabled"] is False
    assert "disabled" in body["model_status"]
    assert body["max_rows"] == 100
    assert len(body["intents"]) == 19
    assert "item" in body["readable_schema"]
    assert set(body["readable_schema"]["item"]) >= {"code", "on_hand", "reorder_level"}


def test_every_planned_sql_passes_the_guard(client):
    from app.query.guard import check

    for question, *_ in CASES:
        body = ask(client, question)
        assert body["sql"], question
        verdict = check(body["sql"])
        assert verdict.ok, (question, verdict.reason)


def test_empty_question_is_rejected(client):
    assert client.post("/query", json={"question": ""}).status_code == 422
    assert client.post("/query", json={}).status_code == 422


def test_unknown_engine_is_rejected(client):
    assert client.post("/query", json={"question": "hi", "engine": "gpt"}).status_code == 422
    assert client.get("/query", params={"question": "hi", "engine": "gpt"}).status_code == 422


def test_cost_answers_about_the_item_it_resolved(client):
    """A price question about a component must not come back with the pouch rate."""
    body = ask(client, "how much does the ink cost")
    assert body["refused"] is True
    assert "prices FG-POUCH-500" in body["reason"]
    assert "no quoted rate for RM-INK-BLK" in body["reason"]


def test_a_standard_rate_question_goes_to_the_item_master(client):
    """"standard rate" names a field of the item master, not of the quotation."""
    body = ask(client, "what is the standard rate for the film")
    assert body["intent"] == "item_lookup"
    row = body["answer"]["rows"][0]
    assert row["code"] == "RM-FLM-030"
    assert row["standard_rate"] is None  # the item master records none for film


def test_cost_still_answers_for_the_quoted_item(client):
    body = ask(client, "what is the price per pouch")
    assert body["refused"] is False
    row = body["answer"]["rows"][0]
    assert row["item"] == "FG-POUCH-500"
    assert row["rate"] == 6.2
    assert row["item_standard_rate"] == 4.85
