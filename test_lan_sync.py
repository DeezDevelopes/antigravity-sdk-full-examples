import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import lan_sync


class LanSyncTests(unittest.TestCase):
    def test_discover_rejects_large_networks(self):
        with self.assertRaises(ValueError):
            lan_sync.discover("10.0.0.0/8")

    def test_discovery_registry_is_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "devices.json"
            lan_sync.write_discovery_registry(path, "192.168.1.0/24", ["192.168.1.42"])
            registry = lan_sync.read_registry(path)
            self.assertFalse(registry["devices"]["device-192-168-1-42"]["enabled"])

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

    @patch("lan_sync.subprocess.run")
    def test_discover_only_returns_responsive_hosts(self, run):
        run.return_value.returncode = 0
        addresses = lan_sync.discover("192.0.2.0/30")
        self.assertEqual(addresses, ["192.0.2.1", "192.0.2.2"])


if __name__ == "__main__":
    unittest.main()
