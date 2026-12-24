# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2026 W. Gentine
"""Shelly identity strings, advertise-address selection, and env parsing."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from app.config import Settings, detect_lan_ip, get_settings

# pydantic-settings maps these field names to the same env keys, case-insensitively.
_SETTINGS_ENV_KEYS = {
    "ALFEN_HOST",
    "ALFEN_PORT",
    "ALFEN_SLAVE_ID",
    "ALFEN_POLL_INTERVAL",
    "ALFEN_CONNECT_TIMEOUT",
    "SHELLY_DEVICE_ID",
    "SHELLY_MAC",
    "SHELLY_MODEL",
    "SHELLY_FIRMWARE",
    "SHELLY_FW_ID",
    "SHELLY_APP",
    "SHELLY_SN",
    "SHELLY_WIFI_SSID",
    "SHELLY_TZ",
    "SHELLY_LAT",
    "SHELLY_LON",
    "ALFEN_USE_ENERGY",
    "HTTP_PORT",
    "SHELLY_MODBUS_ENABLE",
    "SHELLY_MODBUS_PORT",
    "SHELLY_MODBUS_UNIT_ID",
    "SHELLY_ADVERTISE_IP",
    "MDNS_ENABLE",
    "STATE_PATH",
    "LOG_LEVEL",
}


def _without_settings_env() -> dict[str, str]:
    cleaned = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in _SETTINGS_ENV_KEYS
    }
    return cleaned


class SettingsIdentityTests(unittest.TestCase):
    def test_hostname_and_explicit_advertise_address(self) -> None:
        settings = Settings(
            alfen_host="10.0.0.5",
            shelly_advertise_ip="10.1.2.3",
            shelly_device_id="AbC",
            shelly_mac="aa:bb:cc:dd:ee:ff",
        )
        self.assertEqual(settings.advertise_ip, "10.1.2.3")
        self.assertEqual(settings.device_hostname, "shellypro3em63-abc")
        self.assertEqual(settings.mac_no_colons, "AABBCCDDEEFF")
        self.assertEqual(settings.mdns_server_hostname, "ShellyPro3EM63-AABBCCDDEEFF")

    def test_lan_ip_uses_udp_socket_and_falls_back_when_it_fails(self) -> None:
        with patch("app.config.socket.socket") as factory:
            sock = factory.return_value
            sock.__enter__.return_value = sock
            sock.getsockname.return_value = ("192.168.5.5", 9999)
            self.assertEqual(detect_lan_ip(), "192.168.5.5")
            sock.connect.assert_called_once_with(("8.8.8.8", 80))

            sock.connect.side_effect = OSError("down")
            self.assertEqual(detect_lan_ip(), "127.0.0.1")

        settings = Settings(alfen_host="10.0.0.5", shelly_advertise_ip=None)
        with patch("app.config.detect_lan_ip", return_value="192.168.8.8"):
            self.assertEqual(settings.advertise_ip, "192.168.8.8")


class SettingsEnvTests(unittest.TestCase):
    def test_documented_defaults_keep_integrated_energy_and_modbus_on(self) -> None:
        """Docker and compose omit most keys; a flipped default would hide the meter."""
        with patch.dict(os.environ, _without_settings_env(), clear=True):
            settings = Settings(alfen_host="10.0.0.9", _env_file=None)

        self.assertFalse(settings.alfen_use_energy)
        self.assertTrue(settings.shelly_modbus_enable)
        self.assertTrue(settings.mdns_enable)
        self.assertEqual(settings.http_port, 80)
        self.assertEqual(settings.shelly_modbus_port, 502)
        self.assertEqual(settings.alfen_port, 502)
        self.assertEqual(settings.state_path, "/data/state.json")

    def test_env_strings_parse_metering_and_discovery_flags(self) -> None:
        env = _without_settings_env()
        env.update(
            {
                "ALFEN_HOST": "192.168.30.145",
                "ALFEN_PORT": "1502",
                "ALFEN_POLL_INTERVAL": "1.5",
                "ALFEN_USE_ENERGY": "false",
                "SHELLY_MODBUS_ENABLE": "true",
                "SHELLY_MODBUS_PORT": "5502",
                "MDNS_ENABLE": "false",
                "HTTP_PORT": "8080",
                "STATE_PATH": "/tmp/meter.json",
                "SHELLY_MAC": "aa:bb:cc:dd:ee:ff",
                "SHELLY_DEVICE_ID": "aabbccddeeff",
                "SHELLY_ADVERTISE_IP": "",
            }
        )
        with patch.dict(os.environ, env, clear=True):
            settings = Settings(_env_file=None)

        self.assertEqual(settings.alfen_host, "192.168.30.145")
        self.assertEqual(settings.alfen_port, 1502)
        self.assertEqual(settings.alfen_poll_interval, 1.5)
        self.assertFalse(settings.alfen_use_energy)
        self.assertTrue(settings.shelly_modbus_enable)
        self.assertEqual(settings.shelly_modbus_port, 5502)
        self.assertFalse(settings.mdns_enable)
        self.assertEqual(settings.http_port, 8080)
        self.assertEqual(settings.state_path, "/tmp/meter.json")
        self.assertEqual(settings.device_hostname, "shellypro3em63-aabbccddeeff")
        self.assertEqual(settings.mac_no_colons, "AABBCCDDEEFF")
        with patch("app.config.detect_lan_ip", return_value="192.168.8.8"):
            self.assertEqual(settings.advertise_ip, "192.168.8.8")

        env["ALFEN_USE_ENERGY"] = "true"
        env["SHELLY_MODBUS_ENABLE"] = "false"
        env["MDNS_ENABLE"] = "true"
        env["SHELLY_ADVERTISE_IP"] = "10.1.2.3"
        with patch.dict(os.environ, env, clear=True):
            flipped = Settings(_env_file=None)
        self.assertTrue(flipped.alfen_use_energy)
        self.assertFalse(flipped.shelly_modbus_enable)
        self.assertTrue(flipped.mdns_enable)
        self.assertEqual(flipped.advertise_ip, "10.1.2.3")

    def test_missing_alfen_host_is_rejected(self) -> None:
        with patch.dict(os.environ, _without_settings_env(), clear=True):
            with self.assertRaises(ValidationError):
                Settings(_env_file=None)

    def test_dotenv_file_supplies_host_and_energy_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "ALFEN_HOST=10.9.8.7\nALFEN_USE_ENERGY=true\nSHELLY_MODBUS_ENABLE=false\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, _without_settings_env(), clear=True):
                settings = Settings(_env_file=str(path))

        self.assertEqual(settings.alfen_host, "10.9.8.7")
        self.assertTrue(settings.alfen_use_energy)
        self.assertFalse(settings.shelly_modbus_enable)
        self.assertTrue(settings.mdns_enable)

    def test_env_strings_parse_poller_identity_and_timeouts(self) -> None:
        """Wrong slave id or timeout would poll the wrong Alfen socket or hang."""
        env = _without_settings_env()
        env.update(
            {
                "ALFEN_HOST": "192.168.30.145",
                "ALFEN_SLAVE_ID": "7",
                "ALFEN_CONNECT_TIMEOUT": "1.5",
                "SHELLY_MODBUS_UNIT_ID": "7",
            }
        )
        with patch.dict(os.environ, env, clear=True):
            settings = Settings(_env_file=None)

        self.assertEqual(settings.alfen_slave_id, 7)
        self.assertEqual(settings.alfen_connect_timeout, 1.5)
        self.assertEqual(settings.shelly_modbus_unit_id, 7)

    def test_get_settings_reads_env_and_reloads_after_cache_clear(self) -> None:
        """The wire server boots through get_settings(); a stale cache would ignore env."""
        get_settings.cache_clear()
        self.addCleanup(get_settings.cache_clear)
        with tempfile.TemporaryDirectory() as tmp:
            previous = os.getcwd()
            os.chdir(tmp)
            try:
                env = _without_settings_env()
                env.update(
                    {
                        "ALFEN_HOST": "10.2.3.4",
                        "ALFEN_USE_ENERGY": "true",
                        "SHELLY_MODEL": "SPEM-TESTMODEL",
                        "SHELLY_FIRMWARE": "9.9.9",
                        "SHELLY_FW_ID": "fw-test-id",
                        "SHELLY_APP": "Pro3EM",
                    }
                )
                with patch.dict(os.environ, env, clear=True):
                    first = get_settings()
                    self.assertEqual(first.alfen_host, "10.2.3.4")
                    self.assertTrue(first.alfen_use_energy)
                    self.assertEqual(first.shelly_model, "SPEM-TESTMODEL")
                    self.assertEqual(first.shelly_firmware, "9.9.9")
                    self.assertEqual(first.shelly_fw_id, "fw-test-id")
                    self.assertEqual(first.shelly_app, "Pro3EM")

                    os.environ["ALFEN_HOST"] = "10.9.9.9"
                    cached = get_settings()
                    self.assertIs(cached, first)
                    self.assertEqual(cached.alfen_host, "10.2.3.4")

                    get_settings.cache_clear()
                    reloaded = get_settings()
                    self.assertEqual(reloaded.alfen_host, "10.9.9.9")
                    self.assertIsNot(reloaded, first)
            finally:
                os.chdir(previous)

    def test_invalid_ports_flags_and_intervals_are_rejected(self) -> None:
        """A typo must fail startup instead of binding port 0 or flipping a flag."""
        cases = (
            ("HTTP_PORT", "nope"),
            ("ALFEN_PORT", "abc"),
            ("SHELLY_MODBUS_PORT", "502.5"),
            ("ALFEN_USE_ENERGY", "maybe"),
            ("SHELLY_MODBUS_ENABLE", "maybe"),
            ("MDNS_ENABLE", "maybe"),
            ("ALFEN_POLL_INTERVAL", "fast"),
            ("ALFEN_CONNECT_TIMEOUT", "soon"),
            ("ALFEN_SLAVE_ID", "1.5"),
        )
        for key, value in cases:
            env = _without_settings_env()
            env["ALFEN_HOST"] = "10.0.0.1"
            env[key] = value
            with self.subTest(key=key, value=value):
                with patch.dict(os.environ, env, clear=True):
                    with self.assertRaises(ValidationError):
                        Settings(_env_file=None)


if __name__ == "__main__":
    unittest.main()
