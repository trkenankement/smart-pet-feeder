"""Attempts to break every part: wrong input, bad timing, damaged messages."""
# ruff: noqa: F811 - the fixtures of the other tests

import asyncio
import base64
from datetime import datetime, timedelta
import json
import struct
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from tuya_sharing.exceptions import ApiRequestException

from homeassistant.data_entry_flow import InvalidData
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.smart_pet_feeder import ble, client as lan, cloud, nearby, plan
from custom_components.smart_pet_feeder.const import DOMAIN
from custom_components.smart_pet_feeder.diagnostics import async_get_config_entry_diagnostics

from .test_ble import KEY, NOW, FakeBle, link, wait as ble_wait  # noqa: F401
from .test_client import connect, feeder as fake, wait  # noqa: F401
from .test_integration import DATA, FLOW, custom, running, setup_ble, start  # noqa: F401
from .test_meal_watch import DAILY, FEED, NOON, at, connect as link_state, feed, feeder, feeds, messages  # noqa: F401
from .test_meals import EVERY, SEVEN, confirming, save, settle, setup, shown  # noqa: F401

UTC = dt_util.UTC


def b64(*raw):
    return base64.b64encode(bytes(raw)).decode()


# --- The plan ---


@pytest.mark.parametrize("value", [None, 7, True, "", " ", "x", "!!!!", "AAA", b64(1, 2, 3), b64(0, 0), b64(127, 24, 0, 1, 1), b64(127, 0, 60, 1, 1), b64(127, 0, 0, 0, 1), b64(127, 0, 0, 17, 1), b64(127, 0, 0, 1, 2), b64(*[127, 7, 0, 1, 1] * 2, 1)])
def test_plan_damaged(value):
    assert plan.decode(value) is None
    assert not plan.same(value, value)


def test_plan_limits():
    meals = [plan.Meal(23, 59, 16, True, 1), plan.Meal(0, 0, 1, False, 0x40)] + [plan.Meal(h, 0, 1, True) for h in range(1, 9)]
    assert sorted(plan.decode(plan.encode(meals))) == sorted(meals) and len(meals) == 10
    for bit, day in enumerate(plan.DAYS):
        assert plan.Meal.from_data({"time": "00:00", "portions": 1, "days": [day], "enabled": True}).days == 0x40 >> bit


def test_plan_week_and_midnight():
    zone = dt_util.get_time_zone("Europe/Istanbul")
    sunday = datetime(2027, 1, 3, 23, 59, 30, tzinfo=zone)
    monday = plan.Meal(0, 0, 1, True, 0x40)
    assert plan.next_meal([monday], sunday) == datetime(2027, 1, 4, tzinfo=zone)
    assert plan.next_meal([monday], sunday + timedelta(seconds=30)) == datetime(2027, 1, 11, tzinfo=zone)
    assert plan.next_meal([plan.Meal(0, 0, 1, True, 0)], sunday) is None
    assert plan.due_between([monday], sunday, sunday + timedelta(seconds=30)) == [(datetime(2027, 1, 3, 21, tzinfo=UTC), 1)]
    year = datetime(2027, 12, 31, 23, 59, tzinfo=zone)
    assert plan.next_meal([plan.Meal(0, 0, 1, True)], year).year == 2028


@pytest.mark.parametrize("name", ["Europe/Berlin", "America/St_Johns", "Australia/Lord_Howe", "Asia/Kathmandu", "Pacific/Apia"])
def test_plan_every_meal_once_a_year(name):
    """Half-hour zones and clock changes: 365 days, no meal twice and none lost."""
    zone = dt_util.get_time_zone(name)
    meals = [plan.Meal(2, 30, 1, True), plan.Meal(1, 45, 1, True), plan.Meal(12, 0, 1, True)]
    now = datetime(2027, 1, 1, tzinfo=zone).astimezone(UTC)
    end, due = now + timedelta(days=365), []
    while now < end:
        later = now + timedelta(minutes=30)
        due += plan.due_between(meals, now.astimezone(zone), later.astimezone(zone))
        now = later
    assert len(due) == len({when for when, _ in due}) == 3 * 365


