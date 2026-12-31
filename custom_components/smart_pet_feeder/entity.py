"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .feeder import Feeder


class FeederEntity(Entity):
    """An entity of the feeder."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, feeder: Feeder, key: str) -> None:
        self.feeder = feeder
        self._attr_translation_key = key
        self._attr_unique_id = f"{feeder.device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, feeder.device_id)},
            manufacturer=feeder.model.manufacturer,
            model=feeder.model.model,
            name=feeder.name,
        )

    @property
    def available(self) -> bool:
        """Available while connected."""
        return self.feeder.connected

    async def async_added_to_hass(self) -> None:
        """Follow the feeder."""
        self.async_on_remove(self.feeder.async_listen(self.async_write_ha_state))


class StoredEntity(FeederEntity):
    """An entity whose value Home Assistant keeps, connected or not."""

    @property
    def available(self) -> bool:
        """Always available."""
        return True
