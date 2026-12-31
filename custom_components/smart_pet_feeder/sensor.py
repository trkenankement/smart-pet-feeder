"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import MEALS_BY_FEEDER, MEALS_BY_HOME_ASSISTANT, UPKEEP
from .entity import FeederEntity, StoredEntity
from .feeder import Feeder, FeederConfigEntry
from .meal_watch import RESULTS
from .models import FeederModel
from .plan import next_meal, times_on


@dataclass(frozen=True, kw_only=True)
class FeederSensorDescription(SensorEntityDescription):
    """Sensor and where its value comes from."""

    value: Callable[[Feeder], object]
    supported: Callable[[FeederModel], object] = lambda model: True
    attributes: Callable[[Feeder], dict[str, object]] | None = None


SENSORS = (
    FeederSensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=["standby", "feeding", "done"],
        value=lambda f: f.state,
    ),
    FeederSensorDescription(
        key="feed_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda f: f.feed_seconds,
    ),
    FeederSensorDescription(
        key="dispensed",
        value=lambda f: f.dps.get(f.model.dispensed),
        supported=lambda m: m.dispensed,
    ),
    FeederSensorDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda f: f.dps.get(f.model.battery),
        supported=lambda m: m.battery,
    ),
    FeederSensorDescription(
        key="fault_code",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda f: f.dps.get(f.model.fault),
        supported=lambda m: m.fault,
    ),
    FeederSensorDescription(
        key="clock",
        device_class=SensorDeviceClass.ENUM,
        options=["correct", "wrong", "not_set"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda f: f.clock,
    ),
)
# Known without a connection too.
STORED_SENSORS = (
    FeederSensorDescription(
        key="last_feed",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda f: f.last_feed,
        attributes=lambda f: {"recent": [dt_util.as_local(feed).isoformat() for feed in f.feeds]},
    ),
    FeederSensorDescription(
        key="next_meal",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda f: next_meal(f.meals, dt_util.now()),
        attributes=lambda f: {"today": times_on(f.meals, dt_util.now())},
        supported=lambda m: m.plan,
    ),
    FeederSensorDescription(
        key="meal_result",
        device_class=SensorDeviceClass.ENUM,
        options=list(RESULTS),
        value=lambda f: f.watch.result,
        attributes=lambda f: {
            "meal": f.watch.meal and dt_util.as_local(f.watch.meal).isoformat(),
            "missed": [dt_util.as_local(meal).isoformat() for meal in f.watch.missed],
        },
        supported=lambda m: m.plan,
    ),
    FeederSensorDescription(
        key="meals_by",
        device_class=SensorDeviceClass.ENUM,
        options=[MEALS_BY_FEEDER, MEALS_BY_HOME_ASSISTANT, "pending"],
        value=lambda f: "pending" if f.plan_pending else f.giver,
        supported=lambda m: m.plan,
    ),
    *(
        FeederSensorDescription(
            key=f"{job}_left",
            device_class=SensorDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.DAYS,
            entity_category=EntityCategory.DIAGNOSTIC,
            value=lambda f, job=job: f.upkeep.days_left(job),
            attributes=lambda f, job=job: {
                "last_done": dt_util.as_local(f.upkeep.done[job]).isoformat()
            },
        )
        for job in UPKEEP
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FeederConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    feeder = entry.runtime_data
    async_add_entities(
        [FeederSensor(feeder, d) for d in SENSORS if d.supported(feeder.model)]
        + [StoredFeederSensor(feeder, d) for d in STORED_SENSORS if d.supported(feeder.model)]
    )


class FeederSensor(FeederEntity, SensorEntity):
    """A value reported by the feeder."""

    entity_description: FeederSensorDescription
    _unrecorded_attributes = frozenset({"recent", "today", "meal", "missed", "last_done"})

    def __init__(self, feeder: Feeder, description: FeederSensorDescription) -> None:
        super().__init__(feeder, description.key)
        self.entity_description = description

    @property
    def native_value(self):
        """Return the value."""
        return self.entity_description.value(self.feeder)

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return the lists a dashboard needs."""
        attributes = self.entity_description.attributes
        return attributes(self.feeder) if attributes else None


class StoredFeederSensor(StoredEntity, FeederSensor):
    """A value Home Assistant keeps."""
