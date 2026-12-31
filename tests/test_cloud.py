"""The QR sign-in, with Tuya replaced."""

from types import SimpleNamespace as Device
from unittest.mock import patch

import pytest

from custom_components.smart_pet_feeder import cloud


def test_feeders_only():
    strategy = {4: {"status_code": "feed_state", "config_item": {"valueType": "Enum", "valueDesc": "{}"}}}
    common = {"name": "n", "product_name": "p", "local_key": "k", "uuid": "u"}
    devices = [
        Device(id="1", category="cwwsq", product_id="x", local_strategy=strategy, **common),
        Device(id="2", category="dj", product_id="y", **common),
        Device(id="3", category="other", product_id="mdcksua3gt0y2sl6", **common),
    ]
    info = dict.fromkeys(("t", "uid", "expire_time", "access_token", "refresh_token", "terminal_id", "endpoint"), "")
    with patch.object(cloud, "LoginControl") as control, patch.object(cloud, "Manager") as manager:
        control.return_value.qr_code.return_value = {"success": True, "result": {"qrcode": "abc"}}
        control.return_value.login_result.return_value = (True, info)
        manager.return_value.device_map = {d.id: d for d in devices}
        login = cloud.CloudLogin("code")
        assert login.qr_code() == "tuyaSmart--qrLogin?token=abc"
        feeders = login.feeders()
        assert [f.device_id for f in feeders] == ["1", "3"]
        assert feeders[0].data_points == "4 feed_state Enum {}"
        control.return_value.login_result.return_value = (False, {"msg": "expired"})
        with pytest.raises(cloud.CloudError):
            login.feeders()
