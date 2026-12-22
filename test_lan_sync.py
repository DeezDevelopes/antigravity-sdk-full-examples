import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import lan_sync


class LanSyncTests(unittest.TestCase):
    def test_discover_rejects_large_networks(self):
        with self.assertRaises(ValueError):
            lan_sync.discover("10.0.0.0/8")

    def test_discover_rejects_ipv6(self):
        with self.assertRaisesRegex(ValueError, "Only IPv4"):
            lan_sync.discover("2001:db8::/126")

    def test_discover_rejects_networks_outside_local_interfaces(self):
        with patch(
            "lan_sync.local_interface_cidrs", return_value=["192.168.1.0/24"]
        ), patch("lan_sync.ping_host") as ping:
            with self.assertRaisesRegex(ValueError, "not within a detected local"):
                lan_sync.discover("192.168.2.0/24")
        ping.assert_not_called()

    def test_discovery_registry_is_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            lan_sync.write_discovery_registry(path, "192.168.1.0/24", ["192.168.1.42"])
            registry = lan_sync.read_registry(path)
            self.assertFalse(registry["devices"]["device-192-168-1-42"]["enabled"])

    def test_discovery_registry_rejects_addresses_outside_network(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            with self.assertRaisesRegex(ValueError, "outside"):
                lan_sync.write_discovery_registry(
                    path, "192.168.1.0/24", ["192.168.2.42"]
                )
            self.assertFalse(path.exists())

    def test_sync_requires_enablement(self):
        with self.assertRaises(ValueError):
            lan_sync.validate_sync_device(
                "office-pi",
                {
                    "host": "192.168.1.42",
                    "user": "pi",
                    "remote_dir": "/srv/shared",
                    "enabled": False,
                },
            )

    def test_sync_rejects_untrusted_remote_fields(self):
        base_device = {
            "host": "192.168.1.42",
            "user": "pi",
            "remote_dir": "/srv/shared",
            "enabled": True,
        }
        for field, value in (
            ("user", "pi;touch /tmp/pwned"),
            ("remote_dir", "/srv/shared;touch"),
            ("remote_dir", "/srv/../etc"),
            ("host", "host.example"),
            ("ssh_port", True),
        ):
            device = {**base_device, field: value}
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    lan_sync.validate_sync_device("office-pi", device)

    def test_sync_device_accepts_allowlisted_device(self):
        host, user, remote_dir, port = lan_sync.validate_sync_device(
            "office-pi",
            {
                "host": "192.168.1.42",
                "user": "pi",
                "remote_dir": "/srv/shared",
                "enabled": True,
                "ssh_port": 2222,
            },
        )
        self.assertEqual(
            (host, user, remote_dir, port),
            ("192.168.1.42", "pi", "/srv/shared", 2222),
        )

    def test_sync_does_not_delete_destination_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            registry = root / "devices.json"
            registry.write_text(
                json.dumps(
                    {
                        "devices": {
                            "office-pi": {
                                "host": "192.168.1.42",
                                "user": "pi",
                                "remote_dir": "/srv/shared",
                                "enabled": True,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("lan_sync.subprocess.run") as run:
                run.return_value.returncode = 0
                self.assertEqual(lan_sync.sync_devices(source, registry, None), 0)
            command = run.call_args.args[0]
            self.assertNotIn("--delete", command)
            self.assertEqual(command[-2], f"{source.resolve()}/")

    def test_sync_delete_requires_explicit_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            registry = root / "devices.json"
            registry.write_text(
                json.dumps(
                    {
                        "devices": {
                            "office-pi": {
                                "host": "192.168.1.42",
                                "user": "pi",
                                "remote_dir": "/srv/shared",
                                "enabled": True,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("lan_sync.subprocess.run") as run:
                run.return_value.returncode = 0
                self.assertEqual(
                    lan_sync.sync_devices(source, registry, None, delete=True), 0
                )
            self.assertIn("--delete", run.call_args.args[0])

    def test_sync_all_skips_disabled_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            registry = root / "devices.json"
            registry.write_text(
                json.dumps(
                    {
                        "devices": {
                            "office-pi": {
                                "host": "192.168.1.42",
                                "user": "pi",
                                "remote_dir": "/srv/shared",
                                "enabled": True,
                            },
                            "discovered-device": {
                                "host": "192.168.1.43",
                                "enabled": False,
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("lan_sync.subprocess.run") as run:
                run.return_value.returncode = 0
                self.assertEqual(lan_sync.sync_devices(source, registry, None), 0)
            run.assert_called_once()

    def test_sync_all_rejects_registry_with_no_enabled_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            registry = root / "devices.json"
            registry.write_text(
                json.dumps({"devices": {"discovered-device": {"enabled": False}}}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "no enabled devices"):
                lan_sync.sync_devices(source, registry, None)

    def test_adb_sync_pushes_only_to_the_selected_authorized_device(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "shared"
            source.mkdir()
            with patch("lan_sync.subprocess.run") as run:
                run.side_effect = [
                    subprocess.CompletedProcess(
                        ["adb", "devices"],
                        0,
                        stdout="List of devices attached\nBL9000SERIAL\tdevice\n",
                        stderr="",
                    ),
                    subprocess.CompletedProcess(["adb", "push"], 0),
                ]
                result = lan_sync.adb_sync(source, "BL9000SERIAL")

            self.assertEqual(result, 0)
            self.assertEqual(run.call_args_list[1].args[0], [
                "adb",
                "-s",
                "BL9000SERIAL",
                "push",
                str(source.resolve()),
                "/sdcard/Download/synthia-sync",
            ])

    def test_adb_sync_requires_device_authorization(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "shared"
            source.mkdir()
            with patch("lan_sync.subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess(
                    ["adb", "devices"],
                    0,
                    stdout="List of devices attached\nBL9000SERIAL\tunauthorized\n",
                    stderr="",
                )
                with self.assertRaisesRegex(RuntimeError, "approve"):
                    lan_sync.adb_sync(source, "BL9000SERIAL")
            run.assert_called_once()

    def test_adb_sync_rejects_network_serials_and_unsafe_destinations(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "shared"
            source.mkdir()
            for serial, destination in (
                ("192.168.1.20:5555", "/sdcard/Download/synthia-sync"),
                ("BL9000SERIAL", "/data/local/tmp"),
                ("BL9000SERIAL", "/sdcard/../data"),
            ):
                with self.subTest(serial=serial, destination=destination):
                    with patch("lan_sync.subprocess.run") as run:
                        with self.assertRaises(ValueError):
                            lan_sync.adb_sync(source, serial, destination)
                        run.assert_not_called()

    @patch("lan_sync.subprocess.run")
    def test_discover_only_returns_responsive_hosts(self, run):
        run.return_value.returncode = 0
        with patch(
            "lan_sync.local_interface_cidrs", return_value=["192.0.2.0/24"]
        ):
            addresses = lan_sync.discover("192.0.2.0/30")
        self.assertEqual(addresses, ["192.0.2.1", "192.0.2.2"])


if __name__ == "__main__":
    unittest.main()
