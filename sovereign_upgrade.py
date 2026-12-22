#!/usr/bin/env python3

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


OS_RELEASE_PATH = Path("/etc/os-release")
REBOOT_REQUIRED_PATH = Path("/var/run/reboot-required")
SUPPORTED_IDS = {"debian", "ubuntu"}


def read_os_release(path: Path = OS_RELEASE_PATH) -> dict[str, str]:
    values = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, raw_value = line.split("=", 1)
            parsed = shlex.split(raw_value, comments=False, posix=True)
            values[key] = parsed[0] if parsed else ""
    return values


def ensure_supported_os() -> None:
    os_release = read_os_release()
    identifiers = {os_release.get("ID", "").lower()}
    identifiers.update(os_release.get("ID_LIKE", "").lower().split())
    if not identifiers.intersection(SUPPORTED_IDS):
        raise RuntimeError("This tool supports Ubuntu, Debian, and their derivatives")
    if shutil.which("apt-get") is None:
        raise RuntimeError("apt-get is required but was not found")


def plan_upgrade() -> int:
    result = subprocess.run(["apt-get", "-s", "upgrade"], check=False)
    return result.returncode


def apply_upgrade(confirmed: bool) -> int:
    if not confirmed:
        raise ValueError("Applying updates requires the explicit --confirm option")
    if os.geteuid() != 0:
        raise PermissionError("Apply updates as root, for example with sudo")

    commands = [
        ["apt-get", "update"],
        ["apt-get", "upgrade", "--yes", "--no-remove"],
        ["apt-get", "check"],
    ]
    for command in commands:
        result = subprocess.run(command, check=False)
        if result.returncode != 0:
            return result.returncode

    if REBOOT_REQUIRED_PATH.exists():
        print("Updates completed; the system reports that a reboot is required.")
    else:
        print("Updates completed; no reboot is currently reported.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Plan or apply safe Ubuntu/Debian package upgrades"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "plan",
        help="Simulate apt upgrades using the currently cached package lists",
    )
    apply_parser = commands.add_parser(
        "apply",
        help="Refresh package lists and install upgrades without removing packages",
    )
    apply_parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm applying system package updates",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        ensure_supported_os()
        if args.command == "plan":
            return plan_upgrade()
        if args.command == "apply":
            return apply_upgrade(args.confirm)
    except (OSError, PermissionError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
