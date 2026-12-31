"""Every meal is given once, or noticed: with lost connections, restarts and power cuts."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components import persistent_notification
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.smart_pet_feeder import plan
from custom_components.smart_pet_feeder.const import DOMAIN

from .test_integration import DATA, FakeClient, custom  # noqa: F401
from .test_meals import confirming, settle

DAILY = {"time": "07:00", "portions": 2, "days": list(plan.DAYS), "enabled": True}
NOON = DAILY | {"time": "12:00", "portions": 1}
MEALS = [plan.Meal.from_data(DAILY), plan.Meal.from_data(NOON)]
ON, OFF = plan.encode(MEALS), plan.encode(MEALS, enabled=False)
FEED = (3, 2)


@pytest.fixture
def at(freezer):
    def move(text):
        clock, _, day = text.partition(" ")
        hour, minute, *second = map(int, clock.split(":"))
        when = datetime(2027, 1, 4 + int(day or 0), hour, minute, *second, tzinfo=dt_util.get_default_time_zone())
        freezer.move_to(when)
        return when

    return move


@asynccontextmanager
async def feeder(hass, at, storage, *, start="06:00", online=True, late="30", by="home_assistant", stored=None, meals=(DAILY, NOON), confirm=None):
    """Run the feeder from this moment on. Without stored, a second run continues the first."""
    at(start)
    key = f"{DOMAIN}.w"
    if stored is not None or key not in storage:
        data = {"giver": by, "synced": OFF if by == "home_assistant" else ON} | (stored or {})
        storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}
    if (entry := hass.config_entries.async_get_entry("w")) is None:
        options = {"meals": list(meals), "meals_by": by, "late_meals": late}
        entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="dev", options=options, entry_id="w")
        entry.add_to_hass(hass)
    clients = []
    # At the start the plan that is switched off is written once more. The tests look at the rest.
    data = storage[key]["data"]
    repeated = online and data.get("giver") == "home_assistant" and data.get("synced") == OFF

    def make(*args):
        client = FakeClient(*args)
        client.online = online
        client.start = lambda: client.on_connection(client.online)
        (confirm or confirming)(client)
        clients.append(client)
        return client

    with (
        patch("custom_components.smart_pet_feeder.feeder.FeederClient", make),
        # The time stands still in these tests.
        patch("custom_components.smart_pet_feeder.feeder.AFTER_LAST_MEAL", 0, create=True),
    ):
        assert await hass.config_entries.async_setup("w")
        await settle(hass)
        if repeated and clients[0].writes[:1] == [(1, OFF)]:
            del clients[0].writes[0]

        def eid(platform, key):
            return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"dev_{key}")

        async def look(text):
            await entry.runtime_data.watch.async_look(at(text))
            await settle(hass)
            return hass.states.get(eid("sensor", "meal_result")).state

        yield clients[0], look, eid, entry
        await hass.config_entries.async_unload("w")


def connect(client, online):
    client.online = online
    client.on_connection(online)


def feed(client):
    client.on_dps({4: "feeding"})
    client.on_dps({4: "done"})


def feeds(client):
    return [value for dp, value in client.writes if dp == 3]


def messages(hass):
    return [n["message"] for n in persistent_notification._async_get_or_create_notifications(hass).values()]


async def test_given(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage) as (client, look, eid, _):
        assert await look("06:59") == "unknown"
        assert await look("07:00") == "waiting"
        assert client.writes == [FEED]
        at("07:00:03")
        feed(client)
        assert await look("07:01") == "given"
        assert await look("07:30") == "given"
        state = hass.states.get(eid("sensor", "meal_result"))
        assert "T07:00:00" in state.attributes["meal"] and state.attributes["missed"] == []
        assert client.writes == [FEED] and messages(hass) == []


async def test_command_without_a_feeding(hass, at, hass_storage):
    """The command went out, but the feeder did not feed. It is not sent again."""
    async with feeder(hass, at, hass_storage) as (client, look, eid, _):
        await look("07:00")
        assert await look("07:04") == "waiting"
        assert await look("07:05") == "missed"
        assert messages(hass) == ["No feeding was seen for the 07:00 meal. Check the feeder."]
        assert len(hass.states.get(eid("sensor", "meal_result")).attributes["missed"]) == 1
        connect(client, False)
        connect(client, True)
        await settle(hass)
        await look("07:06")
        assert feeds(client) == [2]
        assert await look("12:00") == "waiting"
        assert feeds(client) == [2, 1]


async def test_late_after_a_lost_connection(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage, online=False) as (client, look, _, _):
        assert await look("07:00") == "waiting"
        assert await look("07:10") == "waiting"
        assert feeds(client) == [] and messages(hass) == []
        at("07:12:30")
        connect(client, True)
        await settle(hass)
        assert feeds(client) == [2]
        connect(client, True)
        await look("07:13")
        assert feeds(client) == [2]
        feed(client)
        assert await look("07:14") == "late"
        assert messages(hass) == []


@pytest.mark.parametrize(("late", "last", "over"), [("0", None, "07:00"), ("15", "07:13", "07:14"), ("30", "07:28", "07:29"), ("60", "07:58", "07:59")])
async def test_too_late(hass, at, hass_storage, late, last, over):
    async with feeder(hass, at, hass_storage, online=False, late=late) as (client, look, _, _):
        if last:
            await look("07:00")
            assert await look(last) == "waiting"
        assert await look(over) == "missed"
        assert messages(hass)[0].startswith("Meals not given: 07:00.")
        connect(client, True)
        await settle(hass)
        await look("08:00")
        assert feeds(client) == []


async def test_fed_by_hand_meanwhile(hass, at, hass_storage):
    """A meal given with the button on the feeder is not given again."""
    async with feeder(hass, at, hass_storage, online=False) as (client, look, _, _):
        await look("07:00")
        at("07:10")
        feed(client)
        connect(client, True)
        await settle(hass)
        assert await look("07:11") == "late"
        assert feeds(client) == []


@pytest.mark.parametrize(("back", "sent", "warned"), [("07:20", [2], []), ("07:45", [], ["07:00"]), ("12:10", [1], ["07:00"]), ("13:00", [], ["07:00, 12:00"])])
async def test_power_cut(hass, at, hass_storage, back, sent, warned):
    """Home Assistant was off without warning, so the plan in the feeder is still off."""
    before = {"watch": {"checked": at("06:30").isoformat(), "meal": None, "result": None, "missed": [], "portions": 1, "to_send": False}}
    async with feeder(hass, at, hass_storage, start=back, stored=before) as (client, look, _, _):
        await look(back)
        assert feeds(client) == sent
        assert [m.split(".")[0] for m in messages(hass)] == [f"Meals not given: {w}" for w in warned]


async def test_power_cut_after_the_command(hass, at, hass_storage):
    """It is not known whether the feeder fed. Never send the command again."""
    before = {"watch": {"checked": at("07:00").isoformat(), "meal": at("07:00").isoformat(), "result": "waiting", "missed": [], "portions": 2, "to_send": False}}
    async with feeder(hass, at, hass_storage, start="07:03", stored=before) as (client, look, _, _):
        assert await look("07:03") == "waiting"
        assert await look("07:06") == "unknown"
        assert client.writes == [] and messages(hass) == []


async def test_restart(hass, at, hass_storage):
    """The feeder gives the meals while Home Assistant is off, and nobody gives one twice."""
    async with feeder(hass, at, hass_storage) as (client, look, eid, entry):
        await look("06:59")
        at("06:59:10")
        (job,) = [j for j in hass._shutdown_jobs if DOMAIN in j.job.target.__module__]
        await job.job.target()
        assert client.writes == [(1, ON)]
        assert hass.states.get(eid("sensor", "meals_by")).state == "feeder"
        client.on_dps({10: 5})
        await settle(hass)
        assert client.writes == [(1, ON)]
    async with feeder(hass, at, hass_storage, start="07:02") as (client, look, eid, _):
        assert client.writes == [(1, OFF)]
        assert hass.states.get(eid("sensor", "meals_by")).state == "home_assistant"
        assert await look("07:03") == "waiting"
        assert await look("07:10") == "unknown"
        assert client.writes == [(1, OFF)] and messages(hass) == []
        await look("12:00")
        assert feeds(client) == [1]


@pytest.mark.parametrize(("by", "result", "sent"), [("feeder", "unknown", []), ("home_assistant", "waiting", [2])])
async def test_clock_jumps_after_a_restart(hass, at, hass_storage, monkeypatch, by, result, sent):
    """Started with an old time: after a hand-over the feeder may have given the meal in the gap."""
    stored = {"giver": by, "synced": ON if by == "feeder" else OFF}
    async with feeder(hass, at, hass_storage, start="06:50", stored=stored) as (client, look, _, _):
        monkeypatch.setattr("custom_components.smart_pet_feeder.meal_watch.time.monotonic", lambda: 1.0)
        await look("06:51")
        assert await look("07:10") == result
        assert feeds(client) == sent and len(messages(hass)) == (by == "feeder")


async def test_automatic_takes_the_meals_back(hass, at, hass_storage):
    """The battery is not reported after a restart, but the decision is remembered."""
    stored = {"giver": "feeder", "synced": ON, "decided": "home_assistant"}
    async with feeder(hass, at, hass_storage, by="auto", stored=stored) as (client, _, _, entry):
        assert client.writes == [(1, OFF)]
        assert entry.runtime_data.giver == "home_assistant"


async def test_unconfirmed_hand_over(hass, at, hass_storage):
    """The feeder may have switched its plan on: write it again, or a meal comes twice."""
    async with feeder(hass, at, hass_storage) as (client, _, _, entry):
        del client.write
        with patch("custom_components.smart_pet_feeder.feeder.HAND_OVER_SECONDS", 0):
            await entry.runtime_data._async_hand_over()
        entry.runtime_data.stopping = False
        assert entry.runtime_data.giver == "home_assistant"
        confirming(client)
        entry.runtime_data._async_sync_soon()
        await settle(hass)
        assert client.writes[-1] == (1, OFF)


async def test_power_cut_after_an_unconfirmed_hand_over(hass, at, hass_storage):
    """The feeder may have given the meal, so it is not given late."""
    before = {"checked": at("06:59").isoformat(), "meal": None, "result": None, "missed": [], "portions": 1, "to_send": False}
    stored = {"synced": None, "watch": before}
    async with feeder(hass, at, hass_storage, start="07:10", stored=stored) as (client, look, _, _):
        assert await look("07:11") == "unknown"
        assert feeds(client) == []
        assert messages(hass)[0].startswith("It is not known whether the 07:00 meal was given.")


async def test_clocks_go_back(hass, freezer, hass_storage):
    """02:30 comes twice in that night. The meal does not."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    night = datetime(2027, 10, 31, 0, 20, tzinfo=dt_util.UTC)

    def at(minutes):
        freezer.move_to(night + timedelta(minutes=int(minutes)))
        return night + timedelta(minutes=int(minutes))

    async with feeder(hass, at, hass_storage, start="0") as (client, look, _, entry):
        meals = [DAILY | {"time": "02:30"}]
        hass.config_entries.async_update_entry(entry, options={**entry.options, "meals": meals})
        await settle(hass)
        for minute in range(1, 91):
            await look(str(minute))
            if minute == 10:
                feed(client)
        assert feeds(client) == [2]


