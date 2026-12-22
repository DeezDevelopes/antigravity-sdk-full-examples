#!/usr/bin/env python3

import argparse
import ipaddress
import json
import os
import sys
from pathlib import Path
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    Request,
    build_opener,
)


CONFIG_PATH = Path.home() / "synthia-api" / "synthia_mesh_nodes.json"
MODEL_PREFIX = "synthia-siq-xyz:"


class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, new_url):
        return None


def validate_endpoint(endpoint: str) -> str:
    if not isinstance(endpoint, str) or not endpoint:
        raise ValueError("Node endpoint must be a non-empty URL")
    try:
        parsed = urlsplit(endpoint)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise ValueError("Node endpoint is not a valid URL") from error

    if (
        parsed.scheme not in ("http", "https")
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Node endpoint must be a base HTTP(S) URL without credentials")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Node endpoint has an invalid port")

    if hostname.lower() != "localhost":
        if "%" in hostname:
            raise ValueError("Scoped IP addresses are not supported")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError as error:
            raise ValueError("Node endpoint must use localhost or a private IP address") from error
        if (
            address.is_global
            or address.is_multicast
            or address.is_unspecified
            or address.is_reserved
        ):
            raise ValueError("Node endpoint must be local or private")

    return endpoint.rstrip("/")


def load_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        config = json.load(handle)
    if not isinstance(config, dict):
        raise ValueError("Configuration must be a JSON object")
    if not isinstance(config.get("namespace"), str) or not config["namespace"]:
        raise ValueError("Configuration requires a non-empty namespace")
    nodes = config.get("nodes")
    if not isinstance(nodes, list):
        raise ValueError("Configuration requires a nodes array")

    names = set()
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("Each node must be a JSON object")
        for field in ("name", "role", "endpoint"):
            if not isinstance(node.get(field), str) or not node[field]:
                raise ValueError(f"Each node requires a non-empty {field}")
        if node["name"] in names:
            raise ValueError(f"Duplicate node name: {node['name']}")
        names.add(node["name"])
        node["endpoint"] = validate_endpoint(node["endpoint"])
    return config


def _request_json(request: Request, timeout: float) -> dict[str, Any]:
    opener = build_opener(NoRedirectHandler())
    with opener.open(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Node returned a non-object JSON response")
    return payload


def _headers(token: Optional[str]) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _error_detail(error: Exception) -> str:
    detail = " ".join(str(error).split())
    if detail:
        return f"{type(error).__name__}: {detail[:160]}"
    return type(error).__name__


def check_node(
    node: dict[str, Any],
    timeout: float = 2.5,
    token: Optional[str] = None,
) -> dict[str, Any]:
    try:
        endpoint = validate_endpoint(node["endpoint"])
        request = Request(
            f"{endpoint}/api/tags",
            headers=_headers(token),
            method="GET",
        )
        data = _request_json(request, timeout)
        models_data = data.get("models", [])
        if not isinstance(models_data, list):
            raise ValueError("Node returned an invalid models list")
        models = [
            model["name"]
            for model in models_data
            if isinstance(model, dict) and isinstance(model.get("name"), str)
        ]
        synthia_models = [model for model in models if model.startswith(MODEL_PREFIX)]
        return {
            "name": node["name"],
            "role": node["role"],
            "endpoint": endpoint,
            "status": "ONLINE",
            "error": "",
            "synthia_models": synthia_models,
            "total_models": len(models),
        }
    except (
        HTTPError,
        URLError,
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        ValueError,
        KeyError,
    ) as error:
        return {
            "name": node.get("name", "unknown"),
            "role": node.get("role", "unknown"),
            "endpoint": node.get("endpoint", ""),
            "status": f"OFFLINE ({type(error).__name__})",
            "error": _error_detail(error),
            "synthia_models": [],
            "total_models": 0,
        }


def route_prompt(
    nodes: list[dict[str, Any]],
    model: str,
    prompt: str,
    timeout: float = 45.0,
    token: Optional[str] = None,
) -> dict[str, str]:
    failures = []
    for node in nodes:
        info = check_node(node, token=token)
        if info["status"] != "ONLINE":
            failures.append(f"{node['name']}: {info.get('error', info['status'])}")
            continue

        chosen_model = (
            model
            if model in info["synthia_models"]
            else next(iter(info["synthia_models"]), None)
        )
        if not chosen_model:
            failures.append(f"{node['name']}: no supported model")
            continue

        payload = json.dumps(
            {"model": chosen_model, "prompt": prompt, "stream": False}
        ).encode("utf-8")
        request = Request(
            f"{info['endpoint']}/api/generate",
            data=payload,
            headers=_headers(token),
            method="POST",
        )
        try:
            output = _request_json(request, timeout)
            response = output.get("response")
            if not isinstance(response, str):
                raise ValueError("Node returned no text response")
            return {
                "routed_node": node["name"],
                "endpoint": info["endpoint"],
                "model": chosen_model,
                "response": response.strip(),
            }
        except (
            HTTPError,
            URLError,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            ValueError,
        ) as error:
            failures.append(f"{node['name']}: {_error_detail(error)}")

    details = "; ".join(failures)
    raise RuntimeError(f"No online node could handle the request. {details}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Synthia SiQ XYZ Mesh Router")
    parser.add_argument(
        "--config",
        type=Path,
        default=CONFIG_PATH,
        help="Path to the mesh node JSON configuration",
    )
    parser.add_argument("--probe", action="store_true", help="Probe configured nodes")
    parser.add_argument(
        "--model",
        default="synthia-siq-xyz:gemma3-1b",
        help="Preferred model tag",
    )
    parser.add_argument("--prompt", default="", help="Prompt to route to a node")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        config = load_config(args.config)
        token = os.environ.get("SYNTHIA_LOCAL_TOKEN") or None
        print(f"Namespace: {config['namespace']}")

        if args.probe or not args.prompt:
            for node in config["nodes"]:
                result = check_node(node, token=token)
                print(
                    f"- {result['name']:<18} [{result['role']:<20}] "
                    f"{result['status']:<24} "
                    f"count={len(result['synthia_models'])}"
                )
                if result["error"]:
                    print(f"  error: {result['error']}")

        if args.prompt:
            result = route_prompt(
                config["nodes"],
                args.model,
                args.prompt,
                token=token,
            )
            print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
