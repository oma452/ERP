"""The one place the service talks to the validation engine.

Every derived endpoint (validation, material requirement, shortage, capacity,
import plan) is computed by ``erp_validation`` from the seed rebuilt out of the
database. Nothing here reimplements a rule.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict

from erp_validation.calendar import ShiftCalendar, continuous_week, double_shift, single_shift
from erp_validation.context import Config
from erp_validation.engine import ValidationResult, run_rules
from erp_validation.models import Seed
from sqlalchemy.orm import Session

from .config import Settings
from .repository import seed_from_db

CALENDARS: Dict[str, "callable"] = {
    "single": single_shift,
    "double": double_shift,
    "continuous": continuous_week,
}


def calendar_named(name: str) -> ShiftCalendar:
    try:
        factory = CALENDARS[name]
    except KeyError:
        raise ValueError(f"unknown calendar {name!r}; choose one of {', '.join(sorted(CALENDARS))}") from None
    return factory()


def build_config(calendar: str = "single", strict: bool = False) -> Config:
    return Config(calendar=calendar_named(calendar), strict=strict)


def run_engine(seed: Seed, calendar: str = "single", strict: bool = False) -> ValidationResult:
    return run_rules(seed, build_config(calendar=calendar, strict=strict))


def run_for_session(
    session: Session, settings: Settings, calendar: str = "single", strict: bool = False
) -> ValidationResult:
    seed = seed_from_db(session, source_path=Path(settings.seed_path))
    return run_engine(seed, calendar=calendar, strict=strict)
