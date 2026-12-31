"""Days full of lost connections, restarts and power cuts. No meal comes twice or vanishes unnoticed."""

from collections import Counter
from concurrent.futures import Future
import copy
from datetime import datetime, timedelta
import os
import random
from unittest.mock import patch

import pytest

from homeassistant.util import dt as dt_util

from custom_components.smart_pet_feeder import plan
from custom_components.smart_pet_feeder.const import DOMAIN

from .test_integration import FakeClient, custom  # noqa: F401
from .test_meal_watch import DAILY, NOON, feeder, settle

EVENING = DAILY | {"time": "18:00", "portions": 3}
MEALS = [plan.Meal.from_data(meal) for meal in (DAILY, NOON, EVENING)]
MINUTE = timedelta(minutes=1)
DAYS = 3


class World:
    """The feeder itself: it keeps its plan and its clock, whatever Home Assistant does."""

    def __init__(self, loop, rng, now):
        self.loop, self.rng, self.now = loop, rng, now
        self.plan_on = False
        self.given = Counter()
        self.hidden = set()
        self.online = True
        self.client = None
        self.log = []
        self.ticked = None

    def note(self, text):
        self.log.append(f"{self.now.astimezone(dt_util.UTC):%d %H:%M} {text}")

    def last_meal(self):
        return plan.due_between(MEALS, self.now - timedelta(days=1), self.now)[-1][0]

    def feed(self):
        meal = self.last_meal()
        self.given[meal] += 1
        self.note(f"feeds for {meal:%d %H:%M}")
        if self.client and self.online and self.rng.random() > 0.1:
            self.client.on_dps({4: "feeding"})
            if self.rng.random() > 0.1:
                self.client.on_dps({4: "done"})
        else:
            self.hidden.add(meal)

    def tick(self):
        new, self.ticked = self.ticked != self.now, self.now
        if new and self.plan_on and plan.due_between(MEALS, self.now - MINUTE, self.now):
            self.feed()

    def attach(self, client):
        self.client = client
        client.online = self.online

        def write(dp, value):
            sent = FakeClient.write(client, dp, value)
            if sent.exception():
                return sent
            # The answer of the feeder comes first: nobody waits for it in these tests.
            future = Future()
            self.loop.call_soon(self.loop.call_soon, future.set_result, None)
            self.note(f"write {dp} online={client.online}")
            if self.rng.random() < 0.05:  # Lost on the way.
                return future
            if dp == 1:
                self.plan_on = any(meal.enabled for meal in plan.decode(value))
                self.note(f"plan on={self.plan_on}")
                if self.rng.random() > 0.1:
                    client.on_dps({1: value})
            elif dp == 3:
                self.feed()
            return future

        client.write = write


@pytest.mark.parametrize("seed", range(int(os.environ.get("CHAOS_FROM", 0)), int(os.environ.get("CHAOS_TO", 12))))
async def test_chaos(hass, freezer, hass_storage, seed):
    rng = random.Random(seed)
    hass.loop.set_debug(False)
    begin = datetime(2027, 1, 4, 6, 0, tzinfo=dt_util.get_default_time_zone())
    end = begin + timedelta(days=DAYS)
    world = World(hass.loop, rng, begin)
    key = f"{DOMAIN}.w"
    results = {}
    starts = [begin]

    def at(_):
        freezer.move_to(world.now)
        return world.now

    def step():
        """Every minute around a meal, larger steps far from one."""
        near = plan.due_between(MEALS, world.now - 40 * MINUTE, world.now + 9 * MINUTE)
        world.now += MINUTE if near else 8 * MINUTE

    real_init = FakeClient.__init__

    def init(self, *args):
        real_init(self, *args)
        world.attach(self)

    options = {"meals": [DAILY, NOON, EVENING]}
    off = plan.encode(MEALS, enabled=False)
    stored = {"synced": off}
    with (
        patch.object(FakeClient, "__init__", init),
        patch("tests.test_meal_watch.confirming", lambda client: None),
        patch("custom_components.smart_pet_feeder.feeder.PLAN_CONFIRM_SECONDS", 0),
    ):
        while world.now < end:
            saved = None
            async with feeder(hass, at, hass_storage, online=world.online, stored=stored, meals=options["meals"]) as (_, _, _, entry):
                stored, running = None, entry.runtime_data
                while world.now < end:
                    freezer.move_to(world.now)
                    if running._store._data:  # A second has passed since the last step.
                        await running.async_save_now()
                    if rng.random() < 0.5:
                        world.tick()
                        await running._async_every_minute(world.now)
                    else:
                        await running._async_every_minute(world.now)
                        world.tick()
                    crash = rng.random() < (0.15 if plan.due_between(MEALS, world.now - MINUTE, world.now) else 0.01)
                    await settle(hass)
                    if crash:  # What was written less than a second ago is lost.
                        saved = copy.deepcopy(hass_storage[key])
                    if running.watch.meal:
                        results[dt_util.as_utc(running.watch.meal)] = running.watch.result
                    if crash:
                        world.note(f"power cut, disk: {saved['data']}")
                        world.client.online = False
                        world.client.on_connection(False)
                        await settle(hass)
                        break
                    if rng.random() < 0.02:
                        freezer.move_to(world.now + timedelta(seconds=15))
                        world.note("restart")
                        await running._async_hand_over()
                        break
                    if rng.random() < 0.05:
                        freezer.move_to(world.now + timedelta(seconds=rng.randrange(5, 50)))
                        world.online = world.client.online = not world.online
                        world.client.on_connection(world.online)
                        await settle(hass)
                    world.note(f"{running.giver} synced={plan.decode(running._synced) and plan.decode(running._synced)[0].enabled} result={running.watch.result} connected={running.connected}")
                    step()
                missed = {dt_util.as_utc(meal) for meal in running.watch.missed}
            world.client = None
            if saved:
                hass_storage[key] = saved
            starts.append(world.now)
            for _ in range(rng.choice((1, 2, 20, 90))):
                world.now += MINUTE
                world.tick()

    due = [meal for meal, _ in plan.due_between(MEALS, begin, end - timedelta(hours=2))]
    twice = [str(meal) for meal in due if world.given[meal] > 1]
    wrong = [str(meal) for meal in due if not world.given[meal] and results.get(meal) in ("given", "late", "waiting")]
    false_alarm = [str(meal) for meal in missed if world.given[meal] and meal not in world.hidden]
    print("\n".join(world.log[-250:]))
    print("SONUC", seed, len(due), sum(1 for meal in due if world.given[meal]), len(starts), len(missed))
    assert (twice, wrong, false_alarm) == ([], [], [])
