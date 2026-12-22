# antigravity-sdk-full-examples
Complete set of all Google Antigravity SDK getting_started examples with full quantum code

## Local device inventory and sync utility

This repository also includes `lan_sync.py`, a consent-based utility for
discovering responsive hosts on an explicitly selected IPv4 network and syncing
files to devices you configure. It does not attempt to gain root access or
discover credentials.

Requirements: Python 3.9+, `ip` for interface detection, `ping` for discovery,
and `rsync` plus SSH for file transfer.

List detected local networks and scan one selected CIDR (up to 4096 hosts):

```bash
python3 lan_sync.py interfaces
python3 lan_sync.py discover --cidr 192.168.1.0/24 --registry devices.json
```

The selected CIDR must be contained within a network printed by `interfaces`;
other routed or external networks are rejected.

Discovered devices are written disabled. To authorize a device for sync, edit
`devices.json` and configure its SSH user and destination path:

```json
{
  "devices": {
    "office-pi": {
      "host": "192.168.1.42",
      "network": "192.168.1.0/24",
      "enabled": true,
      "user": "pi",
      "remote_dir": "/srv/shared",
      "ssh_port": 22
    }
  }
}
```

Sync a directory to all enabled devices or one selected device:

```bash
python3 lan_sync.py sync --source ./shared --registry devices.json
python3 lan_sync.py sync --source ./shared --registry devices.json --device office-pi
```

Sync preserves files already present at the destination by default. Pass
`--delete` only when you explicitly want destination files absent from the
source to be removed. SSH keys or another non-interactive SSH authentication
method must already be configured.

## Synthia mesh router

`synthia_mesh_router.py` probes configured Ollama-compatible nodes and can route
a prompt to the first node with a `synthia-siq-xyz:*` model. Its JSON
configuration defaults to `~/synthia-api/synthia_mesh_nodes.json`:

```json
{
  "namespace": "local",
  "nodes": [
    {
      "name": "worker-1",
      "role": "primary",
      "endpoint": "http://192.168.1.30:11434"
    }
  ]
}
```

Only `localhost` and private/local IP endpoints are accepted. To probe nodes or
route a prompt:

```bash
python3 synthia_mesh_router.py --probe
python3 synthia_mesh_router.py --prompt "Your prompt"
```

If a node requires a bearer token, set `SYNTHIA_LOCAL_TOKEN` in the environment.
Prompts are sent to the selected configured node, so configure only nodes you
trust. The router does not connect to TheBrain or any router administration
interface.
