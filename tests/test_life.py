"""Mornings on which something goes wrong, told as a story: meals at 07:00 (2) and 12:00 (1)."""
# ruff: noqa: F811 - the fixtures of the other tests

import copy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from homeassistant.util import dt as dt_util

from custom_components.smart_pet_feeder import plan
from custom_components.smart_pet_feeder.client import CannotConnect, NotSent
from custom_components.smart_pet_feeder.const import DOMAIN

from .test_integration import FakeClient, custom  # noqa: F401
from .test_meal_watch import DAILY, MEALS, NOON, OFF, ON, at, feeder, messages  # noqa: F401
from .test_meals import settle

MINUTE = timedelta(minutes=1)
KEY = f"{DOMAIN}.w"


class House:
    """The feeder with its own plan and clock, the network, Bluetooth and the power."""

    def __init__(self, plan_now):
        self.plan, self.power, self.network, self.ble, self.jam = plan_now, True, True, False, False
        self.behind = timedelta()
        self.now, self.client, self.core = None, None, None
        self.fed = []

    @property
    def online(self):
        return self.power and self.network

    def report(self, dps):
        if self.client and (self.online or (self.power and self.ble)):
            self.client.on_dps(dps)

    def feed(self, portions):
        if self.jam:
            self.report({19: 1})
            return
        self.fed.append((f"{self.now:%H:%M}", portions))
        self.report({4: "feeding"})
        self.report({4: "done"})

    def write(self, dp, value):
        if not self.power:
            raise CannotConnect
        if dp == 1:
            self.plan = value
            self.report({1: value})
        elif dp == 3:
            self.feed(value)

    def tick(self):
        clock = self.now - self.behind
        if self.power:
            on = [meal for meal in plan.decode(self.plan) if meal.enabled]
            for _, portions in plan.due_between(on, clock - MINUTE, clock):
                self.feed(portions)

    def attach(self, client):
        self.client = client
        write = client.write

        def answer(dp, value):
            future = write(dp, value)
            if client.online:
                self.write(dp, value)
            return future

        client.write = answer

    def link(self):
        """Tell Home Assistant which ways are open now."""
        if self.core:
            self.client.online = self.online
            if self.core.lan_connected != self.online:
                self.client.on_connection(self.online)
            if self.core.ble and self.core.ble.connected != (self.ble and self.power):
                self.core.ble.connected = self.ble and self.power
                self.core._handle_ble_connection(self.core.ble.connected)
                if self.core.ble.connected:  # It reports everything after the sign-in.
                    self.client.on_dps({1: self.plan})