def test_plan_same_minute():
    """The phone app can make two meals for the same time: together they are one feeding."""
    now = datetime(2027, 1, 4, 7, 0, tzinfo=UTC)
    meals = [plan.Meal(7, 0, 1, True), plan.Meal(7, 0, 2, True, 0x40)]
    assert plan.due_between(meals, now - timedelta(minutes=1), now) == [(now, 3)]


# --- Following the meals ---


async def test_two_phone_meals_at_once(hass, at, hass_storage):
    meals = (DAILY, DAILY | {"portions": 1, "days": ["mon"]})
    async with feeder(hass, at, hass_storage, meals=meals, stored={"synced": plan.encode([plan.Meal.from_data(m) for m in meals], enabled=False)}) as (client, look, _, _):
        assert await look("07:00") == "waiting"
        feed(client)
        await settle(hass)
        assert await look("07:06") == "given"
        assert feeds(client) == [3] and messages(hass) == []


async def test_meals_a_minute_apart(hass, at, hass_storage):
    meals = tuple(DAILY | {"time": f"07:0{i}"} for i in range(4))
    async with feeder(hass, at, hass_storage, meals=meals, stored={"synced": plan.encode([plan.Meal.from_data(m) for m in meals], enabled=False)}) as (client, look, eid, _):
        for i in range(4):
            await look(f"07:0{i}")
            at(f"07:0{i}:04")
            feed(client)
            await settle(hass)
        assert feeds(client) == [2] * 4 and messages(hass) == []
        assert hass.states.get(eid("sensor", "meal_result")).attributes["missed"] == []


async def test_same_look_many_times(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage) as (client, look, _, entry):
        await asyncio.gather(*(entry.runtime_data.watch.async_look(at("07:00")) for _ in range(20)))
        connect_all = [link_state(client, True) for _ in range(20)]
        await settle(hass)
        assert connect_all and feeds(client) == [2]


async def test_connection_flaps(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage, online=False) as (client, look, _, _):
        await look("07:00")
        for second in range(30):
            at(f"07:01:{second:02}")
            link_state(client, second % 2 == 0)
        await settle(hass)
        assert len(feeds(client)) <= 1
        link_state(client, True)
        await settle(hass)
        assert feeds(client) == [2]


async def test_no_late_meal_after_the_setting_is_changed(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage, online=False) as (client, look, _, entry):
        await look("07:00")
        hass.config_entries.async_update_entry(entry, options={**entry.options, "late_meals": "0"})
        await settle(hass)
        at("07:10")
        link_state(client, True)
        await settle(hass)
        assert await look("07:11") == "missed" and feeds(client) == []


async def test_changed_to_the_feeder_while_waiting(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage, online=False) as (client, look, _, entry):
        await look("07:00")
        hass.config_entries.async_update_entry(entry, options={**entry.options, "meals_by": "feeder"})
        at("07:10")
        link_state(client, True)
        await settle(hass)
        await look("07:11")
        # That meal was still up to Home Assistant. The next ones are not.
        assert feeds(client) == [2] and entry.runtime_data.giver == "feeder"
        await look("12:01")
        assert feeds(client) == [2]


async def test_a_week_away(hass, at, hass_storage):
    """Only the last day is looked at, and one meal at most is given."""
    before = {"watch": {"checked": at("06:30").isoformat(), "meal": None, "result": None, "missed": [], "portions": 1, "to_send": False}}
    async with feeder(hass, at, hass_storage, start="12:05 7", stored=before) as (client, look, eid, _):
        await look("12:06 7")
        assert feeds(client) == [1]
        assert len(hass.states.get(eid("sensor", "meal_result")).attributes["missed"]) == 1


async def test_missed_list_is_limited(hass, at, hass_storage):
    async with feeder(hass, at, hass_storage, online=False, late="0") as (_, look, eid, _):
        for day in range(15):
            await look(f"07:01 {day}")
            await look(f"12:01 {day}")
        assert len(hass.states.get(eid("sensor", "meal_result")).attributes["missed"]) == 20


