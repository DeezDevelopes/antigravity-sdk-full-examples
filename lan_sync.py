#!/usr/bin/env python3

import argparse
import ipaddress
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional


def local_interface_cidrs() -> list[str]:
    cidrs: list[str] = []
    try:
        output = subprocess.run(
            ["ip", "-j", "-4", "address", "show"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        interfaces = json.loads(output)
        for interface in interfaces:
            for address in interface.get("addr_info", []):
                if address.get("scope") == "global":
                    ip = address.get("local")
                    prefix = address.get("prefixlen")
                    if ip and prefix is not None:
                        cidrs.append(str(ipaddress.IPv4Interface(f"{ip}/{prefix}").network))
    except FileNotFoundError as error:
        raise RuntimeError("The 'ip' command is required to detect local networks") from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Could not read local interface addresses") from error
    except json.JSONDecodeError as error:
        raise RuntimeError("The 'ip' command returned invalid JSON") from error

    return sorted(set(cidrs), key=str)


def ping_host(address: str, timeout_seconds: float = 1.0) -> bool:
    result = subprocess.run(
        ["ping", "-c", "1", "-W", str(max(1, int(timeout_seconds))), address],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def discover(cidr: str, max_hosts: int = 4096) -> list[str]:
    network = ipaddress.ip_network(cidr, strict=False)
    if not isinstance(network, ipaddress.IPv4Network):
        raise ValueError("Only IPv4 networks are supported")
    if max_hosts < 1:
        raise ValueError("max_hosts must be positive")
    host_count = network.num_addresses
    if network.prefixlen < 31:
        host_count -= 2
    if host_count > max_hosts:
        raise ValueError(f"Network contains more than {max_hosts} hosts")
    local_networks = [
        ipaddress.ip_network(local_cidr, strict=False)
        for local_cidr in local_interface_cidrs()
    ]
    if not any(
        isinstance(local_network, ipaddress.IPv4Network)
        and network.subnet_of(local_network)
        for local_network in local_networks
    ):
        raise ValueError(
            f"{network} is not within a detected local IPv4 interface network"
        )
    return [
        str(address)
        for address in network.hosts()
        if ping_host(str(address))
    ]


def read_registry(path: Path) -> dict:
    if not path.exists():
        return {"devices": {}}
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("devices"), dict):
        raise ValueError("Registry must contain an object named 'devices'")
    return data


def write_discovery_registry(path: Path, cidr: str, addresses: Iterable[str]) -> dict:
    network = ipaddress.ip_network(cidr, strict=False)
    if not isinstance(network, ipaddress.IPv4Network):
        raise ValueError("Only IPv4 networks are supported")
    registry = read_registry(path)
    devices = registry["devices"]
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not isinstance(ip, ipaddress.IPv4Address) or ip not in network:
            raise ValueError(f"Discovered address {address!r} is outside {network}")
        name = f"device-{ip}"
        name = name.replace(".", "-")
        devices.setdefault(
            name,
            {"host": str(ip), "network": str(network), "enabled": False},
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(registry, handle, indent=2)
        handle.write("\n")
    return registry


def validate_sync_device(name: str, device: dict) -> tuple[str, str, str, int]:
    if not isinstance(device, dict):
        raise ValueError(f"Device '{name}' must be an object")
    if device.get("enabled") is not True:
        raise ValueError(f"Device '{name}' is disabled")
    host = device.get("host")
    user = device.get("user")
    remote_dir = device.get("remote_dir")
    port = device.get("ssh_port", 22)
    if not all(isinstance(value, str) and value for value in (host, user, remote_dir)):
        raise ValueError(
            f"Device '{name}' requires host, user, remote_dir, and enabled=true"
        )
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", user):
        raise ValueError(f"Device '{name}' has an invalid SSH user")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError(f"Device '{name}' has an invalid SSH port")
    try:
        ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError as error:
        raise ValueError(f"Device '{name}' must use an IPv4 address") from error
    if not remote_dir.startswith("/") or remote_dir == "/":
        raise ValueError(f"Device '{name}' remote_dir must be a non-root absolute path")
    path_parts = remote_dir.split("/")[1:]
    if any(part in ("", ".", "..") for part in path_parts) or not re.fullmatch(
        r"/[A-Za-z0-9._/-]+", remote_dir
    ):
        raise ValueError(f"Device '{name}' remote_dir contains unsupported characters")
    return host, user, remote_dir, port


def sync_devices(
    source: Path,
    registry_path: Path,
    only_device: Optional[str],
    delete: bool = False,
) -> int:
    if not source.exists():
        raise ValueError(f"Source directory does not exist: {source}")
    if not source.is_dir():
        raise ValueError(f"Source must be a directory: {source}")

    registry = read_registry(registry_path)
    devices = registry["devices"]
    if only_device:
        if only_device not in devices:
            raise ValueError(f"Unknown device: {only_device}")
        selected = {only_device: devices[only_device]}
    else:
        selected = {}
        for name, device in devices.items():
            if isinstance(device, dict) and device.get("enabled") is False:
                print(f"Skipping disabled device '{name}'", file=sys.stderr)
            else:
                selected[name] = device
    if not devices:
        raise ValueError("Registry contains no devices")
    if not selected:
        raise ValueError("Registry contains no enabled devices")

    failures = 0
    source_path = str(source.resolve()).rstrip("/") + "/"
    for name, device in selected.items():
        try:
            host, user, remote_dir, port = validate_sync_device(name, device)
        except ValueError as error:
            print(f"Skipping {name}: {error}", file=sys.stderr)
            failures += 1
            continue

        remote = f"{user}@{host}:{remote_dir}"
        command = [
            "rsync",
            "-av",
            "-e",
            f"ssh -p {port} -o BatchMode=yes -o ConnectTimeout=10",
            source_path,
            remote,
        ]
        if delete:
            command.insert(2, "--delete")
        print(f"Syncing {name} ({remote})")
        result = subprocess.run(command, check=False)
        if result.returncode != 0:
            failures += 1
    return 1 if failures else 0


def adb_sync(
    source: Path,
    serial: str,
    destination: str = "/sdcard/Download/synthia-sync",
) -> int:
    if not source.exists():
        raise ValueError(f"Source directory does not exist: {source}")
    if not source.is_dir():
        raise ValueError(f"Source must be a directory: {source}")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", serial):
        raise ValueError("ADB serial must identify one USB-connected device")
    if len(destination) > 256 or not destination.startswith(
        ("/sdcard/", "/storage/emulated/0/")
    ):
        raise ValueError("Destination must be a subdirectory of shared Android storage")
    path_parts = destination.split("/")[1:]
    if any(
        part in ("", ".", "..") or not re.fullmatch(r"[A-Za-z0-9._ -]+", part)
        for part in path_parts
    ):
        raise ValueError("Destination path contains unsupported characters")

    devices_result = subprocess.run(
        ["adb", "devices"],
        capture_output=True,
        text=True,
        check=False,
    )
    if devices_result.returncode != 0:
        raise RuntimeError(f"Could not list ADB devices: {devices_result.stderr.strip()}")

    states = {}
    for line in devices_result.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2:
            states[fields[0]] = fields[1]
    if states.get(serial) != "device":
        state = states.get(serial, "not connected")
        raise RuntimeError(
            f"ADB device {serial!r} is {state}; connect it over USB and approve "
            "the debugging prompt on the phone"
        )

    result = subprocess.run(
        [
            "adb",
            "-s",
            serial,
            "push",
            str(source.resolve()),
            destination,
        ],
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ADB file transfer failed with exit code {result.returncode}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Consent-based local LAN inventory and SSH/rsync synchronization"
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("interfaces", help="List detected local IPv4 networks")

    discover_parser = subcommands.add_parser(
        "discover", help="Discover hosts in an explicitly selected CIDR"
    )
    discover_parser.add_argument("--cidr", required=True)
    discover_parser.add_argument("--registry", type=Path, default=Path("devices.json"))

    sync_parser = subcommands.add_parser(
        "sync", help="Sync a directory to enabled devices in a registry"
    )
    sync_parser.add_argument("--source", type=Path, required=True)
    sync_parser.add_argument("--registry", type=Path, required=True)
    sync_parser.add_argument("--device", help="Sync only this named device")
    sync_parser.add_argument(
        "--delete",
        action="store_true",
        help="Delete destination files not present in the source (destructive)",
    )

    adb_parser = subcommands.add_parser(
        "adb-sync", help="Copy a directory to one authorized Android device over USB"
    )
    adb_parser.add_argument("--source", type=Path, required=True)
    adb_parser.add_argument(
        "--serial",
        required=True,
        help="USB serial shown by 'adb devices' (wireless ADB is not accepted)",
    )
    adb_parser.add_argument(
        "--destination",
        default="/sdcard/Download/synthia-sync",
        help="Destination under Android shared storage",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "interfaces":
            cidrs = local_interface_cidrs()
            if cidrs:
                print("\n".join(cidrs))
            else:
                print("No local IPv4 networks detected", file=sys.stderr)
                return 1
            return 0

        if args.command == "discover":
            addresses = discover(args.cidr)
            write_discovery_registry(args.registry, args.cidr, addresses)
            print(f"Found {len(addresses)} responsive host(s); added devices as disabled")
            for address in addresses:
                print(address)
            return 0

        if args.command == "sync":
            return sync_devices(args.source, args.registry, args.device, args.delete)

        if args.command == "adb-sync":
            return adb_sync(args.source, args.serial, args.destination)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
