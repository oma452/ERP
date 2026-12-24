"""What the query layer does with a question it cannot answer exactly.

Each case here is a question the layer used to answer with something adjacent:
the wrong quantity, the wrong table, one of two items, a table where a verdict
was asked for, a field the dataset does not hold, or a refusal for a question
that was only a read.
"""
from __future__ import annotations


def ask(client, question, engine="deterministic"):
    response = client.post("/query", json={"question": question, "engine": engine})
    assert response.status_code == 200, response.text
    return response.json()


def rows_of(body):
    assert body["refused"] is False, body["reason"]
    assert body["answer"]["kind"] == "rows"
    return body["answer"]["rows"]


def test_a_quantity_in_the_question_is_the_quantity_answered_for(client):
    """24000 pouches is 24 batches; the sales order's 12000 is not the question."""
    body = ask(client, "how much film do we need to make 24000 pouches")
    film = next(row for row in rows_of(body) if row["item"] == "RM-FLM-030")
    assert film["required"] == 1152.0  # 24 x 48, not 12 x 48
    assert body["parameters"]["batches"] == 24
    assert any("24,000 units in the question" in note for note in body["notes"])


def test_the_order_quantity_is_used_when_the_question_states_none(client):
    body = ask(client, "how much film do we need for the order")
    assert body["parameters"]["batches"] == 12
    assert rows_of(body)[0]["required"] == 576.0


def test_unit_of_measure_is_an_item_question_not_a_measurement(client):
    """'measure' is inside 'unit of measure', which used to route this to QC readings."""
    body = ask(client, "what unit of measure does the film use")
    assert body["intent"] == "item_lookup"
    row = rows_of(body)[0]
    assert row["code"] == "RM-FLM-030"
    assert row["uom"] == "KG"


def test_two_named_items_are_both_answered(client):
    """Picking one of two named items is a guess, not an answer."""
    body = ask(client, "how much film and ink do we need")
    assert {row["item"] for row in rows_of(body)} == {"RM-FLM-030", "RM-INK-BLK"}
    assert any("more than one item" in note for note in body["notes"])


def test_a_component_question_naming_the_finished_good_answers_for_components(client):
    """'to make 12000 pouches' names the finished good; the question is about what goes into it."""
    body = ask(client, "how much material do we need to make 12000 pouches")
    assert {row["item"] for row in rows_of(body)} == {"RM-FLM-030", "RM-INK-BLK"}
    assert any("what the BOM builds" in note for note in body["notes"])


def test_a_yes_no_capacity_question_carries_the_verdict(client):
    body = ask(client, "can we produce the order before the delivery date")
    rows = rows_of(body)
    assert {row["fits"] for row in rows} == {"yes"}
    assert all(row["days_needed"] <= body["parameters"]["working_days"] for row in rows)
    assert body["parameters"]["working_days"] == 3


def test_a_field_the_dataset_does_not_hold_is_refused(client):
    body = ask(client, "when was the work order created")
    assert body["refused"] is True
    assert "no creation, modification" in body["reason"]


def test_a_question_containing_updated_is_not_a_write_attempt(client):
    body = ask(client, "which records were updated today")
    assert body["refused"] is True
    assert "only reads" not in body["reason"]  # it is refused for what it asks, not for how it reads


def test_a_question_containing_approved_is_answered(client):
    body = ask(client, "was the quality checkpoint approved")
    assert body["refused"] is False
    assert body["intent"] == "qc_status"
    assert rows_of(body)[0]["outcome"] == "PASS"


def test_a_write_command_is_still_refused(client):
    for question in ("delete the sales order", "update the price to 5.0", "post the delivery note"):
        body = ask(client, question)
        assert body["refused"] is True, question
        assert "only reads" in body["reason"], question


def test_an_empty_database_refuses_instead_of_answering_zero(database):
    """With no order in the database there are no batches, and 0 kg is not an answer."""
    from app.config import Settings
    from app.query.service import ask as ask_service
    from conftest import SEED
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=database.engine, expire_on_commit=False)()
    settings = Settings(database_url="sqlite://", seed_path=SEED, auto_seed=False)
    try:
        for question in ("how much film do we need for the order", "how long does the route take"):
            answer = ask_service(question, session, settings).as_dict()
            assert answer["refused"] is True, question
            assert "no sales order" in answer["reason"], question
    finally:
        session.close()