async def test_everything_paused(hass, at, hass_storage):
    meals = (DAILY | {"enabled": False},)
    async with feeder(hass, at, hass_storage, meals=meals) as (client, look, eid, _):
        assert await look("07:00") == "unknown"
        assert feeds(client) == [] and hass.states.get(eid("sensor", "next_meal")).state == "unknown"


async def test_feeding_long_after(hass, at, hass_storage):
    """A feeding hours later does not make a missed meal a given one."""
    async with feeder(hass, at, hass_storage) as (client, look, _, _):
        await look("07:00")
        assert await look("07:05") == "missed"
        at("09:00")
        feed(client)
        await settle(hass)
        assert await look("09:01") == "missed"


# --- Local network ---


network = pytest.mark.usefixtures("socket_enabled")


def raw_push(fake, data):
    fake._send(fake.conn, 0, 8, b"3.3" + bytes(12) + fake._encrypt(data))


@network
@pytest.mark.parametrize("data", [b"", b"{", b"[]", b"null", b'"x"', b"\xff\xfe", b'{"dps": null}', b'{"dps": []}', b'{"dps": [1]}', b'{"dps": "x"}', b'{"dps": {"abc": 1}}', b'{"dps": {"4": null}}', b'{"dps": {}}', b"7", b'{"t": "x", "dps": {"15": 1}}'])
def test_lan_damaged_message(fake, connect, monkeypatch, data):
    """A damaged message may cost the connection, but never the thread."""
    monkeypatch.setattr(lan, "RETRY_SECONDS", 0.1)
    f = fake()
    _, got, links = connect()
    assert wait(lambda: links and links[-1])
    raw_push(f, data)
    time.sleep(0.3)
    assert wait(lambda: links[-1])

    def pushed():
        try:
            f.push({"15": 77})
        except OSError:
            return False
        return wait(lambda: got.get(15) == 77, 0.4)

    assert wait(pushed)


@network
def test_lan_garbage_bytes(fake, connect, monkeypatch):
    monkeypatch.setattr(lan, "RETRY_SECONDS", 0.1)
    f = fake()
    _, got, links = connect()
    assert wait(lambda: links and links[-1])
    f.conn.sendall(b"\0garbage\xff" * 50)

    def pushed():
        try:
            f.push({"15": 78})
        except OSError:
            return False
        return wait(lambda: got.get(15) == 78, 0.4)

    assert wait(pushed, 12)


@network
def test_lan_connection_lost_ten_times(fake, connect, monkeypatch):
    monkeypatch.setattr(lan, "RETRY_SECONDS", 0.05)
    f = fake()
    c, _, links = connect()
    assert wait(lambda: links and links[-1])
    for n in range(10):
        f.conn.shutdown(2)
        assert wait(lambda n=n: f.connections == n + 2)
    c.write(15, 5).result(3)
    assert f.writes == [{"15": 5}]


@network
def test_lan_stop_cancels_waiting_commands(fake, connect):
    f = fake()
    c, _, links = connect()
    assert wait(lambda: links and links[-1])
    futures = [c.write(15, n) for n in range(5)]
    c.stop()
    for future in futures[1:]:
        with pytest.raises(lan.CannotConnect):
            future.result(1)
    assert len(f.writes) <= 1 and not c._thread.is_alive()
    with pytest.raises(lan.CannotConnect):
        c.write(3, 1).result(1)


