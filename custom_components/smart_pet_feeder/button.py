"""Buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import UPKEEP
from .entity import FeederEntity, StoredEntity
from .feeder import Feeder, FeederConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FeederConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons."""
    feeder = entry.runtime_data
    buttons: list[ButtonEntity] = [
        FeedButton(feeder, "feed"),
        RefreshButton(feeder, "refresh"),
        *(DoneButton(feeder, job) for job in UPKEEP),
    ]
    if feeder.model.quick_feed:
        buttons.append(QuickFeedButton(feeder, "quick_feed"))
    async_add_entities(buttons)


class FeedButton(FeederEntity, ButtonEntity):
    """Give the chosen number of portions."""

    async def async_press(self) -> None:
        """Feed once."""
        await self.feeder.async_write(self.feeder.model.feed, self.feeder.portions)


class RefreshButton(FeederEntity, ButtonEntity):
    """Ask the feeder for all its values."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        """Ask once."""
        await self.feeder.async_refresh()


class DoneButton(StoredEntity, ButtonEntity):
    """Tell that a job was done. Sends nothing to the feeder."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, feeder: Feeder, job: str) -> None:
        super().__init__(feeder, f"{job}_done")
        self._job = job

    async def async_press(self) -> None:
        """Start counting again."""
        await self.feeder.upkeep.async_done(self._job)


class QuickFeedButton(FeederEntity, ButtonEntity):
    """The feeder's own one-touch feeding."""

    _attr_entity_registry_enabled_default = False

    async def async_press(self) -> None:
        """Feed once."""
        await self.feeder.async_write(self.feeder.model.quick_feed, True)
