"""Diagnostics, without anything that identifies the user's feeder."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.const import CONF_DEVICE_ID, CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_LOCAL_KEY, CONF_UUID
from .feeder import FeederConfigEntry

ADDRESS = re.compile(r"\b[0-9A-F]{2}(:[0-9A-F]{2}){5}\b", re.IGNORECASE)


def _hide(error: str, private: list[str]) -> str:
    """Remove private values from an error. Other libraries write addresses and names in it."""
    for text in private:
        error = error.replace(text, "**REDACTED**")
    return ADDRESS.sub("**REDACTED**", error)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: FeederConfigEntry
) -> dict[str, Any]:
    """Return what the feeder has reported."""
    feeder = entry.runtime_data
    keys = (CONF_DEVICE_ID, CONF_LOCAL_KEY, CONF_UUID, CONF_HOST)
    private = [text for text in (*map(entry.data.get, keys), entry.title) if text]
    return {
        "model": feeder.model.key,
        "protocol": feeder.model.protocol,
        "network": {"connected": feeder.lan_connected},
        "bluetooth": {
            "possible": feeder.ble is not None,
            "connected": bool(feeder.ble and feeder.ble.connected),
        },
        "mode": feeder.mode,
        "meals_by": feeder.giver,
        "plan_pending": feeder.plan_pending,
        "last_meal": feeder.watch.as_stored(),
        "meals": [meal.as_data() for meal in feeder.meals],
        "upkeep": feeder.upkeep.as_stored(),
        "clock": feeder.clock,
        "clock_offset": feeder.clock_offset,
        # As received, before Home Assistant changed anything.
        "reported": {str(dp): value for dp, value in sorted(feeder.reported.items())},
        "last_feed_seconds": feeder.feed_seconds,
        # Every message, oldest first.
        "records": [
            record | {"error": _hide(record["error"], private)} if "error" in record else record
            for record in feeder.records
        ],
    }
