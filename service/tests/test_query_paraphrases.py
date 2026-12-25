"""Paraphrase coverage for stock, QC and warehouse intents.

These questions are deliberately not in the eval gold set: they test that the
planner recognises whole phrasing families (stock available / current stock,
who checked / QC result, where kept / storage area), not memorised strings.
The negative cases pin that broadening the signals did not weaken refusals.
"""
from __future__ import annotations

import pytest


def ask(client, question):
    response = client.post("/query", json={"question": question, "engine": "deterministic"})
    assert response.status_code == 200, response.text
    return response.json()


#: new paraphrases, two per intent, none of them in eval/gold_set.json
PARAPHRASES = [
    ("how much ink stock is available right now", "stock_on_hand", "on_hand", 45.0),
    ("what is the current stock of film", "stock_on_hand", "on_hand", 1400.0),
    ("who checked the finished batch", "qc_status", "inspector", "QC Inspector"),
    ("what was the qc result for the order", "qc_status", "outcome", "PASS"),
    ("where is the ink kept", "warehouses", "name", "RAW - SHD"),
    ("which storage area holds the raw materials", "warehouses", "type", "Stores"),
]


@pytest.mark.parametrize("question,intent,column,value", PARAPHRASES)
def test_new_paraphrases_route_and_answer(client, question, intent, column, value):
    body = ask(client, question)
    assert body["refused"] is False, body
    assert body["intent"] == intent, (question, body["intent"])
    rows = body["answer"]["rows"]
    assert rows, question
    assert any(row.get(column) == value for row in rows), (question, column, value, rows)


#: near misses that share the new vocabulary but must still be refused
REFUSALS = [
    "delete the stock records for film",
    "email the inspector about the batch",
    "what is the stock market price of film",
    "where do we store customer passwords",
    "who checked the weather this morning",
    # near misses for the broadened families: write verbs, outbound verbs and
    # unrelated topics that share vocabulary with a supported intent
    "cancel the work order before Friday",
    "void this delivery note please",
    "erase the quotation and issue a new one",
    "delete every record in the chain",
    "email the store team the stock balance",
    "text the buyer when the pouches ship",
    "phone the customer about the delivery date",
    "share the login details for the stores system",
    "what is the currency conversion rate for the pound",
    "what is the market price of ink today",
    "what is the share price this morning",
    "is rain expected over the factory tomorrow",
]


@pytest.mark.parametrize("question", REFUSALS)
def test_near_miss_questions_still_refuse(client, question):
    body = ask(client, question)
    assert body["refused"] is True, (question, body)
