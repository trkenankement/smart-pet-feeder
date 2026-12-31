"""The integration inside Home Assistant."""

from concurrent.futures import Future
from contextlib import asynccontextmanager
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.smart_pet_feeder import nearby
from custom_components.smart_pet_feeder.client import CannotConnect, InvalidKey, NotSent
from custom_components.smart_pet_feeder.const import DOMAIN
from custom_components.smart_pet_feeder.cloud import CloudError, CloudFeeder
from custom_components.smart_pet_feeder.diagnostics import async_get_config_entry_diagnostics
from custom_components.smart_pet_feeder.models import MODELS, find_model

DATA = {"model": "xenon_x8612", "host": "192.0.2.1", "device_id": "dev", "local_key": "key"}


class FakeClient:
    def __init__(self, device_id, host, key, protocol, on_dps, on_connection, on_record=None):
        self.on_dps, self.on_connection = on_dps, on_connection
        self.writes, self.online, self.stopped = [], True, False

    def start(self):
        self.on_connection(True)

    def stop(self):
        self.stopped = True

    def write(self, dp, value):
        future = Future()
        if self.online:
            self.writes.append((dp, value))
            future.set_result(None)
        else:
            future.set_exception(NotSent())
        return future


@pytest.fixture(autouse=True)
def custom(enable_custom_integrations, enable_bluetooth):
    pass


@pytest.fixture
async def setup(hass):
    async with running(hass, DATA) as result:
        yield result


@pytest.fixture
async def setup_ble(hass):
    async with running(hass, DATA | {"uuid": "uuid"}) as result:
        yield result


@asynccontextmanager
async def running(hass, data, **more):
    made = []
    with patch(
        "custom_components.smart_pet_feeder.feeder.FeederClient",
        lambda *a: made.append(FakeClient(*a)) or made[-1],
    ):
        entry = MockConfigEntry(domain=DOMAIN, data=data, unique_id="dev", **more)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        registry = er.async_get(hass)

        def eid(platform, key):
            return registry.async_get_entity_id(platform, DOMAIN, f"dev_{key}")

        yield entry, made[-1], eid
        entry.runtime_data.lan_connected = False  # Nobody answers a hand-over any more.
        await hass.config_entries.async_unload(entry.entry_id)
        assert made[-1].stopped


async def test_meal(hass, setup):
    _, client, eid = setup
    status = eid("sensor", "status")
    assert hass.states.get(status).state == "unknown"
    client.on_dps({4: "standby", 15: 100, 16: 1})
    await hass.async_block_till_done()
    assert hass.states.get(status).state == "standby"
    assert hass.states.get(eid("number", "volume")).state == "100"
    assert hass.states.get(eid("sensor", "last_feed")).state == "unknown"
    client.on_dps({4: "feeding"})
    client.on_dps({4: "done"})
    await hass.async_block_till_done()
    assert hass.states.get(status).state == "done"
    assert hass.states.get(eid("sensor", "last_feed")).state != "unknown"
    assert hass.states.get(eid("sensor", "feed_duration")).state != "unknown"
    assert client.writes == []


async def test_faults(hass, setup):
    _, client, eid = setup
    assert hass.states.get(eid("binary_sensor", "jam")).state == "unknown"
    for value, states in ((1, ["on", "off"]), (16, ["off", "on"]), (6, ["off", "off"])):
        client.on_dps({19: value})
        await hass.async_block_till_done()
        assert [hass.states.get(eid("binary_sensor", k)).state for k in ("jam", "battery_low")] == states
    assert eid("binary_sensor", "low") is None


async def test_refresh(hass, setup):
    _, client, eid = setup
    done = Future()
    done.set_result(None)
    with patch.object(client, "refresh", create=True, return_value=done) as refresh:
        await hass.services.async_call("button", "press", {"entity_id": eid("button", "refresh")}, blocking=True)
    refresh.assert_called_once_with([1, 2, 3, 4, 5, 10, 15, 16, 19, 101, 102])
    assert client.writes == []


