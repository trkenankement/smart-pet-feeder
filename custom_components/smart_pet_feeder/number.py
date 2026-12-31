"""Numbers."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import FeederEntity, StoredEntity
from .feeder import Feeder, FeederConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FeederConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the numbers."""
    feeder = entry.runtime_data
    model = feeder.model
    numbers: list[NumberEntity] = [PortionsNumber(feeder, "portions")]
    numbers += [
        SettingNumber(feeder, key, dp, maximum, unit)
        for key, dp, maximum, unit in (
            ("volume", model.volume, 100, PERCENTAGE),
            ("voice_times", model.voice_times, 5, None),
            ("button_portions", model.button_portions, model.max_portions, None),
        )
        if dp
    ]
    async_add_entities(numbers)


class SettingNumber(FeederEntity, NumberEntity):
    """A numeric setting of the feeder."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0

    def __init__(
        self, feeder: Feeder, key: str, dp: int, maximum: int, unit: str | None = None
    ) -> None:
        super().__init__(feeder, key)
        self._dp = dp
        self._attr_native_max_value = maximum
        self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self) -> float | None:
        """Return the setting."""
        return self.feeder.dps.get(self._dp)

    async def async_set_native_value(self, value: float) -> None:
        """Write the setting."""
        await self.feeder.async_write(self._dp, int(value))


class PortionsNumber(StoredEntity, NumberEntity):
    """Portions for the feed button. Sends nothing."""

    _attr_native_min_value = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, feeder: Feeder, key: str) -> None:
        super().__init__(feeder, key)
        self._attr_native_max_value = feeder.model.max_portions

    @property
    def native_value(self) -> float:
        """Return the portions."""
        return self.feeder.portions

    async def async_set_native_value(self, value: float) -> None:
        """Keep the portions."""
        self.feeder.portions = int(value)
        self.async_write_ha_state()
