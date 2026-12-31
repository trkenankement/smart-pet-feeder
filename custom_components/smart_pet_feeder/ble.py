"""Bluetooth connection to the feeder. No Home Assistant code in here.

The protocol follows ha_tuya_ble (MIT License, Copyright (c) 2023 PlusPlus-ua):
https://github.com/PlusPlus-ua/ha_tuya_ble
The messages that unbind or reset a device, or change its firmware, are left out on purpose.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
from datetime import datetime
import hashlib
import logging
import secrets
import struct
from typing import Any

from bleak.exc import BleakError
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .client import CannotConnect, InvalidKey, NotSent

_LOGGER = logging.getLogger(__name__)

SERVICE = "0000a201-0000-1000-8000-00805f9b34fb"
MANUFACTURER = 0x07D0
# Notify and write. Newer firmware has the second pair.
CHARACTERISTICS = (
    ("00002b10-0000-1000-8000-00805f9b34fb", "00002b11-0000-1000-8000-00805f9b34fb"),
    ("00000002-0000-1001-8001-00805f9b07d0", "00000001-0000-1001-8001-00805f9b07d0"),
)
CHUNK = 20
ANSWER_SECONDS = 10
# The first retry is quick; after repeated failures the pause grows to this.
RETRY_SECONDS = 30
FIRST_RETRY_SECONDS = 3

DEVICE_INFO = 0x0000
LOGIN = 0x0001
WRITE_DPS = 0x0002
QUERY_DPS = 0x0003
DPS = 0x8001
DPS_TIME = 0x8003
DPS_SIGNED = 0x8004
DPS_SIGNED_TIME = 0x8005
NETWORK = 0x001E
TIME_TEXT = 0x8011
TIME_FIELDS = 0x8012

RAW, BOOL, VALUE, STRING, ENUM, BITMAP = range(6)


def _aes(key: bytes, iv: bytes, data: bytes, encrypt: bool) -> bytes:
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    step = cipher.encryptor() if encrypt else cipher.decryptor()
    return step.update(data) + step.finalize()


def crc16(data: bytes) -> int:
    """Return the CRC-16/MODBUS."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def advertised_uuid(service_data: dict[str, bytes], manufacturer: dict[int, bytes]) -> str | None:
    """Return the Tuya uuid from an advertisement."""
    product, data = service_data.get(SERVICE, b""), manufacturer.get(MANUFACTURER, b"")
    if len(product) < 2 or product[0] != 0 or len(data) != 22:
        return None
    key = hashlib.md5(product[1:]).digest()
    return _aes(key, key, data[6:], False).decode("ascii", "replace")


def _pack_number(value: int) -> bytes:
    result = bytearray()
    while value > 0x7F:
        result.append(value & 0x7F | 0x80)
        value >>= 7
    result.append(value)
    return bytes(result)


