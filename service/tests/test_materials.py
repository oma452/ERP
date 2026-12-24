"""Material requirement and the shortage report."""
from __future__ import annotations


def test_requirement_matches_the_bom_and_the_order(client):
    body = client.get("/materials/requirement").json()
    assert body["order_reference"] == "SO-DEMO-2609-01"
    assert body["order_quantity"] == 12000
    assert body["batches"] == 12
    assert body["bom"] == "BOM-FG-POUCH-500-001"
    assert body["finished_item"] == "FG-POUCH-500"
    rows = {row["item"]: row for row in body["rows"]}
    assert rows["RM-FLM-030"] == {
        "item": "RM-FLM-030",
        "uom": "KG",
        "per_batch": 48.0,
        "batches": 12,
        "gross": 576.0,
    }
    assert rows["RM-INK-BLK"]["gross"] == 15.6


def test_shortage_is_covered_and_respects_the_reorder_level(client):
    body = client.get("/materials/shortage").json()
    assert body["ok"] is True
    assert body["summary"] == {"COVERED": 2}
    rows = {row["item"]: row for row in body["rows"]}
    assert rows["RM-FLM-030"]["on_hand"] == 1400.0
    assert rows["RM-FLM-030"]["reorder_level"] == 750
    assert rows["RM-FLM-030"]["projected_balance"] == 824.0
    assert rows["RM-INK-BLK"]["projected_balance"] == 29.4
    assert "reorder level" in rows["RM-FLM-030"]["note"]


def test_shortage_follows_stock_changes_in_the_database(client, database):
    from app import models
    from sqlalchemy import update

    session = database.session()
    session.execute(update(models.Item).where(models.Item.code == "RM-FLM-030").values(on_hand=100.0))
    session.commit()
    session.close()

    body = client.get("/materials/shortage").json()
    row = next(entry for entry in body["rows"] if entry["item"] == "RM-FLM-030")
    assert row["status"] == "SHORT"
    assert row["projected_balance"] == -476.0
    assert body["ok"] is False
    assert client.get("/validation").json()["counts"]["errors"] > 0
