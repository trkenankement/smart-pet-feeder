"""The list of meals, and who gives them."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.smart_pet_feeder import plan
from custom_components.smart_pet_feeder.const import DOMAIN

from .test_integration import DATA, custom, running  # noqa: F401

EVERY = ["Every day"]
SEVEN = {"time": "07:00", "portions": 2, "off": [], "days": ["Mon"]}
STORED = {"time": "07:00", "portions": 2, "days": ["mon"], "enabled": True}
MEAL = plan.Meal(7, 0, 2, True, 0x40)
ON, OFF = plan.encode([MEAL]), plan.encode([MEAL], enabled=False)


def sub(data, title="x"):
    return {"data": data, "subentry_type": "meal", "title": title, "unique_id": None}


def confirming(client):
    """Let the feeder report a written plan back."""
    write = client.write

    def answer(dp, value):
        future = write(dp, value)
        if dp == 1 and client.online:
            client.on_dps({1: value})
        return future

    client.write = answer


async def settle(hass):
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
async def setup(hass):
    async with running(hass, DATA) as (entry, client, eid):
        confirming(client)
        yield entry, client, eid


async def save(hass, entry, *meals):
    """Open the list, replace it with these meals and save."""
    flows = hass.config_entries.subentries
    result = await flows.async_init((entry.entry_id, "meal"), context={"source": "user"})
    result = await flows.async_configure(result["flow_id"], {"meals": list(meals)})
    await settle(hass)
    return result


async def shown(hass, entry):
    """Return the rows of the list."""
    flows = hass.config_entries.subentries
    result = await flows.async_init((entry.entry_id, "meal"), context={"source": "user"})
    flows.async_abort(result["flow_id"])
    (key,) = result["data_schema"].schema
    return key.description["suggested_value"]


async def choose(hass, entry, meals_by, limit="20"):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    data = {"meals_by": meals_by, "battery_limit": limit}
    result = await hass.config_entries.options.async_configure(result["flow_id"], data)
    assert result["type"] == "create_entry"
    await settle(hass)


async def test_list(hass, setup):
    """Adding, changing and deleting a meal reaches the feeder by itself."""
    entry, client, eid = setup
    assert client.writes == [] and await shown(hass, entry) == []
    result = await save(hass, entry, SEVEN)
    assert result["type"] == "abort" and result["reason"] == "saved"
    assert not entry.subentries
    assert entry.options["meals"] == [STORED]
    assert await shown(hass, entry) == [SEVEN]
    assert client.writes == [(1, ON)]
    assert hass.states.get(eid("sensor", "meals_by")).state == "feeder"
    when = dt_util.parse_datetime(hass.states.get(eid("sensor", "next_meal")).state)
    when = dt_util.as_local(when)
    assert (when.weekday(), when.hour) == (0, 7)

    await save(hass, entry, SEVEN)
    assert len(client.writes) == 1

    changed = SEVEN | {"days": EVERY, "off": ["Off"]}
    early = SEVEN | {"time": "02:30", "days": ["Sun", "Sat"]}
    await save(hass, entry, changed, early)
    assert await shown(hass, entry) == [early | {"days": ["Sat", "Sun"]}, changed]
    meals = [plan.Meal(2, 30, 2, True, 0x03), plan.Meal(7, 0, 2, False)]
    assert client.writes[1:] == [(1, plan.encode(meals))]
    await save(hass, entry, changed)
    assert hass.states.get(eid("sensor", "next_meal")).state == "unknown"

    await save(hass, entry)
    assert client.writes[3:] == [(1, "AA==")]


@pytest.mark.parametrize(
    ("meals", "error"),
    [
        ([SEVEN | {"days": []}], "no_days"),
        ([SEVEN | {"days": ["Every day", "Mon"]}], "every_day"),
        ([SEVEN, SEVEN | {"days": EVERY}], "same_time"),
        ([SEVEN | {"time": ""}], "no_time"),
        ([SEVEN | {"time": f"{hour:02}:00"} for hour in range(11)], "too_many"),
    ],
)
async def test_mistakes(hass, setup, meals, error):
    """A mistake keeps the window open, and the next try is saved."""
    entry, client, _ = setup
    result = await save(hass, entry, *meals)
    assert result["errors"] == {"base": error}
    assert client.writes == [] and "meals" not in entry.options
    flows = hass.config_entries.subentries
    result = await flows.async_configure(result["flow_id"], {"meals": [SEVEN]})
    assert result["reason"] == "saved"


async def test_turkish(hass, setup):
    entry, _, _ = setup
    hass.config.language = "tr"
    await save(hass, entry, SEVEN | {"days": ["Pzt"], "off": ["Kapalı"]})
    assert entry.options["meals"] == [STORED | {"enabled": False}]
    hass.config.language = "en"
    assert await shown(hass, entry) == [SEVEN | {"off": ["Off"]}]


async def test_settings_keep_the_list(hass, setup):
    entry, _, _ = setup
    await save(hass, entry, SEVEN)
    await choose(hass, entry, "feeder", "30")
    late = {"late_meals": "30", "desiccant_days": "30", "cleaning_days": "30"}
    assert entry.options == {"meals": [STORED], "meals_by": "feeder", "battery_limit": "30"} | late
    await save(hass, entry)
    assert entry.options == {"meals": [], "meals_by": "feeder", "battery_limit": "30"} | late


async def test_update_from_beta(hass, hass_storage):
    """Meals that were subentries move to the list. The plan in the feeder stays off."""
    hass_storage[f"{DOMAIN}.old"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.old",
        "data": {"giver": "home_assistant", "synced": OFF},
    }
    old = [sub(STORED | {"time": "07:00:00"})]
    options = {"meals_by": "auto", "battery_limit": "20"}
    # This feeder confirms nothing.
    with patch("custom_components.smart_pet_feeder.feeder.PLAN_CONFIRM_SECONDS", 0.05):
        async with running(
            hass, DATA, entry_id="old", subentries_data=old, options=options
        ) as (entry, client, _):
            await settle(hass)
            assert not entry.subentries
            assert entry.options == options | {"meals": [STORED]}
            client.on_dps({10: 0})
            await settle(hass)
            assert entry.runtime_data.giver == "home_assistant"
            assert set(client.writes) == {(1, OFF)}


async def test_offline_change_is_sent_after_connecting(hass, setup):
    entry, client, eid = setup
    client.online = False
    client.on_connection(False)
    await save(hass, entry, SEVEN)
    assert client.writes == []
    assert hass.states.get(eid("sensor", "meals_by")).state == "pending"
    client.online = True
    client.on_connection(True)
    await settle(hass)
    assert client.writes == [(1, ON)]
    assert hass.states.get(eid("sensor", "meals_by")).state == "feeder"


async def test_phone_app(hass, setup):
    """A plan changed in the phone app replaces the list, and is not written back."""
    entry, client, _ = setup
    other = plan.Meal(9, 30, 1, True)
    client.on_dps({1: plan.encode([MEAL, other])})
    await settle(hass)
    second = STORED | {"time": "09:30", "portions": 1, "days": list(plan.DAYS)}
    assert entry.options["meals"] == [STORED, second]
    client.on_dps({1: ON})
    await settle(hass)
    assert entry.options["meals"] == [STORED]
    client.on_dps({1: "bad"})
    client.on_dps({1: ON})
    await settle(hass)
    assert entry.options["meals"] == [STORED] and client.writes == []


async def test_home_assistant_gives_the_meals(hass, setup, freezer):
    entry, client, eid = setup
    look = entry.runtime_data.watch.async_look
    monday = datetime(2027, 1, 4, 7, 0, tzinfo=dt_util.get_default_time_zone())
    freezer.move_to(monday - timedelta(hours=1))
    await save(hass, entry, SEVEN)
    freezer.move_to(monday)
    await look(monday)
    assert client.writes == [(1, ON)]
    freezer.move_to(monday + timedelta(hours=1))
    await choose(hass, entry, "home_assistant")
    assert client.writes[1:] == [(1, OFF)]
    assert hass.states.get(eid("sensor", "meals_by")).state == "home_assistant"
    for other in (timedelta(days=1), timedelta(days=6), timedelta(days=7, seconds=-1)):
        await look(monday + other)
    assert client.writes[2:] == []
    await look(monday + timedelta(days=7))
    assert client.writes[2:] == [(3, 2)]

    # The phone app turns the plan on again: it would give every meal twice.
    client.on_dps({1: ON})
    await settle(hass)
    assert client.writes[3:] == [(1, OFF)]
    await choose(hass, entry, "feeder")
    assert client.writes[4:] == [(1, ON)]


async def test_automatic(hass, setup):
    """The battery level decides, with a gap between the two limits."""
    entry, client, eid = setup
    await save(hass, entry, SEVEN)
    for dps, giver in (
        ({10: 81}, "feeder"),
        ({10: 20}, "feeder"),
        ({10: 19}, "home_assistant"),
        ({10: 29}, "home_assistant"),
        ({10: 30}, "feeder"),
        ({10: 25}, "feeder"),
        ({19: 16}, "home_assistant"),
        ({19: 0}, "home_assistant"),
        ({10: 80}, "feeder"),
        ({19: 1}, "feeder"),
        ({10: 0}, "home_assistant"),
    ):
        client.on_dps(dps)
        await settle(hass)
        assert hass.states.get(eid("sensor", "meals_by")).state == giver, dps
    assert [value for _, value in client.writes] == [ON, OFF, ON, OFF, ON, OFF]
    await choose(hass, entry, "auto", "40")
    client.on_dps({10: 49})
    await settle(hass)
    assert entry.runtime_data.giver == "home_assistant"
    await choose(hass, entry, "auto", "50")
    client.on_dps({10: 55})
    await settle(hass)
    assert entry.runtime_data.giver == "home_assistant"
    client.on_dps({10: 60})
    await settle(hass)
    assert entry.runtime_data.giver == "feeder"


async def test_unconfirmed_change(hass, setup):
    """Without an answer the feeder stays the one that gives the meals."""
    entry, client, eid = setup
    await save(hass, entry, SEVEN)
    del client.write
    with patch("custom_components.smart_pet_feeder.feeder.PLAN_CONFIRM_SECONDS", 0.01):
        await choose(hass, entry, "home_assistant")
    assert client.writes == [(1, ON), (1, OFF)]
    assert entry.runtime_data.giver == "feeder"
    assert hass.states.get(eid("sensor", "meals_by")).state == "pending"
    confirming(client)
    client.on_connection(True)
    await settle(hass)
    assert entry.runtime_data.giver == "home_assistant"


async def test_restart_keeps_who_gives(hass, setup, hass_storage):
    entry, client, _ = setup
    await save(hass, entry, SEVEN)
    client.on_dps({10: 5})
    await settle(hass)
    entry.runtime_data.lan_connected = False  # A power cut: no hand-over.
    await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert entry.runtime_data.giver == "home_assistant"
    assert not entry.runtime_data.plan_pending


async def test_update_from_1_0(hass, hass_storage):
    """The old plan becomes the list, nothing is written, old entities go."""
    meals = [
        {"hour": 7, "minute": 0, "portions": 2, "enabled": True, "days": 0x40},
        {"hour": 0, "minute": 0, "portions": 1, "enabled": False, "days": 0x7F},
    ]
    hass_storage[f"{DOMAIN}.old"] = {"version": 1, "minor_version": 1, "key": f"{DOMAIN}.old", "data": {"meals": meals, "mode": "auto"}}
    registry = er.async_get(hass)
    old = [
        registry.async_get_or_create(domain, DOMAIN, f"dev_{key}").entity_id
        for domain, key in (("switch", "meal_10"), ("time", "meal_time_1"), ("button", "send_plan"), ("switch", "voice_play"), ("sensor", "voice_file"))
    ]
    with patch.object(er, "async_entries_for_config_entry", side_effect=lambda r, _: [r.async_get(e) for e in old]):
        async with running(hass, DATA, entry_id="old") as (entry, client, eid):
            await settle(hass)
            assert entry.options["meals"] == [STORED]
            assert client.writes == []
            assert not any(registry.async_get(entity) for entity in old)
            assert eid("sensor", "meals_by")
            client.on_dps({1: ON})
            await settle(hass)
            assert entry.options["meals"] == [STORED]


async def test_removing_deletes_what_was_stored(hass, hass_storage):
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, entry_id="old")
    entry.add_to_hass(hass)
    hass_storage[f"{DOMAIN}.old"] = {"version": 1, "minor_version": 1, "key": f"{DOMAIN}.old", "data": {}}
    await hass.config_entries.async_remove(entry.entry_id)
    assert f"{DOMAIN}.old" not in hass_storage


async def test_meal_clock(hass, setup, freezer):
    entry, client, _ = setup
    await save(hass, entry, SEVEN | {"days": EVERY, "portions": 3})
    await choose(hass, entry, "home_assistant")
    seven = (dt_util.now() + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0)
    for when in (seven - timedelta(seconds=30), seven + timedelta(seconds=0.6)):
        freezer.move_to(when)
        async_fire_time_changed(hass, when)
        await settle(hass)
    assert client.writes[2:] == [(3, 3)]


async def test_lists_for_dashboards(hass, hass_storage, freezer):
    """The meals of the day and the last feedings are kept, also those of 1.1."""
    await hass.config.async_set_time_zone("Europe/Istanbul")
    freezer.move_to("2026-12-31T10:00:00+03:00")  # A Thursday.
    entry_id = "lists"
    old = "2026-12-31T04:00:09+00:00"
    friday = {"time": "06:00", "portions": 1, "days": ["fri"], "enabled": True}
    paused = {"time": "08:00", "portions": 1, "days": list(plan.DAYS), "enabled": False}
    daily = {"time": "11:00", "portions": 1, "days": list(plan.DAYS), "enabled": True}
    options = {"meals": [friday, daily, paused]}
    synced = plan.encode([plan.Meal.from_data(meal) for meal in options["meals"]])
    hass_storage[f"{DOMAIN}.{entry_id}"] = {
        "version": 1, "minor_version": 1, "key": f"{DOMAIN}.{entry_id}",
        "data": {"last_feed": old, "synced": synced},
    }  # fmt: skip
    async with running(hass, DATA, options=options, entry_id=entry_id) as (_, client, eid):

        def lists():
            return (
                hass.states.get(eid("sensor", "next_meal")).attributes["today"],
                hass.states.get(eid("sensor", "last_feed")).attributes["recent"],
            )

        assert lists() == (["11:00"], ["2026-12-31T07:00:09+03:00"])
        client.on_dps({4: "feeding"})
        await hass.async_block_till_done()
        assert lists()[1] == ["2026-12-31T07:00:09+03:00", "2026-12-31T10:00:00+03:00"]
        freezer.move_to("2027-01-01T00:00:00+03:00")
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert lists()[0] == ["06:00", "11:00"]
    assert len(hass_storage[f"{DOMAIN}.{entry_id}"]["data"]["feeds"]) == 2


async def test_stored_values_without_a_connection(hass, hass_storage):
    """After a restart the stored values are shown before the feeder answers."""
    entry_id = "offline"
    hass_storage[f"{DOMAIN}.{entry_id}"] = {
        "version": 1, "minor_version": 1, "key": f"{DOMAIN}.{entry_id}",
        "data": {"giver": "home_assistant", "feeds": ["2026-12-31T04:00:09+00:00"], "mode": "network"},
    }  # fmt: skip
    with patch("tests.test_integration.FakeClient.start"):
        async with running(hass, DATA, options={"meals": [STORED]}, entry_id=entry_id) as (_, _, eid):
            assert hass.states.get(eid("sensor", "last_feed")).state == "2026-12-31T04:00:09+00:00"
            assert hass.states.get(eid("sensor", "meals_by")).state == "pending"
