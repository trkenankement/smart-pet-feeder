"""Feeder state shared by the entities."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from functools import partial
import logging
import time

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE_ID, CONF_HOST, CONF_MODEL
from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from . import plan
from .ble import BleLink
from .client import CannotConnect, FeederClient, NotSent
from .const import (
    CONF_BATTERY_LIMIT,
    CONF_LOCAL_KEY,
    CONF_MEALS,
    CONF_MEALS_BY,
    CONF_UUID,
    DEFAULT_BATTERY_LIMIT,
    DOMAIN,
    MEALS_BY_AUTO,
    MEALS_BY_FEEDER,
    MEALS_BY_HOME_ASSISTANT,
    SUBENTRY_MEAL,
)
from .meal_watch import MealWatch
from .models import MODELS
from .nearby import async_find
from .upkeep import Upkeep

_LOGGER = logging.getLogger(__name__)

# A clock below this is not a date, but the time since power-on.
FIRST_REAL_TIME = 1_600_000_000
CLOCK_TOLERANCE_SECONDS = 60
PLAN_CONFIRM_SECONDS = 10
# The feeder gives the meals again once the battery is this much above the limit.
BATTERY_MARGIN = 10
KEPT_FEEDS = 20
# Home Assistant allows 20 seconds for this when it stops.
HAND_OVER_SECONDS = 15
AFTER_LAST_MEAL = 10
# No change of who gives the meals this close to one: both or neither could give it.
BEFORE_MEAL, AFTER_MEAL = timedelta(seconds=20), timedelta(seconds=60)

# With both, the network goes first and Bluetooth takes over without it.
AUTO, NETWORK, BLUETOOTH = MODES = ("auto", "network", "bluetooth")

GIVERS = {MEALS_BY_FEEDER, MEALS_BY_HOME_ASSISTANT}

type FeederConfigEntry = ConfigEntry[Feeder]


class Feeder:
    """The feeder: its reported values, the stored plan and the last meal."""

    def __init__(self, hass: HomeAssistant, entry: FeederConfigEntry) -> None:
        self.hass = hass
        self.model = MODELS[entry.data[CONF_MODEL]]
        self.device_id: str = entry.data[CONF_DEVICE_ID]
        self.name = entry.title
        self.lan_connected = False
        self.records: deque[dict] = deque(maxlen=5000)
        # Seconds the feeder clock is ahead. None: no clock seen, or not set.
        self.clock: str | None = None
        self.clock_offset: float | None = None
        self.mode = AUTO
        self.dps: dict[int, object] = {}
        self.reported: dict[int, object] = {}
        # Who gives the meals, and the plan in the feeder, as last confirmed by the feeder.
        self.giver = MEALS_BY_FEEDER
        self._synced: str | None = None
        # What Automatic last decided. Kept while Home Assistant is off.
        self._decided = MEALS_BY_FEEDER
        self.stopping = False
        # The plan may have changed unseen: in the phone app, or because a backup was restored.
        self._plan_unsure = True
        self._started = False
        # The feeder did not give its own meal, so its plan may be off.
        self._plan_failed = False
        self._sync_lock = asyncio.Lock()
        self._mode_lock = asyncio.Lock()
        self._confirm: tuple[str, asyncio.Event] | None = None
        self._stop_timers: list[Callable[[], None]] = []
        self.watch = MealWatch(self)
        self.upkeep = Upkeep(self)
        self.portions = 1
        self.feeds: deque[datetime] = deque(maxlen=KEPT_FEEDS)
        self.feed_seconds: float | None = None
        self._feed_started: float | None = None
        self._listeners: set[Callable[[], None]] = set()
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}", atomic_writes=True)
        self._entry = entry
        self._data = dict(entry.data)
        self._client: FeederClient | None = None
        model = self.model
        self._uuid: str = entry.data.get(CONF_UUID, "")
        self._host: str = entry.data[CONF_HOST]
        self._ble_address = ""
        self.ble: BleLink | None = None
        if self._uuid:
            self.ble = BleLink(
                self.device_id,
                self._uuid,
                entry.data[CONF_LOCAL_KEY],
                self._async_ble_connect,
                {model.state: list(model.states)},
                {dp for dp in (model.plan, model.notification) if dp},
                self._handle_dps,
                self._handle_ble_connection,
                self._record,
                dt_util.now,
            )

    @property
    def connected(self) -> bool:
        """Return whether the feeder can be reached in any way."""
        return self.lan_connected or bool(self.ble and self.ble.connected)

    @property
    def last_feed(self) -> datetime | None:
        """Return when the feeder last started to feed."""
        return self.feeds[-1] if self.feeds else None

    @property
    def state(self) -> str | None:
        """Return standby, feeding or done."""
        return self.model.states.get(self.dps.get(self.model.state))

    def _start_lan(self) -> None:
        loop, entry = self.hass.loop, self._entry
        self._client = FeederClient(
            self.device_id,
            entry.data[CONF_HOST],
            entry.data[CONF_LOCAL_KEY],
            self.model.protocol,
            lambda dps: loop.call_soon_threadsafe(self._handle_dps, dps),
            lambda connected: loop.call_soon_threadsafe(self._handle_connection, connected),
            lambda *a, **k: loop.call_soon_threadsafe(partial(self._record, *a, **k)),
        )
        self._client.start()

    async def async_start(self) -> None:
        """Load the stored plan and connect."""
        stored = await self._store.async_load() or {}
        try:
            self._load(stored)
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            _LOGGER.warning("Starting without the stored data, it is damaged: %r", err)
            stored = {}
            self.watch = MealWatch(self)
            self._load(stored)
        self.upkeep.load(stored.get("upkeep"))
        # In 1.1.0b1 and b2 every meal was a subentry.
        if old := [m for m in self._entry.subentries.values() if m.subentry_type == SUBENTRY_MEAL]:
            self._set_meals([plan.Meal.from_data(meal.data) for meal in old])
            for meal in old:
                self.hass.config_entries.async_remove_subentry(self._entry, meal.subentry_id)
        # In 1.0 the plan was kept here.
        if old := [plan.Meal(**meal) for meal in stored.get("meals", []) if meal["enabled"]]:
            self._adopt(plan.encode(old))
        self._entry.async_on_unload(self._entry.add_update_listener(self._async_entry_changed))
        if self.model.plan:
            # Before connecting: these meals were up to the one who gave them until now.
            await self.watch.async_look(dt_util.now())
        self._start()
        self._stop_timers = [
            async_track_time_change(self.hass, self.upkeep.async_look, minute=0, second=30)
        ]
        if self.model.plan:
            self._stop_timers += [
                async_track_time_change(self.hass, self._async_every_minute, second=0),
                self.hass.async_add_shutdown_job(HassJob(self._async_hand_over)),
            ]
        # Shows what was stored, also when the feeder cannot be reached.
        await self.upkeep.async_look()
        # From now on a power cut leaves a trace.
        self._save()

    def _load(self, stored: dict) -> None:
        self.giver = stored.get("giver", MEALS_BY_FEEDER)
        self._synced = stored.get("synced")
        self._decided = stored.get("decided", self.giver)
        self.mode = stored.get("mode", AUTO)
        if self.mode not in MODES or not {self.giver, self._decided} <= GIVERS:
            raise ValueError("unknown choice")
        # Up to 1.1 only the last one was kept.
        feeds = stored.get("feeds") or [stored.get("last_feed")]
        self.feeds.extend(
            [dt_util.parse_datetime(feed, raise_on_error=True) for feed in feeds if feed]
        )
        self.watch.load(stored.get("watch", {}), self.giver)

    def _start(self) -> None:
        if self.mode != BLUETOOTH or not self.ble:
            self._start_lan()
        if self.ble and self.mode != NETWORK:
            self.ble.start()

    async def async_stop(self) -> None:
        """Hand over the meals and disconnect."""
        while self._stop_timers:
            self._stop_timers.pop()()
        await self._async_hand_over()
        async with self._mode_lock:
            await self._async_disconnect()
        await self._store.async_save(self._stored())

    async def _async_disconnect(self) -> None:
        if self.ble:
            await self.ble.stop()
        if self._client:
            await self.hass.async_add_executor_job(self._client.stop)
            self._client = None
            self.lan_connected = False

    async def async_set_mode(self, mode: str) -> None:
        """Choose the network, Bluetooth, or both."""
        async with self._mode_lock:
            if self.stopping:
                return
            await self._async_disconnect()
            self.mode = mode
            self._save()
            self._start()
        self.notify()

    async def _async_ble_connect(self, on_disconnect: Callable) -> BleakClientWithServiceCache:
        info = await async_find(self.hass, self._host, self._uuid, self._ble_address)
        if info is None:
            raise CannotConnect("no Bluetooth advertisement of this feeder")
        self._ble_address = info.address
        return await establish_connection(
            BleakClientWithServiceCache, info.device, self.name, on_disconnect
        )

    @callback
    def _handle_ble_connection(self, connected: bool) -> None:
        self._record("ble", "connected" if connected else "disconnected")
        self._connection_changed()
        self.notify()

    async def async_save_now(self) -> None:
        """Return once the current state is on the disk."""
        await self._store.async_save(self._stored())

    @callback
    def _connection_changed(self) -> None:
        if not self.connected:
            # The end of a feeding can stay unseen. The next one must not look like the same one.
            self.dps.pop(self.model.state, None)
            self._feed_started = None
            self._plan_unsure = True
        self.watch.connection_changed()
        self._async_sync_soon()
        if self.connected:
            self._entry.async_create_background_task(
                self.hass, self.watch.async_send(dt_util.now()), f"{DOMAIN} late meal"
            )

    @callback
    def changed(self) -> None:
        """Store and show a change."""
        self._save()
        self.notify()

    def option(self, key: str, default: str) -> str:
        """Return a choice of the settings page."""
        return self._entry.options.get(key, default)

    @callback
    def _record(self, source: str, kind: str, **details: object) -> None:
        """Keep a message with its time, and learn the feeder clock from it."""
        now = dt_util.now()
        details = {k: v for k, v in details.items() if v is not None}
        self.records.append(
            {"time": now.isoformat(timespec="milliseconds"), "source": source, "kind": kind}
            | details
        )
        sent = details.get("t")
        if isinstance(sent, int | float):
            # A date after 2038 arrives as a negative number.
            sent %= 2**32
            self.clock_offset = None
            if sent < FIRST_REAL_TIME:
                self.clock = "not_set"
            else:
                self.clock_offset = round(sent - now.timestamp(), 1)
                close = abs(self.clock_offset) <= CLOCK_TOLERANCE_SECONDS
                self.clock = "correct" if close else "wrong"

    @callback
    def async_listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call the listener on every change."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _save(self) -> None:
        # At most a second later. What must not be lost in a power cut uses async_save_now.
        self._store.async_delay_save(self._stored, 1)

    @callback
    def _stored(self) -> dict:
        return {
            "giver": self.giver,
            "synced": self._synced,
            "decided": self._decided,
            "watch": self.watch.as_stored(),
            "upkeep": self.upkeep.as_stored(),
            "feeds": [feed.isoformat() for feed in self.feeds],
            "mode": self.mode,
        }

    @callback
    def _handle_connection(self, connected: bool) -> None:
        self.lan_connected = connected
        self._record("lan", "connected" if connected else "disconnected")
        self._connection_changed()
        self.notify()

    def _makes_sense(self, dp: int, value: object) -> bool:
        """Return whether a value has the right kind. One wrong value must not stop the others."""
        model = self.model
        numbers = (
            model.battery,
            model.fault,
            model.volume,
            model.voice_times,
            model.button_portions,
        )
        if dp in numbers:
            return isinstance(value, int | float) and not isinstance(value, bool)
        return isinstance(value, str | int | float)

    @callback
    def _handle_dps(self, dps: dict[int, object]) -> None:
        before = self.state
        self.reported.update(dps)
        dps = {dp: value for dp, value in dps.items() if self._makes_sense(dp, value)}
        self.dps.update(dps)
        state = self.state if self.model.state in dps else None
        if state == "feeding" and before != "feeding":
            self.feeds.append(dt_util.utcnow())
            self._feed_started = time.monotonic()
            self.watch.fed()
            self._save()
        elif state in ("done", "standby") and self._feed_started is not None:
            self.feed_seconds = round(time.monotonic() - self._feed_started, 1)
            self._feed_started = None
        if self.model.plan in dps:
            self._handle_plan(dps[self.model.plan])
        if self.model.battery in dps or self.model.fault in dps:
            self._async_sync_soon()
        self.notify()

    @property
    def meals(self) -> list[plan.Meal]:
        """Return the meals of the list in Home Assistant."""
        return [plan.Meal.from_data(meal) for meal in self._entry.options.get(CONF_MEALS, [])]

    @property
    def wanted_giver(self) -> str:
        """Return who should give the meals now."""
        chosen = self.option(CONF_MEALS_BY, MEALS_BY_AUTO)
        if self.stopping or not self.meals:
            return MEALS_BY_FEEDER
        if chosen != MEALS_BY_AUTO:
            return chosen
        limit = int(self.option(CONF_BATTERY_LIMIT, DEFAULT_BATTERY_LIMIT))
        level = self.dps.get(self.model.battery)
        if self.battery_low or (level is not None and level < limit):
            return MEALS_BY_HOME_ASSISTANT
        if level is not None and level >= limit + BATTERY_MARGIN:
            return MEALS_BY_FEEDER
        # Between the two, or not reported: no change.
        return self._decided

    @property
    def battery_low(self) -> bool:
        """Return whether the feeder itself reports a low battery."""
        if "battery_low" not in self.model.faults:
            return False
        bit = 1 << self.model.faults.index("battery_low")
        return bool(int(self.dps.get(self.model.fault) or 0) & bit)

    @property
    def _wanted_plan(self) -> str:
        return plan.encode(self.meals, enabled=self.wanted_giver == MEALS_BY_FEEDER)

    @property
    def plan_pending(self) -> bool:
        """Return whether the feeder still has to confirm a change."""
        if not self.model.plan or (self._synced is None and not self.meals):
            return False
        return self.wanted_giver != self.giver or not plan.same(self._wanted_plan, self._synced)

    @callback
    def _handle_plan(self, value: object) -> None:
        """Compare a reported plan with the list."""
        if plan.decode(value) is None:
            return
        first, self._started = not self._started, True
        if self._confirm:
            if plan.same(value, self._confirm[0]):
                self._confirm[1].set()
        elif plan.same(value, self._synced):
            self._plan_unsure = False
        elif first and self.meals and plan.same(value, plan.encode(self.meals, enabled=False)):
            # Switched off by Home Assistant before a backup was restored, not in the phone app.
            self._synced = str(value)
            self._async_sync_soon()
        elif not plan.same(value, self._synced):
            if self.plan_pending or self.giver == MEALS_BY_HOME_ASSISTANT:
                self._synced = str(value)
                self._async_sync_soon()
            else:
                # Changed in the phone app.
                self._adopt(str(value))

    @callback
    def _adopt(self, value: str) -> None:
        """Make the list equal to the plan in the feeder."""
        self._synced = value
        self._set_meals(plan.decode(value) or [])
        self._save()

    @callback
    def _set_meals(self, meals: list[plan.Meal]) -> None:
        options = {**self._entry.options, CONF_MEALS: [meal.as_data() for meal in sorted(meals)]}
        self.hass.config_entries.async_update_entry(self._entry, options=options)

    async def _async_entry_changed(self, hass: HomeAssistant, entry: FeederConfigEntry) -> None:
        """Apply a change of the list or the settings."""
        if entry.data != self._data:
            hass.config_entries.async_schedule_reload(entry.entry_id)
        else:
            self.watch.list_changed()
            self.changed()
            self._async_sync_soon()
            await self.upkeep.async_look()

    @property
    def plan_is_off(self) -> bool:
        """Return whether it is certain that the feeder gives no meals by itself."""
        meals = plan.decode(self._synced)
        return meals is not None and not any(meal.enabled for meal in meals)

    @property
    def _meal_is_near(self) -> bool:
        now = dt_util.now()
        when = plan.next_meal(self.meals, now - AFTER_MEAL)
        return when is not None and when <= now + BEFORE_MEAL

    @callback
    def plan_failed(self) -> None:
        """Write the plan again, so that the next meal comes."""
        self._plan_failed = True

    @property
    def _must_write_plan(self) -> bool:
        # If the plan in the feeder is on after all, every meal would come twice.
        ours = self.giver == MEALS_BY_HOME_ASSISTANT
        repeat = self._plan_unsure if ours else self._plan_failed
        return self.plan_pending or (repeat and bool(self.meals))

    @callback
    def _async_sync_soon(self) -> None:
        if self.connected and self._must_write_plan:
            self._entry.async_create_background_task(
                self.hass, self._async_sync(), f"{DOMAIN} plan"
            )

    async def _async_sync(self) -> None:
        """Write the wanted plan. Who gives the meals changes only once the feeder confirms it."""
        async with self._sync_lock:
            if not self.connected or not self._must_write_plan:
                return
            if self._meal_is_near and not self.stopping:
                return
            giver, value = self.wanted_giver, self._wanted_plan
            self._confirm = value, (confirmed := asyncio.Event())
            # On the disk first: after a power cut it is not known which plan the feeder holds.
            if not plan.same(value, self._synced):
                self._synced = None
                await self.async_save_now()
            try:
                await self.async_write(self.model.plan, value)
                async with asyncio.timeout(PLAN_CONFIRM_SECONDS):
                    await confirmed.wait()
            except (HomeAssistantError, TimeoutError, asyncio.CancelledError) as err:
                # Tried again every minute.
                self._record("plan", "error", error=f"{type(err).__name__}: {err}")
                if isinstance(err, asyncio.CancelledError):
                    raise
                return
            finally:
                self._confirm = None
            if giver != self.giver:
                self.watch.giver_changed()
            self.giver, self._synced, self._plan_unsure = giver, value, False
            self._plan_failed = False
            if self.meals and not self.stopping:
                self._decided = giver
            self._save()
            self.notify()
            self._async_sync_soon()

    async def async_write(self, dp: int, value: object) -> None:
        """Write one DP, once."""
        try:
            if self._client and (self.lan_connected or not self.ble):
                await asyncio.wrap_future(self._client.write(dp, value))
            elif self.ble:
                self._record("ble", "out", dps={dp: value})
                await self.ble.write(dp, value)
            else:
                raise NotSent("stopped")
        except CannotConnect as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_connected"
            ) from err
        if dp not in (self.model.feed, self.model.quick_feed):
            # The feeder does not always report a setting back.
            self.dps[dp] = value
            self.notify()

    async def async_refresh(self) -> None:
        """Ask for every value, on each open connection."""
        try:
            if self._client and (self.lan_connected or not self.ble):
                await asyncio.wrap_future(self._client.refresh(self.model.dps))
                if not self.ble or not self.ble.connected:
                    return
            await self.ble.refresh(self.model.dps)
        except CannotConnect as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_connected"
            ) from err

    async def _async_every_minute(self, now: datetime) -> None:
        """Follow the meals, and send what still has to reach the feeder."""
        if self.stopping:  # The next start looks at everything since the last look.
            return
        await self.watch.async_look(now)
        now = dt_util.as_local(now)
        if (now.hour, now.minute) == (0, 0):  # The list of today changes.
            self.notify()
        self._async_sync_soon()

    async def _async_hand_over(self) -> None:
        """Let the feeder give the meals while nobody else does."""
        self.stopping = True
        if not self.connected or not self.plan_pending:
            return
        with suppress(TimeoutError):
            async with asyncio.timeout(HAND_OVER_SECONDS):
                # A meal that was just given would come again if the feeder's clock is behind.
                since = (
                    (dt_util.utcnow() - self.watch.meal).total_seconds() if self.watch.meal else -1
                )
                if 0 <= since < AFTER_LAST_MEAL:
                    await asyncio.sleep(AFTER_LAST_MEAL - since)
                await self._async_sync()

    async def async_warn(self, problems: dict[str, list[datetime]]) -> None:
        """Tell about meals that were not given, or may not have been."""
        lines = [
            await self._async_text(
                key, time=", ".join(f"{dt_util.as_local(meal):%H:%M}" for meal in meals)
            )
            for key, meals in problems.items()
        ]
        self._show("\n\n".join(lines), f"{DOMAIN}_{self.device_id}")

    async def async_notify(self, key: str, notification_id: str) -> None:
        """Show one text as a notification."""
        self._show(await self._async_text(key), notification_id)

    def _show(self, text: str, notification_id: str) -> None:
        """Notify once Home Assistant has started: automations that pass it on are ready then."""

        @callback
        def show(hass: HomeAssistant) -> None:
            persistent_notification.async_create(hass, text, self.name, notification_id)

        async_at_started(self.hass, show)

    async def _async_text(self, key: str, **values: str) -> str:
        texts = await async_get_translations(
            self.hass, self.hass.config.language, "exceptions", [DOMAIN]
        )
        return texts[f"component.{DOMAIN}.exceptions.{key}.message"].format(**values)
