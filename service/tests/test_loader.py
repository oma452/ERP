"""The loader is idempotent and keeps row identity."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from app import models
from app.loader import load_path, table_counts
from conftest import SEED
from sqlalchemy import func, select


def _count(session, model) -> int:
    return session.execute(select(func.count()).select_from(model)).scalar_one()


def test_first_load_creates_the_whole_seed(seeded_session):
    counts = table_counts(seeded_session)
    assert sum(counts.values()) == 37
    assert _count(seeded_session, models.Item) == 3
    assert _count(seeded_session, models.QCMeasurement) == 3


def test_second_load_creates_nothing(seeded_session):
    before = table_counts(seeded_session)
    report = load_path(seeded_session, SEED.resolve())
    assert report.created == 0
    assert report.updated == 37
    assert table_counts(seeded_session) == before


def test_third_load_is_still_stable(seeded_session):
    load_path(seeded_session, SEED.resolve())
    load_path(seeded_session, SEED.resolve())
    counts = table_counts(seeded_session)
    assert sum(counts.values()) == 37


def test_reload_updates_in_place_and_keeps_the_row(seeded_session, tmp_path: Path):
    quotation_id = seeded_session.execute(select(models.Quotation.id)).scalar_one()

    payload = json.loads(SEED.read_text(encoding="utf-8"))
    payload["commercial_flow"]["quotation"]["rate"] = 6.75
    payload["items"][0]["on_hand"] = 999.0
    edited = tmp_path / "edited_seed.json"
    edited.write_text(json.dumps(payload), encoding="utf-8")

    report = load_path(seeded_session, edited)
    assert report.created == 0
    assert report.updated == 37

    quotation = seeded_session.execute(select(models.Quotation)).scalar_one()
    assert quotation.id == quotation_id
    assert quotation.rate == 6.75
    item = seeded_session.execute(select(models.Item).where(models.Item.code == "RM-FLM-030")).scalar_one()
    assert item.on_hand == 999.0
    assert sum(table_counts(seeded_session).values()) == 37


def test_reload_prunes_a_removed_child(seeded_session, tmp_path: Path):
    payload = json.loads(SEED.read_text(encoding="utf-8"))
    payload["production_flow"]["quality_checkpoint"]["measurements"] = payload["production_flow"][
        "quality_checkpoint"
    ]["measurements"][:2]
    edited = tmp_path / "fewer_measurements.json"
    edited.write_text(json.dumps(payload), encoding="utf-8")

    load_path(seeded_session, edited)
    assert _count(seeded_session, models.QCMeasurement) == 2


def test_loader_rejects_a_broken_seed(seeded_session, tmp_path: Path):
    import pytest
    from app.loader import SeedLoadError

    broken = tmp_path / "broken.json"
    broken.write_text('{"dataset": "x"}', encoding="utf-8")
    with pytest.raises(SeedLoadError):
        load_path(seeded_session, broken)


def test_load_report_serialises(seeded_session):
    report = load_path(seeded_session, SEED.resolve())
    payload = report.as_dict()
    assert payload["created"] == 0
    assert payload["updated"] == 37
    assert payload["tables"]["item"] == 3


def test_renaming_the_dataset_updates_it_in_place(seeded_session, tmp_path: Path):
    payload = json.loads(SEED.read_text(encoding="utf-8"))
    payload["dataset"] = "Shibl Factory Demonstrator (v2)"
    payload["controls"]["posting_policy"] = "No records in this dataset may be posted, ever."
    edited = tmp_path / "renamed.json"
    edited.write_text(json.dumps(payload), encoding="utf-8")

    report = load_path(seeded_session, edited)
    assert report.created == 0
    dataset = seeded_session.execute(select(models.Dataset)).scalar_one()
    assert dataset.name == "Shibl Factory Demonstrator (v2)"
    control = seeded_session.execute(select(models.Control)).scalar_one()
    assert control.posting_policy.endswith("ever.")
    assert _count(seeded_session, models.Dataset) == 1
    assert _count(seeded_session, models.Control) == 1


def test_a_seed_without_a_workstation_master_fails_to_load_cleanly(database):
    """The validator reports REF-003 for this seed; the service must not crash on it."""
    from app.loader import SeedLoadError
    from conftest import REPO_ROOT

    fixture = REPO_ROOT / "validation" / "fixtures" / "factory_seed.json"
    session = database.session()
    try:
        with pytest.raises(SeedLoadError) as excinfo:
            load_path(session, fixture)
        assert "workstation 'PRN-01'" in str(excinfo.value)
        assert "REF-003" in str(excinfo.value)
    finally:
        session.close()
