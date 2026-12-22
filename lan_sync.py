#!/usr/bin/env python3

import argparse
import ipaddress
import json
import socket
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
    except (FileNotFoundError, subprocess.CalledProcessError, json.JSONDecodeError):
        pass

    if cidrs:
        return sorted(set(cidrs), key=str)

    hostname = socket.gethostname()
    for address in socket.getaddrinfo(hostname, None, socket.AF_INET):
        ip = address[4][0]
        if not ipaddress.IPv4Address(ip).is_loopback:
            cidrs.append(str(ipaddress.IPv4Interface(f"{ip}/24").network))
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
    if network.prefixlen < 16:
        raise ValueError("Refusing networks larger than /16")
    hosts = list(network.hosts())
    if len(hosts) > max_hosts:
        raise ValueError(f"Network contains more than {max_hosts} hosts")
    return [str(address) for address in hosts if ping_host(str(address))]


def read_registry(path: Path) -> dict:
    if not path.exists():
        return {"devices": {}}
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("devices"), dict):
        raise ValueError("Registry must contain an object named 'devices'")
    return data


def write_discovery_registry(path: Path, cidr: str, addresses: Iterable[str]) -> dict:
    registry = read_registry(path)
    devices = registry["devices"]
    for address in addresses:
        name = f"device-{address.replace('.', '-')}"
        devices.setdefault(
            name,
            {"host": address, "network": cidr, "enabled": False},
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(registry, handle, indent=2)
        handle.write("\n")
    return registry


def validate_sync_device(name: str, device: dict) -> tuple[str, str, str, int]:
    if not device.get("enabled", False):
        raise ValueError(f"Device '{name}' is disabled")
    host = device.get("host")
    user = device.get("user")
    remote_dir = device.get("remote_dir")
    port = device.get("ssh_port", 22)
    if not all(isinstance(value, str) and value for value in (host, user, remote_dir)):
        raise ValueError(
            f"Device '{name}' requires host, user, remote_dir, and enabled=true"
        )
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError(f"Device '{name}' has an invalid SSH port")
    ipaddress.ip_address(host)
    return host, user, remote_dir, port


def sync_devices(source: Path, registry_path: Path, only_device: Optional[str]) -> int:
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
        selected = devices
    if not selected:
        raise ValueError("Registry contains no devices")

    failures = 0
    for name, device in selected.items():
        try:
            host, user, remote_dir, port = validate_sync_device(name, device)
        except (ValueError, ipaddress.AddressValueError) as error:
            print(f"Skipping {name}: {error}", file=sys.stderr)
            failures += 1
            continue

        remote = f"{user}@{host}:{remote_dir}"
        command = [
            "rsync",
            "-av",
            "--delete",
            "-e",
            f"ssh -p {port} -o BatchMode=yes -o ConnectTimeout=10",
            f"{source.rstrip('/')}/",
            remote,
        ]
        print(f"Syncing {name} ({remote})")
        result = subprocess.run(command, check=False)
        if result.returncode != 0:
            failures += 1
    return 1 if failures else 0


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
            return sync_devices(args.source, args.registry, args.device)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
