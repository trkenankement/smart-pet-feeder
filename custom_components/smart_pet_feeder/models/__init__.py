"""Supported feeders. Each model says which Tuya data point (DP) does what.

A function the feeder does not have stays None, and gets no entity.
To add a feeder, see docs/adding-a-feeder.md.
"""

from __future__ import annotations

from .base import FeederModel
from .xenon_x8612 import XENON_X8612

MODELS: dict[str, FeederModel] = {model.key: model for model in (XENON_X8612,)}


def find_model(product_id: str | None) -> FeederModel | None:
    """Return the model with this exact Tuya product id. Never a similar one."""
    return next((m for m in MODELS.values() if product_id in m.product_ids), None)


__all__ = ["MODELS", "FeederModel", "find_model"]
