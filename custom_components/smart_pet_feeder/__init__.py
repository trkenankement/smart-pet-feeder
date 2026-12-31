"""Smart pet feeders, controlled locally."""

from __future__ import annotations

import re

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .feeder import Feeder, FeederConfigEntry

# Entities of 1.0 that no longer exist.
OLD_ENTITIES = re.compile(
    r".+_(meal(_time|_portions)?_\d+|send_plan|voice_file|voice_play|notification)"
)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: FeederConfigEntry) -> bool:
    """Set up the feeder."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if OLD_ENTITIES.fullmatch(entity.unique_id):
            registry.async_remove(entity.entity_id)
    entry.runtime_data = Feeder(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await entry.runtime_data.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FeederConfigEntry) -> bool:
    """Unload the feeder."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: FeederConfigEntry) -> None:
    """Delete what was stored for the feeder."""
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