async def morning(hass, at, storage, events, by="home_assistant", bluetooth=False, until="12:10", late="30"):
    """Play the events minute by minute. Return what the feeder gave and what Home Assistant knows."""
    events = {when: action.split(", ") for when, action in events.items()}
    house = House(OFF if by == "home_assistant" else ON)
    house.ble = bluetooth
    minute, end = at("06:00"), at(until)
    backup, first, known = None, True, None

    async def ble_write(dp, value):
        if not (house.ble and house.power):
            raise NotSent
        house.write(dp, value)

    def next_events():
        nonlocal minute
        minute += MINUTE
        house.now = minute
        return events.pop(f"{minute:%H:%M}", [])

    def outside(action):
        """What happens without Home Assistant."""
        nonlocal backup
        name, _, value = action.partition(" ")
        if name in ("power", "network", "ble", "jam"):
            setattr(house, name, value == "on")
        elif name == "button":
            house.feed(1)
        elif name == "phone":
            house.plan = {"on": ON, "off": OFF, "empty": "AA=="}[value]
            house.report({1: house.plan})
        elif name == "battery":
            house.report({10: int(value)})
        elif name == "clock":
            house.behind = timedelta(minutes=int(value))
        elif name == "lose":
            storage.pop(KEY)
        elif name == "restore":
            storage[KEY] = copy.deepcopy(backup)
        else:
            return False
        house.link()
        return True

    stored = {} if first else None
    if by == "auto":
        stored = {"giver": "feeder", "synced": ON}
    while minute < end:
        crashed = None
        async with feeder(hass, at, storage, start=f"{minute:%H:%M}", by=by, late=late, stored=stored, online=house.online, confirm=house.attach) as (_, _, eid, entry):
            stored, house.core = None, entry.runtime_data
            if bluetooth:
                house.core.ble = SimpleNamespace(connected=False, write=ble_write)
                house.link()
            await settle(hass)
            running = True
            while running and minute < end:
                now = next_events()
                at(f"{minute:%H:%M}")
                early = [a for a in now if a.startswith("before ")]
                for action in early:
                    outside(action.removeprefix("before "))
                    await settle(hass)
                if house.core._store._data:  # A second has passed since the last step.
                    await house.core.async_save_now()
                house.tick()
                await house.core._async_every_minute(minute)
                await settle(hass)
                at(f"{minute:%H:%M}:15")
                for action in now:
                    if house.core._store._data:
                        await house.core.async_save_now()
                    if action in early or outside(action):
                        pass
                    elif action == "crash":
                        crashed, running = copy.deepcopy(storage[KEY]), False
                    elif action in ("stop", "restart"):
                        await house.core._async_hand_over()
                        running = False
                    elif action == "backup":
                        await house.core.async_save_now()
                        backup = copy.deepcopy(storage[KEY])
                    else:
                        key, value = action.split("=")
                        change = {"meals": [DAILY | {"time": v, "portions": 2} for v in value.split("+") if v] + [NOON]} if key == "meals" else {key: value}
                        hass.config_entries.async_update_entry(entry, options={**entry.options, **change})
                    await settle(hass)
            known = SimpleNamespace(result=house.core.watch.result, missed=[f"{dt_util.as_local(m):%H:%M}" for m in house.core.watch.missed], giver=house.core.giver, feeds=len(house.core.feeds))
            house.client.online = False
            house.client.on_connection(False)
            await settle(hass)
            house.client = None
            house.core.lan_connected = False
            if house.core.ble:
                house.core.ble = None
        house.core = None
        if crashed:
            storage[KEY] = crashed
        off = running is False
        while off and minute < end:
            now = next_events()
            at(f"{minute:%H:%M}")
            house.tick()
            for action in now:
                if action == "start":
                    off = False
                else:
                    outside(action)
            if "restart" in now:
                off = False
    return house, known


