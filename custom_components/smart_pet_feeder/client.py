"""Local connection to the feeder. No Home Assistant code in here."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future
import logging
import queue
import threading
import time

import tinytuya

_LOGGER = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 9
SILENCE_SECONDS = 35
RETRY_SECONDS = 10
# Tuya devices can drop out when commands arrive in quick succession.
WRITE_GAP_SECONDS = 1
# tinytuya: 901 connect, 902 timeout, 905 offline.
OFFLINE_ERRORS = ("901", "902", "905")


class CannotConnect(Exception):
    """The feeder cannot be reached."""


class NotSent(CannotConnect):
    """The command has certainly not reached the feeder."""


class InvalidKey(Exception):
    """The feeder answers, but not in a way that fits the local key."""


def _open(device_id: str, host: str, local_key: str, protocol: float) -> tinytuya.Device:
    try:
        device = tinytuya.Device(
            device_id, host, local_key, version=protocol, persist=True, connection_timeout=5
        )
    except RuntimeError as err:  # No address, and the feeder was not found by itself.
        raise CannotConnect(str(err)) from err
    device.set_socketRetryLimit(1)
    # A write must never be sent twice: a repeated feed command is a second meal.
    device.set_sendRetryLimit(0)
    return device


def _query(device: tinytuya.Device) -> dict:
    """Query the feeder. Some models reject the query, which still proves the key."""
    result = device.status() or {}
    if result.get("Err") in OFFLINE_ERRORS:
        raise CannotConnect(result.get("Error"))
    if "Err" in result and "data unvalid" not in str(result.get("Payload")):
        raise InvalidKey(result.get("Error"))
    return result.get("dps") or {}


def check(device_id: str, host: str, local_key: str, protocol: float) -> None:
    """Connect once, to validate the settings."""
    device = _open(device_id, host, local_key, protocol)
    try:
        _query(device)
    finally:
        device.close()


class FeederClient:
    """Keeps one connection open and passes on what the feeder reports."""

    def __init__(
        self,
        device_id: str,
        host: str,
        local_key: str,
        protocol: float,
        on_dps: Callable[[dict[int, object]], None],
        on_connection: Callable[[bool], None],
        on_record: Callable[..., None] = lambda *args, **kwargs: None,
    ) -> None:
        self._record = on_record
        self._args = (device_id, host, local_key, protocol)
        self._on_dps = on_dps
        self._on_connection = on_connection
        self._commands: queue.Queue[tuple[int | None, object, Future]] = queue.Queue()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._connected = False
        self._thread = threading.Thread(target=self._run, name="smart_pet_feeder", daemon=True)

    def start(self) -> None:
        """Start the connection thread."""
        self._thread.start()

    def stop(self) -> None:
        """Stop the connection thread and close the connection."""
        self._stop.set()
        self._thread.join(15)

    def refresh(self, dps: list[int]) -> Future:
        """Ask the feeder to report these DPs. Changes nothing on the feeder."""
        return self._put(None, dps)

    def write(self, dp: int, value: object) -> Future:
        """Write one DP. Fails at once when not connected: nothing is sent later."""
        return self._put(dp, value)

    def _put(self, dp: int | None, value: object) -> Future:
        future: Future = Future()
        with self._lock:
            if self._connected:
                self._commands.put((dp, value, future))
            else:
                future.set_exception(NotSent("not connected"))
        return future

    def _set_connected(self, connected: bool) -> None:
        with self._lock:
            changed = connected != self._connected
            self._connected = connected
            while not connected and not self._commands.empty():
                future = self._commands.get()[2]
                if future.set_running_or_notify_cancel():
                    future.set_exception(NotSent("connection lost"))
        if changed:
            self._on_connection(connected)

    def _run(self) -> None:
        while not self._stop.is_set():
            device = None
            try:
                device = _open(*self._args)
                self._report(_query(device))
                self._set_connected(True)
                self._listen(device)
            except (CannotConnect, InvalidKey) as err:
                _LOGGER.debug("Connection to the feeder ended: %s", err)
                self._record("lan", "error", error=f"{type(err).__name__}: {err}")
            except Exception:
                _LOGGER.exception("Unexpected error in the feeder connection")
            finally:
                self._set_connected(False)
                if device is not None:
                    device.close()
            self._stop.wait(RETRY_SECONDS)

    def _report(self, dps: dict) -> None:
        if dps:
            self._on_dps({int(dp): value for dp, value in dps.items()})

    def _listen(self, device: tinytuya.Device) -> None:
        device.set_socketTimeout(1)
        last_seen = time.monotonic()
        last_beat = 0.0
        last_write = 0.0
        while not self._stop.is_set():
            if not self._commands.empty() and time.monotonic() - last_write >= WRITE_GAP_SECONDS:
                dp, value, future = self._commands.get()
                if not future.set_running_or_notify_cancel():
                    continue  # Nobody waits for it any more: do not feed late.
                try:
                    if dp is None:
                        self._record("lan", "refresh", asked=value)
                        error = device.updatedps(value, nowait=True)
                    else:
                        self._record("lan", "out", dps={dp: value})
                        error = device.set_value(dp, value, nowait=True)
                except Exception as err:
                    future.set_exception(CannotConnect(f"{type(err).__name__}: {err}"))
                    raise
                last_write = time.monotonic()
                if error:
                    future.set_exception(CannotConnect(error.get("Error")))
                    raise CannotConnect(error.get("Error"))
                future.set_result(None)
            now = time.monotonic()
            if now - last_beat > HEARTBEAT_SECONDS:
                last_beat = now
                if error := device.heartbeat(nowait=True):
                    raise CannotConnect(error.get("Error"))
            message = device.receive() or {}
            if message:
                known = {k: message[k] for k in ("dps", "t", "Err", "Payload") if k in message}
                self._record("lan", "in", **known)
            if device.raw_recv:
                last_seen = time.monotonic()
            if message.get("Err") in OFFLINE_ERRORS:
                raise CannotConnect(message.get("Error"))
            self._report(message.get("dps") or {})
            if time.monotonic() - last_seen > SILENCE_SECONDS:
                raise CannotConnect("no answer to heartbeats")
