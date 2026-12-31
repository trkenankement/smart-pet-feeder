"""What a feeder can do."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True, kw_only=True)
class FeederModel:
    """One feeder model. The numbers are Tuya data points."""

    key: str
    manufacturer: str
    model: str
    product_ids: tuple[str, ...]
    protocol: float = 3.3

    feed: int
    max_portions: int
    state: int
    # Value sent by the feeder -> standby, feeding or done.
    states: Mapping[str, str] = field(
        default_factory=lambda: {"standby": "standby", "feeding": "feeding", "done": "done"}
    )

    # 5 bytes per meal: days, hour, minute, portions, enabled.
    plan: int | None = None
    max_meals: int = 10
    quick_feed: int | None = None
    dispensed: int | None = None
    battery: int | None = None
    fault: int | None = None
    # Fault names, lowest bit first. None: the feeder never reports this bit.
    faults: tuple[str | None, ...] = ()
    volume: int | None = None
    voice_times: int | None = None
    indicator: int | None = None
    button_portions: int | None = None
    # Raw data, never seen so far. Known here only so that Bluetooth can read past it.
    notification: int | None = None

    @property
    def dps(self) -> list[int]:
        """Return every data point of the model."""
        numbers = (
            self.feed,
            self.state,
            self.plan,
            self.quick_feed,
            self.dispensed,
            self.battery,
            self.fault,
            self.volume,
            self.voice_times,
            self.indicator,
            self.button_portions,
        )
        return sorted(dp for dp in numbers if dp)