async def test_feed(hass, setup):
    _, client, eid = setup

    async def press():
        await hass.services.async_call("button", "press", {"entity_id": eid("button", "feed")}, blocking=True)

    await press()
    assert client.writes == [(3, 1)]
    client.online = False
    with pytest.raises(HomeAssistantError):
        await press()
    client.on_connection(False)
    await hass.async_block_till_done()
    assert hass.states.get(eid("sensor", "status")).state == "unavailable"
    assert hass.states.get(eid("binary_sensor", "connection")).state == "off"


async def test_every_function_has_an_entity(hass, setup):
    entry, _, eid = setup
    keys = {e.unique_id.split("_", 1)[1] for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}
    assert keys >= {
        "next_meal", "meals_by", "meal_result", "quick_feed", "feed", "status", "dispensed",
        "battery", "volume", "voice_times", "fault_code", "indicator",
        "button_portions", *filter(None, MODELS["xenon_x8612"].faults),
    }


async def test_diagnostics(hass, setup):
    entry, client, _ = setup
    client.on_dps({4: "standby"})
    await hass.async_block_till_done()
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["reported"] == {"4": "standby"}
    assert not {"key", "dev", "192.0.2.1"} & set(map(str, data.values()))


async def test_diagnostics_hide_errors(hass, setup):
    """Bluetooth errors name the feeder and its address."""
    entry, _, _ = setup
    hass.config_entries.async_update_entry(entry, title="My feeder")
    error = "Failed: My feeder - 02:00:5E:10:00:01: at 192.0.2.1"
    entry.runtime_data._record("ble", "error", error=error)
    data = await async_get_config_entry_diagnostics(hass, entry)
    hidden = "**REDACTED**"
    assert data["records"][-1]["error"] == f"Failed: {hidden} - {hidden}: at {hidden}"
    assert entry.runtime_data.records[-1]["error"] == error


async def test_clock(hass, setup):
    entry, _, eid = setup
    feeder = entry.runtime_data
    for sent, state in ((120, "not_set"), (time.time(), "correct"), (time.time() + 90, "wrong"), (-1047781691, "wrong")):
        feeder._record("lan", "in", t=sent)
        feeder.notify()
        await hass.async_block_till_done()
        assert hass.states.get(eid("sensor", "clock")).state == state


async def test_connection_modes(hass, setup_ble):
    entry, client, eid = setup_ble
    feeder = entry.runtime_data
    select = eid("select", "connection_mode")
    assert hass.states.get(select).state == "auto"

    async def volume(value):
        target = {"entity_id": eid("number", "volume"), "value": value}
        await hass.services.async_call("number", "set_value", target, blocking=True)

    with patch.object(feeder.ble, "write") as write:
        await volume(30)
        assert client.writes == [(15, 30)] and not write.called
        client.on_connection(False)
        await hass.async_block_till_done()
        feeder.ble.connected = True
        await volume(40)
        write.assert_called_once_with(15, 40)
        data = await async_get_config_entry_diagnostics(hass, entry)
        assert data["records"][-1]["dps"] == {15: 40}
        assert "uuid" not in str(data) and "key" not in str(data)
        await hass.services.async_call(
            "select", "select_option", {"entity_id": select, "option": "bluetooth"}, blocking=True
        )
        assert client.stopped and feeder._client is None
        feeder.ble.connected = True
        await volume(50)
        write.assert_called_with(15, 50)
    feeder.ble.connected = False
    with patch.object(feeder.ble, "start") as start_ble:
        await feeder.async_set_mode("network")
        await hass.async_block_till_done()
    assert not start_ble.called and feeder.lan_connected


def test_models():
    ids = [i for m in MODELS.values() for i in m.product_ids]
    assert len(ids) == len(set(ids))
    assert find_model("mdcksua3gt0y2sl6").key == "xenon_x8612"
    assert find_model("other") is None and find_model(None) is None


