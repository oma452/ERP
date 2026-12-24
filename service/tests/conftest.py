"""Test harness: one SQLite database per test, the real seed loaded into it."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SERVICE_ROOT.parent
SEED = REPO_ROOT / "demo" / "factory_seed.json"

if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import Settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.loader import load_path  # noqa: E402
from app.main import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'factory.db'}",
        seed_path=SEED.resolve(),
        auto_seed=True,
    )


@pytest.fixture()
def client(settings: Settings) -> TestClient:
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def database(settings: Settings) -> Database:
    instance = Database(settings.database_url)
    instance.create_all()
    yield instance
    instance.dispose()


@pytest.fixture()
def seeded_session(database: Database):
    session = database.session()
    load_path(session, SEED.resolve())
    yield session
    session.close()


@pytest.fixture()
def seed_payload() -> dict:
    return json.loads(SEED.read_text(encoding="utf-8"))