async def test_no_change_close_to_a_meal(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage, by="auto", stored={"giver": "feeder", "synced": ON}) as (client, _, _, entry):
        for when in ("06:59:45", "07:00:50"):
            at(when)
            client.on_dps({10: 5})
            await settle(hass)
            assert client.writes == []
        await entry.runtime_data._async_every_minute(at("07:02"))
        await settle(hass)
        assert client.writes == [(1, OFF)]


@pytest.mark.parametrize(("online", "result"), [(True, "missed"), (False, "unknown")])
async def test_the_feeder_gives(hass, at, hass_storage, online, result):
    """Its meals are followed too. Without a connection nobody can tell."""
    async with feeder(hass, at, hass_storage, by="feeder", online=online) as (client, look, _, _):
        at("06:59:30")
        feed(client)
        assert await look("07:00") == "given"
        assert await look("12:00") == "waiting"
        assert await look("12:05") == result
        assert client.writes == [] and len(messages(hass)) == (result == "missed")


async def test_new_meal_in_the_past(hass, at, hass_storage):
    """A meal added after its time is for the next day."""
    async with feeder(hass, at, hass_storage) as (client, look, _, entry):
        await look("08:00")
        at("08:20:30")
        meals = [DAILY, DAILY | {"time": "08:10"}, NOON]
        hass.config_entries.async_update_entry(entry, options={**entry.options, "meals": meals})
        await settle(hass)
        await look("08:21")
        assert feeds(client) == []