@network
def test_lan_two_threads_writing(fake, connect, monkeypatch):
    monkeypatch.setattr(lan, "WRITE_GAP_SECONDS", 0)
    f = fake()
    c, _, links = connect()
    assert wait(lambda: links and links[-1])
    threads = [threading.Thread(target=lambda n=n: [c.write(15, n * 10 + i).result(8) for i in range(5)]) for n in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(9)
    assert wait(lambda: len(f.writes) == 15) and len({w["15"] for w in f.writes}) == 15


@network
@pytest.mark.parametrize(("host", "key"), [("", KEY), ("auto", KEY), ("0.0.0.0", KEY), ("not a host", KEY), ("256.1.1.1", KEY), ("127.0.0.1", ""), ("127.0.0.1", "short"), ("127.0.0.1", "ş" * 16), ("127.0.0.1", "x" * 40)])
def test_lan_wrong_settings(fake, host, key):
    fake()
    with patch.object(sys.modules["tinytuya.core.XenonDevice"], "find_device", return_value={"ip": None}):
        with pytest.raises((lan.CannotConnect, lan.InvalidKey, ValueError)):
            lan.check("test-device-0000000001", host, key, 3.3)


# --- Bluetooth ---


async def ready(link, fake=None):
    fake = fake or FakeBle()
    made, seen = await link(fake)
    await ble_wait(lambda: made.connected)
    return fake, made, seen


@pytest.mark.parametrize("packet", [b"", b"\0", b"\0\xff", b"\xff" * 20, b"\0\x05\x30", b"\x05abc", b"\0\x21\x30" + bytes(17), b"\0\x00\x30"])
async def test_ble_damaged_packet(link, packet):
    fake, made, seen = await ready(link)
    fake.notify(None, bytearray(packet))
    fake.send(ble.DPS, ble.encode_dp(15, 66))
    await ble_wait(lambda: seen.dps.get(15) == 66)
    assert made.connected


async def test_ble_lost_repeated_and_mixed_packets(link):
    fake, _, seen = await ready(link)
    packets = ble.seal(fake.keys[5], 5, 500, 0, ble.DPS, ble.encode_dp(1, b64(*[127, 7, 0, 1, 1] * 10), True))
    assert len(packets) > 4
    for order in (packets[1:], packets[:2] + packets[3:], [packets[1], packets[0], *packets[2:]], packets[:3] + packets[2:]):
        for packet in order:
            fake.notify(None, bytearray(packet))
        assert 1 not in seen.dps
    for packet in packets:
        fake.notify(None, bytearray(packet))
    assert len(plan.decode(seen.dps[1])) == 10


@pytest.mark.parametrize(("code", "data"), [(ble.DPS_TIME, b""), (ble.DPS_TIME, b"\0abc"), (ble.DPS_TIME, b"\0" + b"x" * 13), (ble.DPS_SIGNED, b""), (ble.DPS_SIGNED_TIME, b"\1\2"), (ble.DPS, b"\x04\x04"), (0x7777, b"\1"), (ble.NETWORK, b"")])
async def test_ble_damaged_content(link, code, data):
    fake, made, seen = await ready(link)
    fake.send(code, data)
    fake.send(ble.DPS, ble.encode_dp(15, 67))
    await ble_wait(lambda: seen.dps.get(15) == 67)
    assert made.connected


async def test_ble_changed_byte_is_noticed(link):
    fake, _, seen = await ready(link)
    for position in range(4, 19):
        packets = [bytearray(p) for p in ble.seal(fake.keys[5], 5, 900, 0, ble.DPS, ble.encode_dp(15, 12))]
        packets[-1][-1 - position % (len(packets[-1]) - 1)] ^= 0x5A
        for packet in packets:
            fake.notify(None, packet)
    assert 15 not in seen.dps


async def test_ble_unknown_state(link):
    fake, _, seen = await ready(link)
    fake.send(ble.DPS, bytes([4, ble.ENUM, 1, 9]))
    assert seen.dps[4] == 9


async def test_ble_refused_command(link):
    fake, made, _ = await ready(link)
    send = fake.send
    fake.send = lambda code, data, *a, **k: send(code, b"\1" if code == ble.WRITE_DPS else data, *a, **k)
    with pytest.raises(lan.CannotConnect):
        await made.write(3, 1)


async def test_ble_stuck_reply_does_not_block(link, monkeypatch):
    """A Bluetooth stack that hangs while answering must not hold the line for ever."""
    monkeypatch.setattr(ble, "ANSWER_SECONDS", 0.3)
    fake, made, _ = await ready(link)
    write, stuck = fake.write_gatt_char, True

    async def hang(*args):
        if stuck:
            await asyncio.sleep(60)
        await write(*args)

    fake.write_gatt_char = hang
    fake.send(ble.TIME_FIELDS, b"")
    await asyncio.sleep(0.5)
    stuck = False
    await made.write(15, 30)
    assert fake.got[-1][0] == ble.WRITE_DPS


async def test_ble_stop_during_a_write(link):
    fake, made, _ = await ready(link)

    async def silent(*args):
        return None

    fake.write_gatt_char = silent
    task = asyncio.create_task(made.write(3, 1))
    await asyncio.sleep(0.05)
    await made.stop()
    with pytest.raises(lan.CannotConnect):
        await task
    with pytest.raises(lan.CannotConnect):
        await made.write(3, 1)


@pytest.mark.parametrize("zone", ["Asia/Kathmandu", "America/St_Johns", "UTC"])
def test_ble_zone(zone):
    now = datetime(2027, 1, 1, tzinfo=dt_util.get_time_zone(zone))
    assert struct.pack(">h", ble._zone(now)) and ble._zone(now) == {"Asia/Kathmandu": 575, "America/St_Johns": -350, "UTC": 0}[zone]


@pytest.mark.parametrize(("service", "manufacturer"), [({}, {}), ({ble.SERVICE: b""}, {}), ({ble.SERVICE: b"\0key"}, {ble.MANUFACTURER: b"x"}), ({ble.SERVICE: b"\1key"}, {ble.MANUFACTURER: bytes(22)})])
def test_ble_foreign_advertisement(service, manufacturer):
    assert ble.advertised_uuid(service, manufacturer) is None


async def test_arp_table(hass, tmp_path):
    table = tmp_path / "arp"
    for text, mac in (("", None), ("IP HW\n", None), ("IP HW\n\n192.0.2.1 0x1 0x0 00:00:00:00:00:00 * eth0\n", "00:00:00:00:00:00")):
        table.write_text(text)
        with patch.object(nearby, "ARP_TABLE", table):
            assert nearby._mac("192.0.2.1") == mac
    with patch.object(nearby, "ARP_TABLE", tmp_path / "none"):
        assert nearby._mac("192.0.2.1") is None


# --- Setup screens ---


@pytest.mark.parametrize("change", [{"host": " "}, {"device_id": " "}, {"local_key": " "}, {"host": "auto"}, {"local_key": "ş" * 16}])
async def test_manual_nonsense(hass, change):
    result = await start(hass, "manual")
    with patch("tinytuya.core.XenonDevice.socket.socket.connect", side_effect=OSError), patch("tinytuya.scanner.devices", return_value={}, create=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA | change)
    assert result["type"] == "form" and result["errors"]


async def test_manual_twice(hass, setup):
    result = await start(hass, "manual")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA | {"device_id": " dev "})
    assert result["reason"] == "already_configured"


