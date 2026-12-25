"""A deliberately simple shift calendar for capacity checks.

The seed carries no calendar of its own, so the engine must be told what
"a working day" means. The defaults are one eight-hour shift, Monday to
Friday, with no holidays. Every capacity number in the report is therefore
conditional on this calendar, and the report says so.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import FrozenSet, Iterable, Tuple

MONDAY = 0
SATURDAY = 5
SUNDAY = 6


@dataclass(frozen=True)
class ShiftCalendar:
    hours_per_shift: float = 8.0
    shifts_per_day: int = 1
    working_days: FrozenSet[int] = field(default_factory=lambda: frozenset({0, 1, 2, 3, 4}))
    holidays: FrozenSet[date] = field(default_factory=frozenset)
    efficiency: float = 1.0
    name: str = "single shift, Mon-Fri"

    def __post_init__(self) -> None:
        # bounded, not merely finite: an unbounded finite value (1e308 hours)
        # is as meaningless as infinity and used to crash report formatting
        if not math.isfinite(self.hours_per_shift) or not 0 < self.hours_per_shift <= 24:
            raise ValueError("hours_per_shift must be a finite number in (0, 24]")
        if not 1 <= self.shifts_per_day <= 4:
            raise ValueError("shifts_per_day must be between 1 and 4")
        if self.hours_per_shift * self.shifts_per_day > 24:
            raise ValueError("hours_per_shift x shifts_per_day must not exceed the 24 hours in a day")
        if not math.isfinite(self.efficiency) or not 0 < self.efficiency <= 1:
            raise ValueError("efficiency must be in (0, 1]")

    # -- properties ---------------------------------------------------------

    @property
    def minutes_per_day(self) -> float:
        return self.hours_per_shift * 60.0 * self.shifts_per_day * self.efficiency

    # -- calendar walking ---------------------------------------------------

    def is_working_day(self, day: date) -> bool:
        return day.weekday() in self.working_days and day not in self.holidays

    def days_between(self, start: date, end: date) -> Tuple[date, ...]:
        """Inclusive range of calendar days from start to end."""
        if end < start:
            return ()
        span = (end - start).days
        return tuple(start + timedelta(days=offset) for offset in range(span + 1))

    def working_days_between(self, start: date, end: date) -> Tuple[date, ...]:
        return tuple(day for day in self.days_between(start, end) if self.is_working_day(day))

    def available_minutes(self, start: date, end: date) -> float:
        return len(self.working_days_between(start, end)) * self.minutes_per_day

    def describe(self) -> str:
        names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        days = ", ".join(names[day] for day in sorted(self.working_days))
        holidays = ""
        if self.holidays:
            holidays = f"; holidays: {', '.join(sorted(day.isoformat() for day in self.holidays))}"
        return (
            f"{self.name}: {self.shifts_per_day} shift(s) x {self.hours_per_shift:g}h "
            f"= {self.minutes_per_day:g} productive min/day on {days}{holidays}"
        )


def single_shift() -> ShiftCalendar:
    return ShiftCalendar()


def double_shift() -> ShiftCalendar:
    return ShiftCalendar(shifts_per_day=2, name="double shift, Mon-Fri")


def continuous_week() -> ShiftCalendar:
    return ShiftCalendar(working_days=frozenset({0, 1, 2, 3, 4, 5, 6}), name="single shift, seven days")


def build(name: str, **kwargs: object) -> ShiftCalendar:
    factories = {
        "single": single_shift,
        "double": double_shift,
        "continuous": continuous_week,
    }
    if name not in factories:
        raise ValueError(f"unknown calendar {name!r}; choose from {', '.join(sorted(factories))}")
    calendar = factories[name]()
    if kwargs:
        calendar = ShiftCalendar(
            hours_per_shift=float(kwargs.get("hours_per_shift", calendar.hours_per_shift)),
            shifts_per_day=int(kwargs.get("shifts_per_day", calendar.shifts_per_day)),
            working_days=calendar.working_days,
            efficiency=float(kwargs.get("efficiency", calendar.efficiency)),
            name=calendar.name,
        )
    return calendar


def calendars() -> Iterable[ShiftCalendar]:
    return (single_shift(), double_shift(), continuous_week())
