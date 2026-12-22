import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sovereign_upgrade


class SovereignUpgradeTests(unittest.TestCase):
    def test_reads_os_release_without_shell_evaluation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "os-release"
            path.write_text(
                'ID=sovereign-dq\nID_LIKE="ubuntu debian"\n',
                encoding="utf-8",
            )
            result = sovereign_upgrade.read_os_release(path)
        self.assertEqual(result["ID"], "sovereign-dq")
        self.assertEqual(result["ID_LIKE"], "ubuntu debian")

    @patch("sovereign_upgrade.subprocess.run")
    def test_plan_only_runs_apt_simulation(self, run):
        run.return_value.returncode = 0
        self.assertEqual(sovereign_upgrade.plan_upgrade(), 0)
        run.assert_called_once_with(["apt-get", "-s", "upgrade"], check=False)

    @patch("sovereign_upgrade.subprocess.run")
    def test_apply_requires_explicit_confirmation(self, run):
        with self.assertRaisesRegex(ValueError, "--confirm"):
            sovereign_upgrade.apply_upgrade(False)
        run.assert_not_called()

    @patch("sovereign_upgrade.subprocess.run")
    @patch("sovereign_upgrade.os.geteuid", return_value=1000)
    def test_apply_requires_root(self, geteuid, run):
        with self.assertRaisesRegex(PermissionError, "as root"):
            sovereign_upgrade.apply_upgrade(True)
        run.assert_not_called()

    @patch("sovereign_upgrade.REBOOT_REQUIRED_PATH")
    @patch("sovereign_upgrade.subprocess.run")
    @patch("sovereign_upgrade.os.geteuid", return_value=0)
    def test_apply_updates_without_removing_packages(self, _geteuid, run, reboot_path):
        reboot_path.exists.return_value = False
        run.return_value = subprocess.CompletedProcess([], 0)
        self.assertEqual(sovereign_upgrade.apply_upgrade(True), 0)
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [
                ["apt-get", "update"],
                ["apt-get", "upgrade", "--yes", "--no-remove"],
                ["apt-get", "check"],
            ],
        )


if __name__ == "__main__":
    unittest.main()