async def test_reconfigure_keeps_the_key(hass, setup):
    entry, _, _ = setup
    result = await entry.start_reconfigure_flow(hass)
    with patch(FLOW + "check"):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": " 192.0.2.1 ", "local_key": "  "})
    assert result["reason"] == "reconfigure_successful" and entry.data == DATA


@pytest.mark.parametrize("meals", [[SEVEN | {"time": "25:00"}], [SEVEN | {"time": "x"}], [SEVEN, SEVEN | {"time": "07:00:30", "days": EVERY}], [SEVEN | {"time": "07:00:00"}, SEVEN | {"time": "7:00"}]])
async def test_meals_odd_times(hass, setup, meals):
    entry, client, _ = setup
    result = await save(hass, entry, *meals)
    assert result.get("errors") and client.writes == []


@pytest.mark.parametrize("change", [{"portions": 0}, {"portions": 17}, {"portions": "x"}, {"days": ["Pzt"]}, {"off": ["x"]}, {"more": 1}, {"time": None}])
async def test_meals_impossible_values(hass, setup, change):
    entry, client, _ = setup
    with pytest.raises(InvalidData):
        await save(hass, entry, SEVEN | change)
    assert client.writes == [] and "meals" not in entry.options


async def test_meals_same_time_on_other_days(hass, setup):
    """One time is one row, also when the days differ."""
    entry, client, _ = setup
    result = await save(hass, entry, SEVEN, SEVEN | {"days": ["Sun"], "portions": 3})
    assert result["errors"] == {"base": "same_time"} and client.writes == []


