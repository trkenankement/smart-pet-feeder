"""Which way to connect."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import StoredEntity
from .feeder import MODES, FeederConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FeederConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the choice, when there is one."""
    if entry.runtime_data.ble:
        async_add_entities([ConnectionSelect(entry.runtime_data, "connection_mode")])


class ConnectionSelect(StoredEntity, SelectEntity):
    """The network, Bluetooth, or both."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(MODES)

    @property
    def current_option(self) -> str:
        """Return the chosen way."""
        return self.feeder.mode

    async def async_select_option(self, option: str) -> None:
        """Reconnect the chosen way."""
        await self.feeder.async_set_mode(option)
