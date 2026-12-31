"""Switches."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import FeederEntity
from .feeder import Feeder, FeederConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FeederConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switches."""
    feeder = entry.runtime_data
    model = feeder.model
    switches: list[SwitchEntity] = [
        SettingSwitch(feeder, key, dp) for key, dp in (("indicator", model.indicator),) if dp
    ]
    async_add_entities(switches)


class SettingSwitch(FeederEntity, SwitchEntity):
    """An on/off setting of the feeder."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, feeder: Feeder, key: str, dp: int) -> None:
        super().__init__(feeder, key)
        self._dp = dp

    @property
    def is_on(self) -> bool | None:
        """Return the setting."""
        return self.feeder.dps.get(self._dp)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self.feeder.async_write(self._dp, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self.feeder.async_write(self._dp, False)