# Not known to be missed, but somebody has to look into the bowl.
UNKNOWN = {"the feeder is jammed and the power goes"}
STORIES = {
    # The network and Bluetooth
    "the modem is off, Bluetooth gives": ({"06:50": "network off", "08:00": "network on"}, {"bluetooth": True}, ["07:00 2", "12:00 1"], "given", []),
    "the modem is off for 30 minutes, no Bluetooth": ({"06:50": "network off", "07:20": "network on"}, {}, ["07:20 2", "12:00 1"], "given", []),
    "the modem is off too long": ({"06:50": "network off", "08:00": "network on"}, {}, ["12:00 1"], "given", ["07:00"]),
    "the modem goes off just before the meal": ({"07:00": "before network off", "07:03": "network on"}, {}, ["07:03 2", "12:00 1"], "given", []),
    "the modem goes off just after the meal": ({"07:00": "network off", "07:10": "network on"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "the network comes and goes all morning": ({f"{h:02}:{m:02}": "network " + ("off" if m % 4 else "on") for h in range(6, 12) for m in range(2, 60, 2)} | {"12:02": "network on"}, {}, ["07:04 2", "12:02 1"], "given", []),
    "Bluetooth goes, then the network, then Bluetooth is back": ({"06:40": "ble off", "06:50": "network off", "07:10": "ble on"}, {"bluetooth": True}, ["07:10 2", "12:00 1"], "given", []),
    "both ways off all day": ({"06:50": "network off"}, {"until": "13:00"}, [], "missed", ["07:00", "12:00"]),
    # The power
    "the feeder is unplugged for 20 minutes": ({"06:50": "power off", "07:10": "power on"}, {}, ["07:10 2", "12:00 1"], "given", []),
    "the feeder is unplugged for an hour": ({"06:50": "power off", "07:50": "power on"}, {}, ["12:00 1"], "given", ["07:00"]),
    "the power goes in the whole house for 20 minutes": ({"06:50": "power off, crash", "07:10": "power on, start"}, {}, ["07:10 2", "12:00 1"], "given", []),
    "the power goes in the whole house for an hour": ({"06:50": "power off, crash", "07:50": "power on, start"}, {}, ["12:00 1"], "given", ["07:00"]),
    "the power goes in the minute of the meal": ({"07:00": "power off, crash", "07:10": "power on, start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "the power comes, but the modem needs 10 minutes more": ({"06:50": "power off, network off, crash", "07:05": "power on, start", "07:15": "network on"}, {}, ["07:15 2", "12:00 1"], "given", []),
    "the power goes and comes five times": ({"06:55": "power off, crash", "06:56": "power on, start", "06:58": "power off, crash", "06:59": "power on, start", "07:01": "power off, crash", "07:02": "power on, start", "07:04": "power off, crash", "07:05": "power on, start", "07:07": "power off, crash", "07:08": "power on, start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "the power goes at night and comes at noon": ({"06:10": "power off, crash", "11:58": "power on, start"}, {}, ["12:00 1"], "given", ["07:00"]),
    # Home Assistant
    "restart before the meal": ({"06:55": "stop", "06:57": "start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "restart during the meal": ({"06:58": "stop", "07:03": "start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "restart right after the meal": ({"07:00": "stop", "07:02": "start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "five restarts around the meal": ({"06:54": "stop", "06:55": "start", "06:57": "stop", "06:58": "start", "06:59": "stop", "07:01": "start", "07:02": "stop", "07:03": "start", "07:05": "stop", "07:06": "start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "switched off for the whole day": ({"06:30": "stop"}, {}, ["07:00 2", "12:00 1"], None, []),
    "it freezes and is pulled out": ({"06:50": "crash", "07:10": "start"}, {}, ["07:10 2", "12:00 1"], "given", []),
    "it freezes and stays off": ({"06:50": "crash", "12:05": "start"}, {}, ["12:05 1"], "given", ["07:00"]),
    "it stops while the modem is off": ({"06:40": "network off", "06:45": "stop", "06:55": "network on", "07:10": "start"}, {}, ["07:10 2", "12:00 1"], "given", []),
    "the stored data is lost": ({"06:40": "crash", "06:45": "lose", "06:50": "start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "a backup of the morning is restored": ({"06:10": "backup", "06:20": "stop", "06:30": "restore", "06:35": "start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "a backup from before the meal is restored after it": ({"06:10": "backup", "07:05": "stop", "07:06": "restore", "07:40": "start"}, {}, ["07:00 2", "12:00 1"], "given", ["07:00"]),
    "a backup is restored in which the feeder gave the meals": ({"06:05": "backup", "06:10": "battery 15", "06:20": "crash", "06:25": "restore", "06:30": "start"}, {"by": "auto"}, ["12:00 1"], "given", ["07:00"]),
    "the same with Bluetooth, which shows the plan": ({"06:05": "backup", "06:10": "battery 15", "06:20": "crash", "06:25": "restore", "06:30": "start"}, {"by": "auto", "bluetooth": True}, ["07:00 2", "12:00 1"], "given", []),
    # Nobody can tell what the feeder did meanwhile
    "Home Assistant is off, and the feeder is unplugged": ({"06:40": "stop", "06:50": "power off", "07:20": "power on", "07:40": "start"}, {}, ["12:00 1"], "given", []),
    "the feeder gives the meals and is unplugged": ({"06:50": "power off", "07:20": "power on"}, {"by": "feeder"}, ["12:00 1"], "given", []),
    "the feeder gives the meals and the modem is off": ({"06:50": "network off", "07:20": "network on"}, {"by": "feeder"}, ["07:00 2", "12:00 1"], "given", []),
    # Late meals are not wanted
    "late meals are off, and the network is gone for a minute": ({"07:00": "before network off", "07:01": "network on"}, {"late": "0"}, ["12:00 1"], "given", ["07:00"]),
    "Bluetooth is there, so the late setting does not matter": ({"07:00": "before network off", "07:01": "network on"}, {"late": "0", "bluetooth": True}, ["07:00 2", "12:00 1"], "given", []),
    # Everything at once
    "the feeder is jammed and the power goes": ({"06:50": "jam on", "07:02": "power off, crash", "07:20": "power on, jam off, start"}, {}, ["12:00 1"], "given", []),
    "the modem, the power, the battery and the phone app": ({"06:05": "battery 80", "06:10": "network off", "06:15": "battery 10", "06:20": "phone on", "06:25": "power off, crash", "06:50": "power on, start", "06:55": "network on, battery 10"}, {"by": "auto"}, ["07:00 2", "12:00 1"], "given", []),
    # The feeder does not give
    "the food is jammed": ({"06:50": "jam on", "09:00": "jam off"}, {}, ["12:00 1"], "given", ["07:00"]),
    "the food is jammed all day": ({"06:50": "jam on"}, {}, [], "missed", ["07:00", "12:00"]),
    "the feeder gives the meals and is jammed": ({"06:50": "jam on", "09:00": "jam off"}, {"by": "feeder"}, ["12:00 1"], "given", ["07:00"]),
    # The battery
    "the battery gets low before the meal": ({"06:10": "battery 80", "06:30": "battery 15"}, {"by": "auto"}, ["07:00 2", "12:00 1"], "given", []),
    "the battery gets low in the minute of the meal": ({"06:10": "battery 80", "07:00": "before battery 15"}, {"by": "auto"}, ["07:00 2", "12:00 1"], "given", []),
    "the battery is empty, new ones after 20 minutes": ({"06:10": "battery 80", "06:30": "battery 5", "06:50": "power off", "07:10": "power on, battery 100"}, {"by": "auto"}, ["07:10 2", "12:00 1"], "given", []),
    "the battery is empty, new ones after two hours": ({"06:10": "battery 80", "06:30": "battery 5", "06:50": "power off", "09:00": "power on, battery 100"}, {"by": "auto"}, ["12:00 1"], "given", ["07:00"]),
    "the battery level jumps": ({f"06:{m:02}": f"battery {15 if m % 2 else 95}" for m in range(10, 60)}, {"by": "auto"}, ["07:00 2", "12:00 1"], "given", []),
    "the battery is low and Home Assistant is off": ({"06:10": "battery 5", "06:30": "stop"}, {"by": "auto"}, ["07:00 2", "12:00 1"], None, []),
    # Somebody does something
    "somebody gives food with the button just before": ({"06:58": "button"}, {}, ["06:58 1", "07:00 2", "12:00 1"], "given", []),
    "somebody gives food while the feeder was unreachable": ({"06:50": "network off", "07:05": "network on, button"}, {}, ["07:05 2", "07:05 1", "12:00 1"], "given", []),
    "the phone app switches the plan on": ({"06:30": "phone on"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "the phone app deletes the plan": ({"06:30": "phone empty"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "the phone app switches the plan on while Home Assistant cannot see it": ({"06:20": "network off", "06:30": "phone on", "06:40": "network on"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "the phone app switches the plan on while Home Assistant is off": ({"06:20": "crash", "06:30": "phone on", "06:40": "start"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "the meal is moved to later a minute before": ({"06:59": "meals=07:30"}, {}, ["07:30 2", "12:00 1"], "given", []),
    "the meal is moved to a time in the past": ({"06:59": "meals=06:50"}, {}, ["12:00 1"], "given", []),
    "a meal is added a minute before": ({"06:29": "meals=06:30+07:00"}, {}, ["06:30 2", "07:00 2", "12:00 1"], "given", []),
    "the meal is deleted a minute before": ({"06:59": "meals="}, {}, ["12:00 1"], "given", []),
    "the feeder is chosen a minute before": ({"06:59": "meals_by=feeder"}, {}, ["07:00 2", "12:00 1"], "given", []),
    "Home Assistant is chosen a minute before": ({"06:59": "meals_by=home_assistant"}, {"by": "feeder"}, ["07:00 2", "12:00 1"], "given", []),
    "the choice changes every minute": ({f"{h:02}:{m:02}": f"meals_by={'feeder' if m % 2 else 'home_assistant'}" for h, m in [(6, m) for m in range(50, 60)] + [(7, m) for m in range(10)]}, {}, ["07:00 2", "12:00 1"], "given", []),
}


@pytest.mark.parametrize("name", STORIES)
async def test_story(hass, at, hass_storage, name):
    events, how, fed, result, missed = STORIES[name]
    with patch("custom_components.smart_pet_feeder.feeder.PLAN_CONFIRM_SECONDS", 0.05):
        house, known = await morning(hass, at, hass_storage, events, **how)
    assert [f"{when} {portions}" for when, portions in house.fed] == fed
    assert (known.result, known.missed) == (result, missed)
    assert bool(messages(hass)) == (bool(missed) or name in UNKNOWN)
