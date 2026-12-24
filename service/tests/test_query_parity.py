"""The query layer and the engine must agree on every derived number.

They used to compute the batch count differently: the engine rounded up with
``math.ceil``, the SQL layer used ``CAST((order + base - 1) / base AS INTEGER)``,
which is a ceiling only for whole-number quantities. An order of 12000.5 was 13
batches in the report and 12 in the query layer, and the route load was sized on
the ordered quantity rather than the quantity actually built.

Both sides now call ``erp_validation.quantities``; these cases keep them there.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.config import Settings
from app.db import Base
from app.loader import load_path
from app.query.service import ask
from conftest import SEED
from erp_validation.context import Config
from erp_validation.engine import load_seed, run_rules
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def _seed(quantity: float) -> dict:
    payload = json.loads(SEED.read_text(encoding="utf-8"))
    for key in ("quotation", "sales_order"):
        payload["commercial_flow"][key]["quantity"] = quantity
    for key in ("material_request", "work_order", "delivery_note"):
        payload["production_flow"][key]["quantity"] = quantity
    return payload


def _rows(answer: dict) -> list:
    assert answer["refused"] is False, answer["reason"]
    assert answer["answer"]["kind"] == "rows"
    return answer["answer"]["rows"]


@pytest.mark.parametrize("quantity", [12000.0, 10200.0, 12000.5])
def test_query_layer_matches_the_engine(tmp_path: Path, quantity: float):
    path = tmp_path / "seed.json"
    path.write_text(json.dumps(_seed(quantity)), encoding="utf-8")
    engine = run_rules(load_seed(path), Config())

    database = create_engine("sqlite://")
    Base.metadata.create_all(database)
    session = sessionmaker(bind=database, expire_on_commit=False)()
    load_path(session, path)
    settings = Settings(database_url="sqlite://", seed_path=path, auto_seed=False)
    try:
        ordered = ask("how many units did we order", session, settings).as_dict()
        assert ordered["answer"]["value"] == engine.context.order_quantity

        requirement = ask("what is the gross material requirement", session, settings).as_dict()
        assert {row["item"]: row["required"] for row in _rows(requirement)} == {
            row.item: round(row.gross, 3) for row in engine.context.requirements
        }

        shortage = ask("do we have enough material", session, settings).as_dict()
        assert {row["item"]: (row["status"], row["balance"]) for row in _rows(shortage)} == {
            row.item: (row.status, round(row.projected_balance, 3)) for row in engine.context.shortages
        }

        capacity = ask("how long does the route take", session, settings).as_dict()
        assert {row["workstation"]: row["minutes"] for row in _rows(capacity)} == {
            station: round(minutes, 3) for station, minutes in engine.context.capacity.by_workstation.items()
        }

        # and the numbers the SQL was built from
        assert requirement["parameters"]["batches"] == engine.context.batches
        assert capacity["parameters"]["production_quantity"] == engine.context.capacity.production_quantity
    finally:
        session.close()
        database.dispose()


def test_a_rounded_up_order_is_built_at_the_batch_quantity(tmp_path: Path):
    """10200 ordered is 11 batches, so the route is sized on 11000 units."""
    path = tmp_path / "seed.json"
    path.write_text(json.dumps(_seed(10200.0)), encoding="utf-8")
    database = create_engine("sqlite://")
    Base.metadata.create_all(database)
    session = sessionmaker(bind=database, expire_on_commit=False)()
    load_path(session, path)
    settings = Settings(database_url="sqlite://", seed_path=path, auto_seed=False)
    try:
        answer = ask("how long does the route take", session, settings).as_dict()
        assert answer["parameters"]["production_quantity"] == 11000.0
        assert {row["workstation"]: row["minutes"] for row in _rows(answer)} == {
            "PRN-01": 418.0,
            "CVR-02": 484.0,
            "QC-01": 132.0,
        }
    finally:
        session.close()
        database.dispose()
