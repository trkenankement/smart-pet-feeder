"""One-time QR sign-in, to fetch the local key. Nothing of it is stored.

It uses the Tuya sign-in of Home Assistant itself: the user scans the code with the
Smart Life or Tuya Smart app. After setup the feeder is controlled locally only.
"""

from __future__ import annotations

from dataclasses import dataclass

from tuya_sharing import LoginControl, Manager
from tuya_sharing.exceptions import TuyaSDKException

from homeassistant.components.tuya.const import TUYA_CLIENT_ID, TUYA_SCHEMA

from .models import find_model

FEEDER_CATEGORY = "cwwsq"


class CloudError(Exception):
    """Tuya refused the request."""


@dataclass
class CloudFeeder:
    """A feeder in the user's Tuya account."""

    device_id: str
    name: str
    product_id: str
    product_name: str
    local_key: str
    # Identifies the feeder over Bluetooth.
    uuid: str
    # What Tuya says the feeder supports, for requests to add a model.
    data_points: str


class CloudLogin:
    """QR sign-in. Every method blocks."""

    def __init__(self, user_code: str) -> None:
        self._user_code = user_code
        self._login = LoginControl()
        self._token = ""

    def qr_code(self) -> str:
        """Return the text for the QR code."""
        response = self._login.qr_code(TUYA_CLIENT_ID, TUYA_SCHEMA, self._user_code)
        if not response.get("success"):
            raise CloudError(response.get("msg"))
        self._token = response["result"]["qrcode"]
        return f"tuyaSmart--qrLogin?token={self._token}"

    def feeders(self) -> list[CloudFeeder]:
        """Return the feeders of the account, once the code has been scanned."""
        success, info = self._login.login_result(self._token, TUYA_CLIENT_ID, self._user_code)
        if not success:
            raise CloudError(info.get("msg"))
        token = {k: info[k] for k in ("t", "uid", "expire_time", "access_token", "refresh_token")}
        manager = Manager(
            TUYA_CLIENT_ID, self._user_code, info["terminal_id"], info["endpoint"], token, None
        )
        try:
            manager.update_device_cache()
        except (TuyaSDKException, AttributeError, KeyError, TypeError) as err:
            # The library passes on an error of the server as an empty answer.
            raise ConnectionError("Tuya answered with an error") from err
        return [
            CloudFeeder(
                device.id,
                device.name,
                device.product_id,
                device.product_name,
                getattr(device, "local_key", ""),
                getattr(device, "uuid", ""),
                _data_points(device),
            )
            for device in manager.device_map.values()
            if device.category == FEEDER_CATEGORY or find_model(device.product_id)
        ]


def _data_points(device: object) -> str:
    lines = []
    for dp, item in sorted((getattr(device, "local_strategy", None) or {}).items()):
        config = item.get("config_item", {})
        lines.append(
            f"{dp} {item.get('status_code')} {config.get('valueType')} {config.get('valueDesc')}"
        )
    return "\n".join(lines)
