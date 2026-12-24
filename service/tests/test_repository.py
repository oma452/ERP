"""What is stored is what the engine sees."""
from __future__ import annotations

from app import models
from app.repository import IncompleteDatabase, seed_from_db
from conftest import SEED
from erp_validation.engine import load_seed
from sqlalchemy import update


def test_database_round_trips_to_the_file_seed(seeded_session):
    from_db = seed_from_db(seeded_session, source_path=SEED.resolve())
    from_file = load_seed(SEED.resolve())
    assert from_db == from_file


def test_every_field_of_the_seed_is_persisted(seeded_session):
    seed = seed_from_db(seeded_session, source_path=SEED.resolve())
    assert seed.company.currency == "EGP"
    assert [station.name for station in seed.workstations] == ["PRN-01", "CVR-02", "QC-01"]
    assert seed.workstations[1].minutes_per_day == 600
    assert seed.bom.uom == "Nos"
    assert seed.commercial_flow.sales_order.order_date.isoformat() == "2026-09-15"
    assert seed.production_flow.quality_checkpoint.checked_at.isoformat() == "2026-09-24T09:30:00+02:00"
    assert seed.production_flow.delivery_note.posting_date.isoformat() == "2026-09-25"
    assert seed.controls.roles[2] == "QC Inspector"


def test_engine_sees_edits_made_in_the_database(seeded_session):
    seeded_session.execute(update(models.Item).where(models.Item.code == "RM-INK-BLK").values(on_hand=5.0))
    seeded_session.commit()
    seed = seed_from_db(seeded_session, source_path=SEED.resolve())
    ink = next(item for item in seed.items if item.code == "RM-INK-BLK")
    assert ink.on_hand == 5.0


def test_empty_database_is_reported_clearly(database):
    session = database.session()
    try:
        seed_from_db(session)
    except IncompleteDatabase as exc:
        assert "no dataset record" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("an empty database should not produce a seed")
    finally:
        session.close()
