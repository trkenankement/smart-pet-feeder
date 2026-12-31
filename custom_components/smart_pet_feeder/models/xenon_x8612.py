"""Xenon Smart X8612. Details: docs/feeders/xenon-x8612.md."""

from .base import FeederModel

XENON_X8612 = FeederModel(
    key="xenon_x8612",
    manufacturer="Xenon Smart",
    model="X8612",
    product_ids=("mdcksua3gt0y2sl6",),
    protocol=3.3,
    plan=1,
    quick_feed=2,
    feed=3,
    max_portions=16,
    state=4,
    dispensed=5,
    battery=10,
    volume=15,
    voice_times=16,
    fault=19,
    # The manufacturer lists only these two; an empty hopper is not reported.
    faults=("jam", None, None, None, "battery_low"),
    indicator=101,
    button_portions=102,
    notification=212,
)