async def test_ten_meals(hass, setup, freezer):
    freezer.move_to("2027-01-04 12:20:00+00:00")
    entry, client, _ = setup
    result = await save(hass, entry, *(SEVEN | {"time": f"{h:02}:59", "portions": 16, "days": EVERY} for h in range(10)))
    assert result["reason"] == "saved" and len(plan.decode(client.writes[-1][1])) == 10


async def test_two_windows(hass, setup, freezer):
    freezer.move_to("2027-01-04 12:20:00+00:00")
    """Two open lists: the last one saved counts, and nothing is mixed."""
    entry, client, _ = setup
    flows = hass.config_entries.subentries
    one, two = [await flows.async_init((entry.entry_id, "meal"), context={"source": "user"}) for _ in range(2)]
    await flows.async_configure(one["flow_id"], {"meals": [SEVEN]})
    await flows.async_configure(two["flow_id"], {"meals": [SEVEN | {"time": "09:00"}]})
    await settle(hass)
    assert [m["time"] for m in entry.options["meals"]] == ["09:00"]
    assert plan.decode(client.writes[-1][1])[0].hour == 9


async def test_phone_makes_a_meal_without_days(hass, setup):
    """A single meal of the phone app has no days."""
    entry, client, eid = setup
    client.on_dps({1: b64(0, 7, 0, 1, 1)})
    await settle(hass)
    assert entry.options["meals"][0]["days"] == [] and await shown(hass, entry)
    assert hass.states.get(eid("sensor", "next_meal")).state == "unknown"


# --- Entities and the feeder core ---


@pytest.mark.parametrize(("dp", "value"), [(4, None), (4, "strange"), (4, 9), (4, [1]), (5, "x"), (10, None), (10, "x"), (10, -1), (10, 999), (15, "x"), (19, None), (19, "x"), (19, -1), (101, None), (101, "x"), (1, None), (1, "x"), (1, 5), (999, "x")])
async def test_strange_report(hass, setup, dp, value):
    """One value that makes no sense must not stop the others."""
    entry, client, eid = setup
    client.on_dps({dp: value})
    await hass.async_block_till_done()
    client.on_dps({4: "feeding", 101: False, 15: 44})
    await hass.async_block_till_done()
    assert hass.states.get(eid("sensor", "status")).state == "feeding"
    assert hass.states.get(eid("number", "volume")).state == "44"
    assert hass.states.get(eid("switch", "indicator")).state == "off"
    assert hass.states.get(eid("sensor", "last_feed")).state != "unknown"


@pytest.mark.parametrize("t", [0, -1, 2**31, 2**40, True, 1.5, "x", None])
async def test_strange_clock(hass, setup, t):
    entry, _, eid = setup
    entry.runtime_data._record("lan", "in", t=t)
    entry.runtime_data.notify()
    assert hass.states.get(eid("sensor", "clock")).state in ("unknown", "correct", "wrong", "not_set")


@pytest.mark.parametrize(("domain", "key", "value"), [("number", "portions", 0), ("number", "portions", 17), ("number", "volume", -1), ("number", "volume", 101), ("number", "voice_times", 6), ("number", "button_portions", 17)])
async def test_number_limits(hass, setup, domain, key, value):
    _, client, eid = setup
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(domain, "set_value", {"entity_id": eid(domain, key), "value": value}, blocking=True)
    assert client.writes == []


