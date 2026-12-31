"""The Bluetooth link, against a feeder that speaks the protocol."""

import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bleak.exc import BleakError
import pytest

from custom_components.smart_pet_feeder import ble
from custom_components.smart_pet_feeder.client import CannotConnect, InvalidKey

KEY, UUID, DEVICE = "0123456789abcdef", "uuid567890123456", "test-device-0000000001"
SRAND = b"random"
NOW = datetime(2026, 12, 30, 23, 45, 6, tzinfo=timezone(timedelta(hours=3)))


class FakeBle:
    """The feeder's side of the connection."""

    def __init__(self, key=KEY):
        secret = key[:6].encode()
        self.keys = {4: hashlib.md5(secret).digest(), 5: hashlib.md5(secret + SRAND).digest()}
        self.services = SimpleNamespace(get_characteristic=lambda uuid: "2b10" in uuid)
        self.parts = ble.Assembler()
        self.got, self.number = [], 100
        self.disconnected = False

    async def start_notify(self, uuid, callback):
        self.notify = callback

    async def disconnect(self):
        self.disconnected = True

    def send(self, code, data, answer_to=0, flag=5):
        self.number += 1
        for packet in ble.seal(self.keys[flag], flag, self.number, answer_to, code, data):
            assert len(packet) <= 20
            self.notify(None, bytearray(packet))

    async def write_gatt_char(self, uuid, packet, response):
        message = self.parts.add(packet)
        if message is None:
            return
        try:
            number, answer_to, code, data = ble.unseal(self.keys, message)
        except InvalidKey:
            return
        self.got.append((code, answer_to, data))
        if answer_to:
            return
        if code == ble.DEVICE_INFO:
            info = bytes([4, 2, 3, 0, 0, 1]) + SRAND + bytes(34)
            self.send(code, info, number, flag=4)
        else:
            self.send(code, b"\0", number)


async def wait(check):
    async with asyncio.timeout(3):
        while not check():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


@pytest.fixture
async def link():
    links = []

    async def make(fake):
        seen = SimpleNamespace(dps={}, connection=[], records=[])

        async def connect(on_disconnect):
            fake.drop = on_disconnect
            return fake

        link = ble.BleLink(
            DEVICE, UUID, KEY, connect, {4: ["standby", "feeding", "done"]}, {1, 212},
            seen.dps.update, seen.connection.append,
            lambda source, kind, **k: seen.records.append((kind, k)), lambda: NOW,
        )
        links.append(link)
        link.start()
        return link, seen

    yield make
    for each in links:
        await each.stop()


async def test_login_and_query(link):
    fake = FakeBle()
    _, seen = await link(fake)
    await wait(lambda: len(fake.got) == 3)
    assert [code for code, _, _ in fake.got] == [ble.DEVICE_INFO, ble.LOGIN, ble.QUERY_DPS]
    assert fake.got[1][2] == (UUID + KEY[:6] + DEVICE).encode().ljust(44, b"\0")
    assert seen.connection == [True]
    assert KEY[:6] not in str(seen.records) and UUID not in str(seen.records)


async def test_refresh(link):
    fake = FakeBle()
    made, seen = await link(fake)
    await wait(lambda: len(fake.got) == 3)
    await made.refresh([1, 212])
    assert [(code, data) for code, _, data in fake.got[3:]] == [
        (ble.QUERY_DPS, b""),
        (ble.QUERY_DPS, bytes([1, 212])),
    ]


async def test_reports(link):
    fake = FakeBle()
    _, seen = await link(fake)
    await wait(lambda: seen.connection)
    plan = bytes([0x7F, 2, 0, 1, 1])
    dps = bytes([4, 4, 1, 1]) + bytes([1, 0, 5]) + plan + bytes([19, 5, 1, 4, 10, 2, 4, 0, 0, 0, 80, 101, 1, 1, 0])
    fake.send(ble.DPS, dps)
    assert seen.dps == {4: "feeding", 1: base64.b64encode(plan).decode(), 19: 4, 10: 80, 101: False}
    fake.send(ble.DPS_TIME, b"\1" + struct.pack(">I", 1798661807) + bytes([5, 2, 4, 0, 0, 0, 1]))
    assert seen.dps[5] == 1
    assert seen.records[-1][1]["t"] == 1798661807
    fake.send(ble.DPS_SIGNED, bytes([0, 7, 1, 4, 4, 1, 2]))
    assert seen.dps[4] == "done"
    await wait(lambda: len(fake.got) == 6)
    assert fake.got[-1][2] == bytes([0, 7, 1, 0])


