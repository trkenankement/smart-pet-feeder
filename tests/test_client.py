"""The client against a feeder that speaks the real protocol."""

import functools
import time

import pytest
import tinytuya

from custom_components.smart_pet_feeder import client, plan

from .fake_feeder import DEVICE_ID, KEY, FakeFeeder

pytestmark = pytest.mark.usefixtures("socket_enabled")


def wait(condition, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def feeder(monkeypatch):
    made = []

    def make(**kwargs):
        fake = FakeFeeder(**kwargs)
        made.append(fake)
        monkeypatch.setattr(
            client.tinytuya, "Device", functools.partial(tinytuya.Device, port=fake.port)
        )
        return fake

    yield make
    for fake in made:
        fake.close()


@pytest.fixture
def connect():
    clients = []

    def make():
        got, links = {}, []
        c = client.FeederClient(DEVICE_ID, "127.0.0.1", KEY, 3.3, got.update, links.append)
        clients.append(c)
        c.start()
        return c, got, links

    yield make
    for c in clients:
        c.stop()


def test_check(feeder):
    feeder()
    client.check(DEVICE_ID, "127.0.0.1", KEY, 3.3)


def test_check_wrong_key(feeder):
    feeder(key="fedcba9876543210")
    with pytest.raises(client.InvalidKey):
        client.check(DEVICE_ID, "127.0.0.1", KEY, 3.3)


def test_check_offline(feeder):
    feeder().close()
    with pytest.raises(client.CannotConnect):
        client.check(DEVICE_ID, "127.0.0.1", KEY, 3.3)


def test_push_and_write(feeder, connect):
    fake = feeder()
    c, got, links = connect()
    assert wait(lambda: links == [True])
    fake.push({"4": "feeding"})
    assert wait(lambda: got.get(4) == "feeding")
    c.write(3, 1).result(5)
    assert wait(lambda: fake.writes == [{"3": 1}])
    assert fake.connections == 1


def test_refresh(feeder, connect):
    fake = feeder()
    c, _, links = connect()
    assert wait(lambda: links == [True])
    c.refresh([1, 5, 10]).result(5)
    assert wait(lambda: fake.asked == [[1, 5, 10]])
    assert fake.writes == [] and fake.connections == 1


def test_feed_is_never_repeated(feeder, connect, monkeypatch):
    monkeypatch.setattr(client, "RETRY_SECONDS", 0.1)
    fake = feeder(drop_on_control=True)
    c, _, links = connect()
    assert wait(lambda: links == [True])
    c.write(3, 1).result(5)
    assert wait(lambda: fake.connections >= 2)
    time.sleep(3)
    assert fake.writes == [{"3": 1}]


def test_writes_are_spaced(feeder, connect):
    fake = feeder()
    c, _, links = connect()
    assert wait(lambda: links == [True])
    start = time.monotonic()
    futures = [c.write(dp, 1) for dp in (15, 16, 102)]
    for future in futures:
        future.result(8)
    assert time.monotonic() - start >= 2
    assert wait(lambda: fake.writes == [{"15": 1}, {"16": 1}, {"102": 1}])


def test_write_while_offline_is_not_kept(feeder, connect, monkeypatch):
    fake = feeder()
    fake.close()
    c, _, _ = connect()
    with pytest.raises(client.CannotConnect):
        c.write(3, 1).result(5)


def test_plan():
    text = "fwIAAQF/BB4BAX8HAAEBfwsAAQF/DwABAX8TAAEBfxYAAQE="
    meals = plan.decode(text)
    assert [(m.hour, m.minute) for m in meals] == [
        (2, 0), (4, 30), (7, 0), (11, 0), (15, 0), (19, 0), (22, 0)
    ]
    assert plan.encode(meals) == text
    assert plan.decode("AA==") == []
    assert plan.decode("AAA=") is None
    assert plan.decode(None) is None


def test_records_the_feeder_clock(feeder):
    fake = feeder()
    records, links = [], []
    c = client.FeederClient(
        DEVICE_ID, "127.0.0.1", KEY, 3.3, lambda dps: None, links.append,
        lambda source, kind, **details: records.append((source, kind, details)),
    )
    c.start()
    try:
        assert wait(lambda: links == [True])
        fake.push({"4": "standby"}, t=121)
        assert wait(lambda: ("lan", "in", {"dps": {"4": "standby"}, "t": 121}) in records)
        assert DEVICE_ID not in str(records)
    finally:
        c.stop()


def test_cancelled_feed_is_not_sent(feeder, connect, monkeypatch):
    """A command nobody waits for any more must not feed later, nor end the connection."""
    fake = feeder()
    c, _, links = connect()
    assert wait(lambda: links == [True])
    monkeypatch.setattr(client, "WRITE_GAP_SECONDS", 1)
    c.write(15, 40).result(5)
    late = c.write(3, 1)
    assert late.cancel()
    c.write(16, 1).result(5)
    assert wait(lambda: len(fake.writes) == 2)
    assert [list(dps) for dps in fake.writes] == [["15"], ["16"]]
    assert links == [True]