async def test_lost_during_a_press(hass, setup):
    """The connection goes between the click and the sending: an error, and no late feeding."""
    entry, client, eid = setup
    client.online = False
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("button", "press", {"entity_id": eid("button", "feed")}, blocking=True)
    client.online = True
    client.on_connection(True)
    await settle(hass)
    assert client.writes == []


async def test_doubled_reports(hass, setup):
    """Network and Bluetooth both report the same feeding."""
    entry, client, _ = setup
    for state in ("feeding", "feeding", "done", "done", "standby", "standby"):
        client.on_dps({4: state})
    await hass.async_block_till_done()
    assert len(entry.runtime_data.feeds) == 1


async def test_mode_changed_quickly(hass):
    """Two changes at once must not leave a second connection behind."""
    made = []

    class Slow:
        def __init__(self, *args):
            self.on_connection, self.running = args[5], False
            made.append(self)

        def start(self):
            self.running = True

        def stop(self):
            time.sleep(0.05)
            self.running = False

    async with running(hass, DATA | {"uuid": "uuid"}) as (entry, _, _):
        feeder = entry.runtime_data
        with patch("custom_components.smart_pet_feeder.feeder.FeederClient", Slow), patch.object(feeder.ble, "start"):
            await asyncio.gather(*(feeder.async_set_mode(mode) for mode in ("network", "auto", "network", "auto")))
            assert sum(client.running for client in made) == 1
            await asyncio.gather(feeder.async_set_mode("network"), feeder.async_stop())
            assert not any(client.running for client in made)
        feeder._start_lan()


async def test_reload_many_times(hass, setup):
    entry, _, _ = setup
    before = threading.active_count()
    for _ in range(5):
        await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state.value == "loaded" and threading.active_count() <= before + 1
    assert len(entry.runtime_data._stop_timers) == 3


async def test_removed_for_good(hass, hass_storage, at):
    async with feeder(hass, at, hass_storage) as (client, look, _, entry):
        await look("07:01")
        await hass.config_entries.async_remove(entry.entry_id)
        await settle(hass)
        assert f"{DOMAIN}.w" not in hass_storage
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup("w")


@pytest.mark.parametrize("data", [{}, {"giver": "feeder", "feeds": None}, {"feeds": [None, "x"]}, {"synced": 5}, {"mode": "x"}, {"watch": {"checked": "x"}}, {"watch": {"missed": None}}, {"giver": "nobody"}])
async def test_damaged_storage(hass, hass_storage, at, data):
    """A damaged file must not keep the feeder from starting."""
    hass_storage[f"{DOMAIN}.w"] = {"version": 1, "minor_version": 1, "key": f"{DOMAIN}.w", "data": data}
    async with feeder(hass, at, hass_storage) as (client, look, _, entry):
        await look("06:59")
        assert entry.state.value == "loaded"


async def test_diagnostics_can_be_saved(hass, setup):
    """Whatever the feeder sends, the file can be written and names nobody."""
    entry, client, _ = setup
    client.on_dps({4: [1], 77: {"a": None}, 1: "x"})
    entry.runtime_data._record("ble", "error", error="02-00 02:00:5e:10:00:01 key dev 192.0.2.1")
    await hass.async_block_till_done()
    text = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    assert "02:00:5e" not in text and "192.0.2.1" not in text


async def test_months_of_messages(hass, setup):
    entry, client, _ = setup
    for n in range(6000):
        entry.runtime_data._handle_dps({4: "feeding" if n % 2 else "done"})
        entry.runtime_data._record("lan", "in", dps={4: n})
    await hass.async_block_till_done()
    assert len(entry.runtime_data.feeds) == 20 and len(entry.runtime_data.records) == 5000


# --- Sign-in, settings, several feeders ---


INFO = dict.fromkeys(("t", "uid", "expire_time", "access_token", "refresh_token", "terminal_id", "endpoint"), "")