async def test_time(link):
    fake = FakeBle()
    _, seen = await link(fake)
    await wait(lambda: len(fake.got) == 3)
    fake.send(ble.TIME_TEXT, b"")
    fake.send(ble.TIME_FIELDS, b"")
    await wait(lambda: len(fake.got) == 5)
    text, fields = fake.got[3], fake.got[4]
    assert text[1] == 104 and text[2] == str(int(NOW.timestamp() * 1000)).encode() + struct.pack(">h", 300)
    assert struct.unpack(">7Bh", fields[2]) == (26, 12, 30, 23, 45, 6, 2, 300)


async def test_network(link):
    fake = FakeBle()
    _, seen = await link(fake)
    await wait(lambda: seen.connection)
    fake.send(ble.NETWORK, b"\1")
    fake.send(ble.NETWORK, b"\0")
    assert [k for kind, k in seen.records if kind == "network"] == [{"cloud": False}, {"cloud": True}]


async def test_write_once(link):
    fake = FakeBle()
    each, seen = await link(fake)
    with pytest.raises(CannotConnect):
        await each.write(15, 40)
    await wait(lambda: len(fake.got) == 3)
    await each.write(15, 40)
    await each.write(1, base64.b64encode(b"\x7f\2\0\1\1").decode())
    await each.write(14, True)
    assert [data for _, _, data in fake.got[3:]] == [
        bytes([15, 2, 4, 0, 0, 0, 40]), bytes([1, 0, 5, 0x7F, 2, 0, 1, 1]), bytes([14, 1, 1, 1]),
    ]


async def test_wrong_key_and_lost_connection(link, monkeypatch):
    monkeypatch.setattr(ble, "ANSWER_SECONDS", 0.1)
    monkeypatch.setattr(ble, "FIRST_RETRY_SECONDS", 0.05)
    wrong = FakeBle("ffffffffffffffff")
    _, seen = await link(wrong)
    await wait(lambda: wrong.disconnected)
    assert not seen.connection
    fake = FakeBle()
    _, seen = await link(fake)
    await wait(lambda: seen.connection)
    fake.drop(fake)
    await wait(lambda: seen.connection == [True, False, True])


async def test_late_end_of_an_old_connection(link, monkeypatch):
    monkeypatch.setattr(ble, "FIRST_RETRY_SECONDS", 0.05)
    fake = FakeBle()
    _, seen = await link(fake)
    await wait(lambda: seen.connection)
    old = fake.drop
    old(fake)
    await wait(lambda: seen.connection == [True, False, True])
    old(fake)
    await asyncio.sleep(0.1)
    assert seen.connection == [True, False, True]


def test_advertised_uuid():
    product = b"anything16bytes!"
    key = hashlib.md5(product).digest()
    data = {ble.MANUFACTURER: bytes(6) + ble._aes(key, key, UUID.encode(), True)}
    assert ble.advertised_uuid({ble.SERVICE: b"\0" + product}, data) == UUID
    assert ble.advertised_uuid({}, data) is None
    assert ble.advertised_uuid({ble.SERVICE: b"\0" + product}, {}) is None


async def test_connection_lost_during_a_write(link, monkeypatch):
    """A command that got no answer fails, so that a missed meal is noticed."""
    fake = FakeBle()
    made, seen = await link(fake)
    await wait(lambda: seen.connection)
    monkeypatch.setattr(made, "_client", SimpleNamespace(write_gatt_char=AsyncMock()))
    write = asyncio.create_task(made.write(3, 1))
    await wait(lambda: made._answers)
    fake.drop(None)
    with pytest.raises(CannotConnect):
        await write


async def test_bluetooth_error_during_a_write(link, monkeypatch):
    fake = FakeBle()
    made, seen = await link(fake)
    await wait(lambda: seen.connection)
    broken = SimpleNamespace(write_gatt_char=AsyncMock(side_effect=BleakError("gone")))
    monkeypatch.setattr(made, "_client", broken)
    with pytest.raises(CannotConnect):
        await made.write(3, 1)
    assert not made._answers