async def test_wrong_system_clock(hass, at, hass_storage):
    """A small computer can start with an old time, and jump to the right one."""
    async with feeder(hass, at, hass_storage) as (client, look, _, _):
        await look("07:00")
        at("07:00:03")
        feed(client)
        for when in ("07:01", "06:20", "06:21", "07:02", "07:03"):
            await look(when)
        assert feeds(client) == [2]
        assert await look("12:00") == "waiting"
        assert feeds(client) == [2, 1]


def test_due_between():
    zone = dt_util.get_time_zone("Europe/Berlin")
    late, monday = plan.Meal(23, 30, 1, True), plan.Meal(6, 0, 2, True, 0x40)
    start, end = datetime(2027, 1, 3, 23, 0, tzinfo=zone), datetime(2027, 1, 4, 6, 0, tzinfo=zone)
    assert plan.due_between([monday, late], start, end) == [(datetime(2027, 1, 3, 23, 30, tzinfo=zone), 1), (end, 2)]
    assert plan.due_between([monday, late], end, end) == []
    assert plan.due_between([monday, late], end + timedelta(minutes=5), end) == []


async def test_unload_hands_over(hass, at, hass_storage):
    """Disabled or removed: the feeder has to go on by itself."""
    async with feeder(hass, at, hass_storage) as (client, look, _, entry):
        await look("07:00")
        at("07:00:20")
        await hass.config_entries.async_unload(entry.entry_id)
        assert client.writes == [FEED, (1, ON)]
        await hass.config_entries.async_setup(entry.entry_id)
        await settle(hass)