@pytest.mark.parametrize("error", [ApiRequestException(error_code=1, error_message="x"), TypeError(), AttributeError(), KeyError("x"), TimeoutError(), OSError()])
async def test_account_errors(hass, error):
    """Whatever Tuya does wrong, the window stays open with a message, and the next try works."""
    result = await start(hass, "qr")
    configure = hass.config_entries.flow.async_configure
    with patch.object(cloud, "LoginControl") as control, patch.object(cloud, "Manager") as manager:
        control.return_value.qr_code.side_effect = [OSError(), {"success": False}, {"success": True, "result": {"qrcode": "abc"}}]
        control.return_value.login_result.return_value = (True, INFO)
        manager.return_value.update_device_cache.side_effect = [error, None]
        manager.return_value.device_map = {}
        for expected in ("cloud", "user_code"):
            result = await configure(result["flow_id"], {"user_code": " abc "})
            assert result["errors"] == {"base": expected}
        result = await configure(result["flow_id"], {"user_code": "abc"})
        result = await configure(result["flow_id"], {})
        assert result["errors"] == {"base": "cloud"}
        assert (await configure(result["flow_id"], {}))["reason"] == "no_feeders"


def test_account_odd_devices():
    """Devices without a key, without a list of functions, or with an incomplete one."""
    login = cloud.CloudLogin("code")
    login._login = SimpleNamespace(login_result=lambda *a: (True, INFO))
    common = {"name": "n", "product_name": "p", "category": "cwwsq", "product_id": "x"}
    devices = [SimpleNamespace(id="1", **common), SimpleNamespace(id="2", local_strategy=None, **common), SimpleNamespace(id="3", local_strategy={1: {}}, **common)]
    with patch.object(cloud, "Manager") as manager:
        manager.return_value.device_map = {device.id: device for device in devices}
        assert [(f.local_key, f.data_points) for f in login.feeders()] == [("", ""), ("", ""), ("", "1 None None None")]


@pytest.mark.parametrize("change", [{"meals_by": "nobody"}, {"battery_limit": "15"}, {"battery_limit": ""}, {"late_meals": "45"}, {"cleaning_days": "31"}, {"desiccant_days": 30}, {"more": 1}])
async def test_settings_impossible_values(hass, setup, change):
    entry, _, _ = setup
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(result["flow_id"], {"meals_by": "auto", "battery_limit": "20", "late_meals": "30"} | change)
    assert entry.options == {}


@pytest.mark.parametrize(("level", "fault", "giver"), [(19, 0, "home_assistant"), (20, 0, "feeder"), (29, 0, "feeder"), (30, 0, "feeder"), (0, 0, "home_assistant"), (100, 16, "home_assistant"), (100, 1, "feeder"), (None, None, "feeder")])
async def test_automatic_limits(hass, setup, level, fault, giver):
    """The exact limits: below 20 %, or a low battery reported by the feeder itself."""
    entry, client, _ = setup
    await save(hass, entry, SEVEN)
    client.on_dps({10: level, 19: fault})
    await settle(hass)
    assert entry.runtime_data.wanted_giver == giver


async def test_automatic_does_not_swing(hass, setup):
    """Between 20 % and 30 % nothing changes, however the level moves."""
    entry, client, _ = setup
    await save(hass, entry, SEVEN)
    feeder, seen = entry.runtime_data, []
    for level in (25, 19, 20, 29, 21, 30, 29, 20):
        client.on_dps({10: level})
        await settle(hass)
        feeder._decided = feeder.wanted_giver
        seen.append(feeder._decided == "home_assistant")
    assert seen == [False, True, True, True, True, False, False, False]


async def test_two_feeders(hass, setup):
    """What one feeder does never reaches the other."""
    one, client, _ = setup
    async with running(hass, DATA | {"device_id": "dev2"}) as (two, client2, _):
        client.on_dps({4: "feeding"})
        await save(hass, one, SEVEN)
        await hass.async_block_till_done()
        assert client2.writes == [] and "meals" not in two.options
        assert len(one.runtime_data.feeds) == 1 and not two.runtime_data.feeds
        client.on_connection(False)
        await hass.async_block_till_done()
        assert two.runtime_data.connected and not one.runtime_data.connected
