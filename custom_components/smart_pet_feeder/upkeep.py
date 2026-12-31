"""Reminds to replace the desiccant and to clean the feeder."""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from typing import TYPE_CHECKING

from homeassistant.components import persistent_notification
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .const import DEFAULT_UPKEEP_DAYS, DOMAIN, UPKEEP

if TYPE_CHECKING:
    from .feeder import Feeder

DAY = timedelta(days=1)


class Upkeep:
    """When each job was last done. The feeder knows nothing about it."""

    def __init__(self, feeder: Feeder) -> None:
        self._feeder = feeder
        # Counting starts with the first run.
        self.done: dict[str, datetime] = dict.fromkeys(UPKEEP, dt_util.utcnow())
        self._told: set[str] = set()

    def load(self, stored: object) -> None:
        """Continue counting. Unreadable dates start again."""
        for job in UPKEEP if isinstance(stored, dict) else ():
            done = dt_util.parse_datetime(str(stored.get(job)))
            if done and done.tzinfo:
                self.done[job] = done

    def as_stored(self) -> dict[str, str]:
        """Return what has to survive a restart."""
        return {job: done.isoformat() for job, done in self.done.items()}

    def days_left(self, job: str) -> int | None:
        """Return the days until the job is due, or None if no reminder is wanted."""
        if not (days := int(self._feeder.option(f"{job}_days", DEFAULT_UPKEEP_DAYS))):
            return None
        left = math.ceil((self.done[job] + days * DAY - dt_util.utcnow()) / DAY)
        return min(max(left, 0), days)

    async def async_done(self, job: str) -> None:
        """Start counting again."""
        self.done[job] = dt_util.utcnow()
        await self._feeder.async_save_now()
        await self.async_look()

    async def async_look(self, _: datetime | None = None) -> None:
        """Notify once about each job that is due."""
        for job in UPKEEP:
            if self.days_left(job) != 0:
                self._dismiss(job)
            elif job not in self._told:
                self._told.add(job)
                await self._feeder.async_notify(f"{job}_due", self._notification(job))
        self._feeder.notify()

    @callback
    def _dismiss(self, job: str) -> None:
        if job in self._told:
            self._told.discard(job)
            persistent_notification.async_dismiss(self._feeder.hass, self._notification(job))

    def _notification(self, job: str) -> str:
        return f"{DOMAIN}_{self._feeder.device_id}_{job}"
