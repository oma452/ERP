"""Runtime configuration, all of it from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

#: service/app/config.py -> service/app -> service -> repository root
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SEED = REPO_ROOT / "demo" / "factory_seed.json"


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    database_url: str
    seed_path: Path
    auto_seed: bool
    query_max_rows: int = 100
    query_timeout_ms: int = 2000
    app_name: str = "Shibl Factory API"
    version: str = "1.0.0"

    @classmethod
    def from_env(cls) -> "Settings":
        seed = os.environ.get("ERP_SEED_PATH")
        return cls(
            database_url=os.environ.get("ERP_DATABASE_URL", "sqlite:///./factory.db"),
            seed_path=Path(seed).resolve() if seed else DEFAULT_SEED,
            auto_seed=_flag("ERP_AUTO_SEED", True),
            query_max_rows=int(os.environ.get("ERP_QUERY_MAX_ROWS", "100")),
            query_timeout_ms=int(os.environ.get("ERP_QUERY_TIMEOUT_MS", "2000")),
        )

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


def get_settings() -> Settings:
    return Settings.from_env()