async def test_saved_before_the_command(hass, at, hass_storage):
    """A power cut right after the command must not lead to a second one."""
    async with feeder(hass, at, hass_storage) as (client, look, _, entry):
        write, disk = client.write, []

        def seen(dp, value):
            disk.append((dp, hass_storage[f"{DOMAIN}.w"]["data"]))
            return write(dp, value)

        client.write = seen
        await look("07:00")
        ((dp, data),) = disk
        assert dp == 3 and data["watch"]["result"] == "waiting" and not data["watch"]["to_send"]
        at("07:02")
        await entry.runtime_data._async_hand_over()
        dp, data = disk[-1]
        assert dp == 1 and data["synced"] is None


async def test_connection_lost_while_feeding(hass, at, hass_storage):
    """The next feeding is a new one, also if the end of this one was not seen."""
    async with feeder(hass, at, hass_storage) as (client, look, _, _):
        await look("07:00")
        client.on_dps({4: "feeding"})
        connect(client, False)
        connect(client, True)
        await settle(hass)
        assert await look("12:00") == "waiting"
        client.on_dps({4: "feeding"})
        assert await look("12:01") == "given"


async def test_deleted_while_waiting(hass, at, hass_storage):
    """A meal that waits for the connection is not given once it is deleted."""
    async with feeder(hass, at, hass_storage, online=False) as (client, look, _, entry):
        assert await look("07:00") == "waiting"
        hass.config_entries.async_update_entry(entry, options={**entry.options, "meals": [NOON]})
        connect(client, True)
        await settle(hass)
        assert await look("07:05") == "unknown"
        assert feeds(client) == [] and messages(hass) == []