def _unpack_number(data: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return result, pos


def seal(key: bytes, flag: int, number: int, answer_to: int, code: int, data: bytes) -> list[bytes]:
    """Encrypt one message and cut it into Bluetooth packets."""
    raw = struct.pack(">IIHH", number, answer_to, code, len(data)) + data
    raw += struct.pack(">H", crc16(raw))
    raw += bytes(-len(raw) % 16)
    iv = secrets.token_bytes(16)
    rest = bytes([flag]) + iv + _aes(key, iv, raw, True)
    packets = []
    head = _pack_number(0) + _pack_number(len(rest)) + bytes([3 << 4])
    while rest:
        size = CHUNK - len(head)
        packets.append(head + rest[:size])
        rest = rest[size:]
        head = _pack_number(len(packets))
    return packets


class Assembler:
    """Puts Bluetooth packets back together."""

    def __init__(self) -> None:
        self._buffer = b""
        self._next = self._length = 0

    def add(self, packet: bytes) -> bytes | None:
        """Return the message once its last packet has arrived."""
        number, pos = _unpack_number(packet, 0)
        if number == 0:
            self._length, pos = _unpack_number(packet, pos)
            self._buffer, self._next = b"", 0
            pos += 1
        if number != self._next:
            self._next = -1
            return None
        self._buffer += packet[pos:]
        self._next += 1
        return self._buffer if len(self._buffer) == self._length else None


def unseal(keys: dict[int, bytes], message: bytes) -> tuple[int, int, int, bytes]:
    """Decrypt a message. Returns number, answer to, code and data."""
    key = keys.get(message[0])
    if key is None or len(message) < 33 or (len(message) - 17) % 16:
        raise InvalidKey("unreadable message")
    raw = _aes(key, message[1:17], message[17:], False)
    number, answer_to, code, length = struct.unpack(">IIHH", raw[:12])
    end = 12 + length
    if raw[end : end + 2] != struct.pack(">H", crc16(raw[:end])):
        raise InvalidKey("wrong checksum")
    return number, answer_to, code, raw[12:end]


def decode_dps(data: bytes) -> dict[int, tuple[int, bytes]]:
    """Return type and bytes of each DP."""
    result, pos = {}, 0
    while pos + 3 <= len(data):
        dp, kind, length = data[pos : pos + 3]
        result[dp] = kind, data[pos + 3 : pos + 3 + length]
        pos += 3 + length
    return result


def to_value(kind: int, data: bytes, names: list[str] | None) -> object:
    """Return the value in the form the local network uses."""
    if kind == RAW:
        return base64.b64encode(data).decode()
    if kind == STRING:
        return data.decode("utf-8", "replace")
    number = int.from_bytes(data, "big")
    if kind == BOOL:
        return bool(number)
    if kind == ENUM and names and number < len(names):
        return names[number]
    return number


def encode_dp(dp: int, value: object, raw: bool = False) -> bytes:
    """Return one DP as the feeder expects it."""
    if isinstance(value, bool):
        kind, data = BOOL, bytes([value])
    elif isinstance(value, int):
        kind, data = VALUE, struct.pack(">i", value)
    elif raw:
        kind, data = RAW, base64.b64decode(str(value))
    else:
        kind, data = STRING, str(value).encode()
    return bytes([dp, kind, len(data)]) + data


class BleLink:
    """Keeps one Bluetooth connection open and answers the feeder's time requests."""

    def __init__(
        self,
        device_id: str,
        uuid: str,
        local_key: str,
        connect: Callable[[Callable[[Any], None]], Awaitable[Any]],
        enum_names: dict[int, list[str]],
        raw_dps: set[int],
        on_dps: Callable[[dict[int, object]], None],
        on_connection: Callable[[bool], None],
        on_record: Callable[..., None],
        now: Callable[[], datetime],
    ) -> None:
        self._secret = local_key[:6].encode()
        self._login = (uuid.encode() + self._secret + device_id.encode()).ljust(44, b"\0")
        self._connect = connect
        self._enum_names = enum_names
        self._raw_dps = raw_dps
        self._on_dps = on_dps
        self._on_connection = on_connection
        self._record = on_record
        self._now = now
        self._client: Any = None
        self._write_to = ""
        self._keys: dict[int, bytes] = {}
        self._number = 0
        self._answers: dict[int, asyncio.Future[bytes]] = {}
        self._assembler = Assembler()
        self._send_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._task: asyncio.Task | None = None
        self.connected = False
        self._logged_in = False

    def start(self) -> None:
        """Connect, and stay connected."""
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Disconnect."""
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def write(self, dp: int, value: object) -> None:
        """Write one DP, once."""
        if not self.connected:
            raise NotSent("not connected")
        answer = await self._ask(WRITE_DPS, encode_dp(dp, value, dp in self._raw_dps))
        if answer[:1] not in (b"", b"\0"):
            raise CannotConnect(f"refused: {answer.hex()}")

    async def refresh(self, dps: list[int]) -> None:
        """Ask for all values, then for these DPs. Changes nothing on the feeder."""
        if not self.connected:
            raise CannotConnect("not connected")
        await self._ask(QUERY_DPS, b"")
        await self._ask(QUERY_DPS, bytes(dps))

    async def _run(self) -> None:
        pause = FIRST_RETRY_SECONDS
        while True:
            self._logged_in = False
            try:
                await self._session()
            except Exception as err:  # noqa: BLE001 - Bluetooth stacks raise many kinds
                _LOGGER.debug("Bluetooth connection ended: %s", err)
                self._record("ble", "error", error=f"{type(err).__name__}: {err}")
            if self._logged_in:
                pause = FIRST_RETRY_SECONDS
            await asyncio.sleep(pause)
            pause = min(pause * 2, RETRY_SECONDS)

    async def _session(self) -> None:
        # One per session: the end of an old connection may be reported late.
        closed = asyncio.Event()
        self._keys = {4: hashlib.md5(self._secret).digest()}
        self._number = 0
        self._assembler = Assembler()
        self._client = client = await self._connect(lambda _: closed.set())
        try:
            for notify, write in CHARACTERISTICS:
                if client.services.get_characteristic(notify):
                    self._write_to = write
                    break
            else:
                raise CannotConnect("no Tuya characteristics")
            await client.start_notify(notify, self._received)
            info = await self._ask(DEVICE_INFO, b"")
            if len(info) < 12:
                raise CannotConnect("short device info")
            self._keys[5] = hashlib.md5(self._secret + info[6:12]).digest()
            self._record(
                "ble",
                "info",
                firmware=f"{info[0]}.{info[1]}",
                protocol=f"{info[2]}.{info[3]}",
                bound=bool(info[5]),
            )
            # 2: already bound to these credentials.
            if (result := await self._ask(LOGIN, self._login))[:1] not in (b"\0", b"\2"):
                raise InvalidKey(f"login refused: {result.hex()}")
            self.connected = self._logged_in = True
            self._on_connection(True)
            await self._ask(QUERY_DPS, b"")
            await closed.wait()
            raise CannotConnect("connection lost")
        finally:
            for answer in self._answers.values():
                if not answer.done():
                    answer.set_exception(CannotConnect("connection lost"))
            self._answers.clear()
            if self.connected:
                self.connected = False
                self._on_connection(False)
            await client.disconnect()

    async def _ask(self, code: int, data: bytes) -> bytes:
        answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(ANSWER_SECONDS):
                await self._send(code, data, answer=answer)
                return await answer
        except TimeoutError as err:
            raise CannotConnect(f"no answer to message {code:#06x}") from err
        except (BleakError, OSError) as err:
            raise CannotConnect(f"{type(err).__name__}: {err}") from err
        finally:
            self._answers = {n: a for n, a in self._answers.items() if a is not answer}

    async def _send(
        self, code: int, data: bytes, answer_to: int = 0, answer: asyncio.Future | None = None
    ) -> int:
        async with self._send_lock:
            self._number += 1
            number = self._number
            if answer:
                self._answers[number] = answer
            flag = 4 if code == DEVICE_INFO else 5
            self._record("ble", "out", code=f"{code:#06x}")
            for packet in seal(self._keys[flag], flag, number, answer_to, code, data):
                await self._client.write_gatt_char(self._write_to, packet, False)
        return number

    def _received(self, _: Any, packet: bytearray) -> None:
        try:
            if (message := self._assembler.add(bytes(packet))) is not None:
                self._handle(*unseal(self._keys, message))
        except (InvalidKey, IndexError, ValueError, struct.error) as err:
            self._record("ble", "error", error=f"{type(err).__name__}: {err}")

    def _handle(self, number: int, answer_to: int, code: int, data: bytes) -> None:
        if answer := self._answers.get(answer_to):
            # The answers to device info and login hold secrets: record the code only.
            self._record("ble", "in", code=f"{code:#06x}", answer=True)
            if not answer.done():
                answer.set_result(data)
        elif code in (DPS, DPS_TIME, DPS_SIGNED, DPS_SIGNED_TIME):
            reply, pos, sent = b"", 0, None
            if code in (DPS_SIGNED, DPS_SIGNED_TIME):
                reply, pos = data[:3] + b"\0", 3
            if code in (DPS_TIME, DPS_SIGNED_TIME):
                size = 13 if data[pos] == 0 else 4
                stamp = data[pos + 1 : pos + 1 + size]
                sent = int(stamp) / 1000 if size == 13 else int.from_bytes(stamp, "big")
                pos += 1 + size
            dps = {
                dp: to_value(kind, value, self._enum_names.get(dp))
                for dp, (kind, value) in decode_dps(data[pos:]).items()
            }
            self._record("ble", "in", code=f"{code:#06x}", dps=dps, t=sent, raw=data.hex())
            self._reply(code, reply, number)
            if dps:
                self._on_dps(dps)
        elif code == TIME_TEXT:
            now = self._now()
            text = str(int(now.timestamp() * 1000)).encode()
            self._record("ble", "time", code=f"{code:#06x}")
            self._reply(code, text + struct.pack(">h", _zone(now)), number)
        elif code == TIME_FIELDS:
            now = self._now()
            fields = (now.year % 100, now.month, now.day, now.hour, now.minute, now.second)
            self._record("ble", "time", code=f"{code:#06x}")
            self._reply(code, struct.pack(">7Bh", *fields, now.weekday(), _zone(now)), number)
        elif code == NETWORK:
            # Sent after login and when the cloud is reached: 1 without the cloud, 0 with it.
            self._record("ble", "network", cloud=data[:1] == b"\0")
        else:
            self._record("ble", "in", code=f"{code:#06x}", raw=data.hex())

    def _reply(self, code: int, data: bytes, number: int) -> None:
        # A reply that hangs must not hold back the commands.
        send = self._send(code, data, answer_to=number)
        task = asyncio.create_task(asyncio.wait_for(send, ANSWER_SECONDS))
        self._tasks.add(task)
        task.add_done_callback(self._replied)

    def _replied(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and (err := task.exception()):
            self._record("ble", "error", error=f"{type(err).__name__}: {err}")


def _zone(now: datetime) -> int:
    """Return the UTC offset in hundredths of an hour."""
    offset = now.utcoffset()
    return int(offset.total_seconds() / 36) if offset else 0
