"""Feeding plan (DP 1): 5 bytes per meal: days, hour, minute, portions, enabled."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

EVERY_DAY = 0x7F
# Every meal deleted, as the feeder reports it.
EMPTY = "AA=="
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True, order=True)
class Meal:
    """One meal of the plan."""

    hour: int = 0
    minute: int = 0
    portions: int = 1
    enabled: bool = False
    days: int = EVERY_DAY

    @property
    def day_names(self) -> list[str]:
        """Return the chosen days. Monday is the highest bit."""
        return [day for bit, day in enumerate(DAYS) if self.days & 0x40 >> bit]

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Meal:
        """Read a meal of the list in Home Assistant."""
        hour, minute = (int(part) for part in data["time"].split(":")[:2])
        days = sum(0x40 >> DAYS.index(day) for day in data["days"])
        return cls(hour, minute, int(data["portions"]), data["enabled"], days)

    def as_data(self) -> dict[str, Any]:
        """Return the meal for the list in Home Assistant."""
        return {
            "time": f"{self.hour:02}:{self.minute:02}",
            "portions": self.portions,
            "days": self.day_names,
            "enabled": self.enabled,
        }

    def on(self, day: datetime) -> datetime | None:
        """Return when the meal is due on this day, or None."""
        if not self.enabled or not self.days & 0x40 >> day.weekday():
            return None
        # When the clocks go back, a time comes twice: the first one counts.
        return day.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0, fold=0)


def due_between(meals: list[Meal], start: datetime, end: datetime) -> list[tuple[datetime, int]]:
    """Return time (UTC) and portions of the meals after start, up to and including end.

    The days are those of the time zone of end.
    """
    days = [end - timedelta(days=day) for day in range((end - start).days + 2)]
    due: dict[datetime, int] = {}
    for meal in meals:
        for day in days:
            if (when := meal.on(day)) and start < (when := when.astimezone(UTC)) <= end:
                # The phone app can make two meals for the same time: they are one feeding.
                due[when] = due.get(when, 0) + meal.portions
    return sorted(due.items())


def times_on(meals: list[Meal], day: datetime) -> list[str]:
    """Return the times of the meals of this day."""
    return [f"{when:%H:%M}" for meal in sorted(meals) if (when := meal.on(day))]


def next_meal(meals: list[Meal], now: datetime) -> datetime | None:
    """Return when the next meal is due."""
    times = (meal.on(now + timedelta(days=day)) for meal in meals for day in range(8))
    return min((when for when in times if when and when > now), default=None)


def encode(meals: list[Meal], enabled: bool = True) -> str:
    """Encode the meals, in order of time. With enabled off the feeder skips all of them."""
    raw = b"".join(
        bytes((m.days, m.hour, m.minute, m.portions, m.enabled and enabled)) for m in sorted(meals)
    )
    return base64.b64encode(raw).decode() or EMPTY


def same(first: object, second: object) -> bool:
    """Return whether two plans hold the same meals, in any order."""
    one, two = decode(first), decode(second)
    return one is not None and two is not None and sorted(one) == sorted(two)


def decode(value: object) -> list[Meal] | None:
    """Decode a plan, or return None if the value is not a valid plan."""
    try:
        raw = base64.b64decode(str(value), validate=True)
    except binascii.Error, ValueError:
        return None
    if raw == b"\0":  # Every meal was deleted.
        return []
    if not raw or len(raw) % 5:
        return None
    meals = []
    for i in range(0, len(raw), 5):
        days, hour, minute, portions, enabled = raw[i : i + 5]
        if hour > 23 or minute > 59 or not 1 <= portions <= 16 or enabled > 1:
            return None
        meals.append(Meal(hour, minute, portions, bool(enabled), days))
    return meals
