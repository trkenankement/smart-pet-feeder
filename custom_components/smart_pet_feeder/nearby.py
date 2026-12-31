"""Finds the feeder's Bluetooth advertisement from its network address."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .ble import advertised_uuid

ARP_TABLE = Path("/proc/net/arp")


def _mac(host: str) -> str | None:
    """Return the MAC address of a host this system has just talked to."""
    try:
        lines = ARP_TABLE.read_text(encoding="ascii").splitlines()[1:]
    except OSError:
        return None
    return next((parts[3] for line in lines if (parts := line.split())[:1] == [host]), None)


def bluetooth_address(mac: str) -> str:
    """Beken chips advertise the Wi-Fi address backwards, with the first byte raised by one."""
    parts = bytes.fromhex(mac.replace(":", ""))
    return bytes([*parts[:0:-1], (parts[0] + 1) & 0xFF]).hex(":").upper()


async def async_find(
    hass: HomeAssistant, host: str, uuid: str = "", address: str = ""
) -> bluetooth.BluetoothServiceInfoBleak | None:
    """Return the feeder's advertisement.

    The part with the uuid does not arrive every time, so the address counts too: the one
    seen before, or the one that follows from the Wi-Fi address.
    """
    if not address and (mac := await hass.async_add_executor_job(_mac, host)):
        address = bluetooth_address(mac)
    for info in bluetooth.async_discovered_service_info(hass, connectable=True):
        if info.address.upper() == address or (
            uuid and advertised_uuid(info.service_data, info.manufacturer_data) == uuid
        ):
            return info
    return None


async def async_find_uuid(hass: HomeAssistant, host: str) -> str:
    """Return the Tuya uuid the feeder at this address advertises, or nothing."""
    info = await async_find(hass, host)
    return advertised_uuid(info.service_data, info.manufacturer_data) or "" if info else ""
