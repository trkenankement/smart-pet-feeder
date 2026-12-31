"""Connection and faults."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import FeederEntity, StoredEntity
from .feeder import Feeder, FeederConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FeederConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensors."""
    feeder = entry.runtime_data
    async_add_entities(
        [ConnectionSensor(feeder, "connection")]
        + [FaultSensor(feeder, bit, name) for bit, name in enumerate(feeder.model.faults) if name]
    )


class ConnectionSensor(StoredEntity, BinarySensorEntity):
    """Whether the feeder is connected."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        """Return the connection state."""
        return self.feeder.connected


class FaultSensor(FeederEntity, BinarySensorEntity):
    """One fault bit. Unknown until the feeder reports faults."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, feeder: Feeder, bit: int, name: str) -> None:
        super().__init__(feeder, name)
        self._mask = 1 << bit

    @property
    def is_on(self) -> bool | None:
        """Return the fault state."""
        value = self.feeder.dps.get(self.feeder.model.fault)
        return None if value is None else bool(int(value) & self._mask)
