"""Follows every meal: gives it when that is up to Home Assistant, and checks that it was given.

Time triggers do not run while Home Assistant is off. So every minute looks at all meals since
the last look, and that moment is stored: a meal that fell into a gap is found afterwards.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .client import NotSent
from .const import CONF_LATE_MEALS, DEFAULT_LATE_MEALS, MEALS_BY_HOME_ASSISTANT
from .plan import due_between

if TYPE_CHECKING:
    from .feeder import Feeder

GIVEN, LATE, WAITING, MISSED = RESULTS = ("given", "late", "waiting", "missed")
MINUTE = timedelta(minutes=1)
# A meal counts as missed when no feeding is seen for this long.
ANSWER = timedelta(minutes=5)
# The feeder's own clock may be ahead, but not by more than this.
EARLY = timedelta(minutes=2)
# Older gaps are not looked at.
LOOK_BACK = timedelta(days=1)
KEPT_MISSED = 20


def _moment(text: str) -> datetime:
    return dt_util.parse_datetime(text, raise_on_error=True)


class MealWatch:
    """The last meal that was due, and what became of it."""

    def __init__(self, feeder: Feeder) -> None:
        self._feeder = feeder
        self._checked = dt_util.utcnow()
        # When this run last looked, on a clock that nobody sets.
        self._looked: float | None = None
        self.meal: datetime | None = None
        # None: nobody was looking, so it is not known.
        self.result: str | None = None
        self.missed: deque[datetime] = deque(maxlen=KEPT_MISSED)
        self._portions = 1
        # Home Assistant still has to send the feed command. It is sent at most once.
        self._to_send = False
        self._sent: datetime | None = None
        # Whether the meal is up to Home Assistant.
        self._ours = False
        # Home Assistant gave the meals all the time since this start.
        self._same_giver = False
        # The feeding may have happened unseen.
        self._unsure = False

    def load(self, stored: dict[str, Any], giver: str) -> None:
        """Continue where the last run ended."""
        self._same_giver = giver == MEALS_BY_HOME_ASSISTANT
        if not stored:
            return
        self._checked = _moment(stored["checked"])
        self.meal = stored["meal"] and _moment(stored["meal"])
        self.result = stored["result"]
        self.missed.extend(_moment(meal) for meal in stored["missed"])
        self._portions = stored["portions"]
        self._to_send = stored["to_send"]
        self._ours = stored.get("ours", self._to_send)
        self._unsure = True

    def as_stored(self) -> dict[str, Any]:
        """Return what has to survive a restart."""
        return {
            "checked": self._checked.isoformat(),
            "meal": self.meal and self.meal.isoformat(),
            "result": self.result,
            "missed": [meal.isoformat() for meal in self.missed],
            "portions": self._portions,
            "to_send": self._to_send,
            "ours": self._ours,
        }

    @callback
    def list_changed(self) -> None:
        """Do not treat a new meal as one that was missed earlier."""
        this_minute = dt_util.utcnow().replace(second=0, microsecond=0) - timedelta(seconds=1)
        self._checked = max(self._checked, this_minute)
        if self.result == WAITING and self._to_send:
            meal = dt_util.as_local(self.meal)
            if not due_between(self._feeder.meals, meal - MINUTE, meal):  # Deleted or paused.
                self.result, self._to_send = None, False

    @callback
    def giver_changed(self) -> None:
        """Remember that the feeder gave some of the meals."""
        self._same_giver = False

    @callback
    def connection_changed(self) -> None:
        """A feeding can stay unseen while the feeder is not connected."""
        if not self._feeder.connected and not self._to_send:
            self._unsure = True

    @callback
    def fed(self) -> None:
        """The feeder has started to feed."""
        if self.result == WAITING:
            self.result = LATE if dt_util.now() - self.meal > ANSWER else GIVEN
            self._to_send = False

    async def async_look(self, now: datetime) -> None:
        """Handle every meal since the last look."""
        now = dt_util.as_utc(now)  # Local times jump when the clocks change.
        if self._checked - now > 2 * ANSWER:  # The system clock was ahead, and is right again.
            self._checked = now
        # The clock was behind and is right again. If the feeder gave meals since the start,
        # it may have given those in between.
        looked, self._looked = self._looked, time.monotonic()
        gap = (now - self._checked).total_seconds()
        jumped = looked is not None and gap > self._looked - looked + 2 * 60
        problems: dict[str, list[datetime]] = {}
        due = due_between(
            self._feeder.meals, max(self._checked, now - LOOK_BACK), dt_util.as_local(now)
        )
        self._checked = max(self._checked, now)
        for when, portions in due:
            self._judge(now, problems, over=True)
            self._start(now, when, portions)
            if jumped and not self._same_giver and now - when >= MINUTE:
                self._to_send, self._unsure = False, True
        await self.async_send(now)
        before = self.result
        self._judge(now, problems)
        if problems:
            await self._feeder.async_warn(problems)
        if due or self.result != before:
            self._feeder.changed()

    def _start(self, now: datetime, when: datetime, portions: int) -> None:
        feeder = self._feeder
        self.meal, self._sent = when, None
        self._portions = min(portions, feeder.model.max_portions)
        self._ours = feeder.giver == MEALS_BY_HOME_ASSISTANT
        # If the plan in the feeder may be on, the feeder may give the meal: never give it twice.
        self._to_send = self._ours and feeder.plan_is_off
        self._unsure = not self._to_send and (
            self._ours or not feeder.connected or now - when >= MINUTE
        )
        self.result = WAITING
        early = timedelta() if self._to_send else EARLY
        if feeder.last_feed and feeder.last_feed >= when - early:
            self.result, self._to_send = GIVEN, False

    async def async_send(self, now: datetime) -> None:
        """Send the feed command, unless it is too late or the feeder is not connected."""
        feeder = self._feeder
        if (
            self._to_send
            and feeder.connected
            and not feeder.stopping
            and feeder.giver == MEALS_BY_HOME_ASSISTANT
            and self._in_time(now)
        ):
            # On the disk first: after a power cut, a second command could be a second meal.
            self._to_send, self._sent, self._unsure = False, now, False
            await feeder.async_save_now()
            if not feeder.connected and self.result == WAITING:  # Lost meanwhile, nothing sent.
                self._send_later()
                return
            try:
                await feeder.async_write(feeder.model.feed, self._portions)
            except HomeAssistantError as err:
                # Otherwise it may have arrived. Whether the feeder feeds will show.
                if isinstance(err.__cause__, NotSent) and self.result == WAITING:
                    self._send_later()

    @callback
    def _send_later(self) -> None:
        self._to_send, self._sent = True, None
        self._feeder.changed()

    def _in_time(self, now: datetime) -> bool:
        limit = int(self._feeder.option(CONF_LATE_MEALS, DEFAULT_LATE_MEALS))
        return now - self.meal < max(MINUTE, timedelta(minutes=limit))

    def _judge(
        self, now: datetime, problems: dict[str, list[datetime]], over: bool = False
    ) -> None:
        """Decide about a waiting meal, and add it to the problems if there is one."""
        if self.result != WAITING:
            return
        if self._to_send:
            if not over and self._in_time(now + MINUTE):
                return
            problem = "meal_not_given"
        elif not over and now - (self._sent or self.meal) < ANSWER:
            return
        elif self._unsure:
            self.result = None
            if self._ours:
                problems.setdefault("meal_unknown", []).append(self.meal)
            return
        else:
            problem = "meal_not_seen"
            if not self._ours:
                self._feeder.plan_failed()
        self.result, self._to_send = MISSED, False
        self.missed.append(self.meal)
        problems.setdefault(problem, []).append(self.meal)