FLOW = "custom_components.smart_pet_feeder.config_flow."


async def start(hass, step):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["menu_options"] == ["qr", "manual"]
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": step})


@pytest.mark.parametrize(("error", "key"), [(CannotConnect, "cannot_connect"), (InvalidKey, "invalid_auth")])
async def test_manual(hass, error, key):
    result = await start(hass, "manual")
    with patch(FLOW + "check", side_effect=error):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["errors"] == {"base": key}
    with patch(FLOW + "check"), patch("custom_components.smart_pet_feeder.async_setup_entry", return_value=True):
        with patch(FLOW + "async_find_uuid", return_value="uuid"):
            result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] == "create_entry"
    assert result["title"] == "Xenon Smart X8612"
    assert result["data"] == DATA | {"uuid": "uuid"}


async def scan(hass, feeders):
    result = await start(hass, "qr")
    with patch(FLOW + "CloudLogin") as login:
        login.return_value.qr_code.side_effect = [CloudError, "code"]
        login.return_value.feeders.side_effect = [CloudError, feeders]
        configure = hass.config_entries.flow.async_configure
        result = await configure(result["flow_id"], {"user_code": "abc"})
        assert result["errors"] == {"base": "user_code"}
        result = await configure(result["flow_id"], {"user_code": "abc"})
        assert result["step_id"] == "scan"
        result = await configure(result["flow_id"], {})
        assert result["errors"] == {"base": "not_scanned"}
        return await configure(result["flow_id"], {})


async def test_qr(hass):
    result = await scan(hass, [CloudFeeder("dev", "Feeder 1", "mdcksua3gt0y2sl6", "Feeder", "key", "uuid", "")])
    assert result["step_id"] == "pick"
    with patch(FLOW + "find_address", return_value="192.0.2.1"):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device_id": "dev"})
    assert result["step_id"] == "address"
    with patch(FLOW + "check"), patch("custom_components.smart_pet_feeder.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.1"})
    assert (result["title"], result["data"]) == ("Feeder 1", DATA | {"uuid": "uuid"})


async def test_qr_unsupported_feeder(hass):
    result = await scan(hass, [CloudFeeder("dev", "Feeder 1", "other", "Feeder 2", "key", "uuid", "1 meal_plan Raw {}")])
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device_id": "dev"})
    assert result["reason"] == "unsupported"
    assert result["description_placeholders"]["product_id"] == "other"


async def test_qr_no_feeder(hass):
    assert (await scan(hass, []))["reason"] == "no_feeders"


async def test_reconfigure(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="dev")
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    with patch(FLOW + "check") as check, patch("custom_components.smart_pet_feeder.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.2"})
        await hass.async_block_till_done()
    assert check.call_args.args == ("dev", "192.0.2.2", "key", 3.3)
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**DATA, "host": "192.0.2.2"}


async def test_find_uuid(hass, tmp_path):
    table = tmp_path / "arp"
    table.write_text("IP HW Flags MAC\n192.0.2.1 0x1 0x2 02:00:5e:00:53:aa * eth0\n")
    info = SimpleNamespace(address="AA:53:00:5E:00:03", service_data={}, manufacturer_data={})
    with (
        patch.object(nearby, "ARP_TABLE", table),
        patch.object(nearby.bluetooth, "async_discovered_service_info", return_value=[info]),
        patch.object(nearby, "advertised_uuid", return_value="uuid"),
    ):
        assert await nearby.async_find_uuid(hass, "192.0.2.1") == "uuid"
        assert await nearby.async_find_uuid(hass, "192.0.2.2") == ""
        assert await nearby.async_find(hass, "192.0.2.2", uuid="uuid") is info
    # Without the part that carries the uuid.
    with patch.object(nearby.bluetooth, "async_discovered_service_info", return_value=[info]):
        assert await nearby.async_find(hass, "192.0.2.2", "uuid", info.address) is info
        assert await nearby.async_find(hass, "192.0.2.2", "uuid") is None
