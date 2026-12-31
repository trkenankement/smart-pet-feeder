"""The reminders to replace the desiccant and to clean the feeder."""
# ruff: noqa: F811 - the fixtures of the other tests

import dataclasses
from datetime import timedelta
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState
from homeassistant.util import dt as dt_util

from custom_components.smart_pet_feeder import config_flow
from custom_components.smart_pet_feeder.const import DOMAIN
from custom_components.smart_pet_feeder.models import MODELS

from .test_integration import custom  # noqa: F401
from .test_meal_watch import OFF, at, feeder, messages  # noqa: F401
from .test_meals import settle


async def later(hass, freezer, days=0, hours=0):
    """Move on, and let the next full hour come."""
    freezer.tick(timedelta(days=days, hours=hours))
    async_fire_time_changed(hass, dt_util.utcnow().replace(minute=0, second=31))
    await settle(hass)


def left(hass, eid):
    return [hass.states.get(eid("sensor", f"{job}_left")).state for job in ("desiccant", "cleaning")]


def reminders(hass):
    return [text for text in messages(hass) if text.startswith("Time to")]


async def press(hass, eid, job):
    await hass.services.async_call("button", "press", {"entity_id": eid("button", f"{job}_done")}, blocking=True)
    await settle(hass)


def change(hass, entry, **options):
    hass.config_entries.async_update_entry(entry, options={**entry.options, **options})


async def test_due_once_and_done(hass, at, freezer, hass_storage):
    async with feeder(hass, at, hass_storage, meals=()) as (client, _, eid, entry):
        change(hass, entry, cleaning_days="7")
        await settle(hass)
        assert left(hass, eid) == ["30", "7"]
        await later(hass, freezer, days=6)
        assert left(hass, eid) == ["24", "1"] and not reminders(hass)
        await later(hass, freezer, days=1, hours=1)
        assert left(hass, eid) == ["23", "0"]
        assert len(reminders(hass)) == 1 and "clean the feeder" in reminders(hass)[0]
        # Closed by the user: it does not come back every hour.
        with patch("custom_components.smart_pet_feeder.upkeep.persistent_notification.async_create", create=True) as again:
            await later(hass, freezer, hours=1)
            await later(hass, freezer, days=2)
        assert not again.called and len(reminders(hass)) == 1
        await press(hass, eid, "cleaning")
        assert left(hass, eid) == ["21", "7"] and not reminders(hass)
        await later(hass, freezer, days=22)
        assert left(hass, eid) == ["0", "0"] and len(reminders(hass)) == 2
        assert not [write for write in client.writes if write[0] == 3]


async def test_counting_goes_on_after_a_restart_and_without_the_feeder(hass, at, freezer, hass_storage):
    async with feeder(hass, at, hass_storage, online=False, meals=()) as (client, _, eid, entry):
        change(hass, entry, desiccant_days="14", cleaning_days="14")
        await press(hass, eid, "desiccant")
        assert client.writes == []
    async with feeder(hass, at, hass_storage, start="06:00 27", online=False, meals=()) as (_, _, eid, _):
        assert left(hass, eid) == ["0", "0"] and len(reminders(hass)) == 2


async def test_update_from_an_older_version(hass, at, hass_storage):
    """Nothing is stored yet: counting starts now, without a reminder."""
    async with feeder(hass, at, hass_storage) as (_, _, eid, _):
        assert left(hass, eid) == ["30", "30"] and not reminders(hass)
    assert set(hass_storage[f"{DOMAIN}.w"]["data"]["upkeep"]) == {"desiccant", "cleaning"}


async def test_switched_off_and_changed(hass, at, freezer, hass_storage):
    async with feeder(hass, at, hass_storage, meals=()) as (_, _, eid, entry):
        await later(hass, freezer, days=31)
        assert len(reminders(hass)) == 2
        change(hass, entry, desiccant_days="0", cleaning_days="60")
        await settle(hass)
        assert left(hass, eid) == ["unknown", "29"] and not reminders(hass)
        await later(hass, freezer, days=200)
        assert left(hass, eid) == ["unknown", "0"] and len(reminders(hass)) == 1


@pytest.mark.parametrize("stored", ["x", None, [], {"desiccant": 5}, {"desiccant": "2027-01-01", "cleaning": None}, {"desiccant": "2027-01-01T00:00:00"}, {"desiccant": "2040-01-01T00:00:00+00:00"}])
async def test_unreadable_dates(hass, at, hass_storage, stored):
    """They start again, the rest of the stored data is kept."""
    data = {"giver": "home_assistant", "synced": OFF, "upkeep": stored}
    async with feeder(hass, at, hass_storage, stored=data) as (_, _, eid, entry):
        assert left(hass, eid) == ["30", "30"] and entry.runtime_data.giver == "home_assistant"


async def test_no_timer_is_left(hass, at, freezer, hass_storage):
    async with feeder(hass, at, hass_storage, meals=()):
        pass
    await later(hass, freezer, days=40)
    assert not reminders(hass)


async def test_settings_of_a_feeder_without_a_plan(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage) as (_, _, _, entry):
        models = {key: dataclasses.replace(model, plan=None) for key, model in MODELS.items()}
        with patch.object(config_flow, "MODELS", models):
            result = await hass.config_entries.options.async_init(entry.entry_id)
        assert {str(key) for key in result["data_schema"].schema} == {"desiccant_days", "cleaning_days"}


@pytest.mark.parametrize("language", ["en", "tr"])
async def test_texts(hass, at, freezer, hass_storage, language):
    hass.config.language = language
    async with feeder(hass, at, hass_storage, meals=()):
        await later(hass, freezer, days=31)
        words = ("Desiccant replaced", "Feeder cleaned") if language == "en" else ("Nem alıcı değişti", "Kap temizlendi")
        assert all(any(word in text for text in messages(hass)) for word in words)


async def test_notifications_wait_until_home_assistant_has_started(hass, at, hass_storage):
    """Automations that send them to a phone are not ready before."""
    async with feeder(hass, at, hass_storage) as (_, _, _, entry):
        change(hass, entry, desiccant_days="14", cleaning_days="14")
        await settle(hass)
    data = hass_storage[f"{DOMAIN}.w"]["data"]
    data["giver"], data["synced"] = "home_assistant", OFF
    hass.set_state(CoreState.starting)
    async with feeder(hass, at, hass_storage, start="08:00 27", online=False):
        assert not messages(hass)
        hass.set_state(CoreState.running)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await settle(hass)
        assert len(messages(hass)) == 3 and len(reminders(hass)) == 2
