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

For a Blackview BL9000 Pro (Android), connect over USB, enable USB debugging,
approve the computer's authorization prompt on the phone, and get its serial
from `adb devices`. Then run a one-time copy to shared storage:

```bash
python3 lan_sync.py adb-sync \
  --source ./shared \
  --serial BL9000SERIAL \
  --destination /sdcard/Download/synthia-sync
```

This requires Android Platform Tools (`adb`), targets only the specified
authorized USB device, does not use root, and does not delete destination
files. The phone must be connected and unlocked to approve the prompt.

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

## Android chat APK

The `android-chat` project is a non-root Android client for an
Ollama-compatible Synthia endpoint. It sends a prompt only when the user taps
Send, accepts only private IPv4 endpoint addresses, and does not store the
optional bearer token.

Build with Android Studio or Gradle 8.9+, JDK 17, and Android SDK Platform 35:

```bash
cd android-chat
gradle assembleDebug
```

The debug APK is written to
`app/build/outputs/apk/debug/app-debug.apk`. Install it on the phone with
`adb install -r app/build/outputs/apk/debug/app-debug.apk`. The target model
server must be reachable over the phone's private network.

## Sovereign OS DQ upgrades

`sovereign_upgrade.py` supports Ubuntu/Debian-based systems. Inspect the
currently cached package-upgrade plan without changing installed packages:

```bash
python3 sovereign_upgrade.py plan
```

Apply upgrades only after reviewing the plan:

```bash
sudo python3 sovereign_upgrade.py apply --confirm
```

The apply operation refreshes package lists, runs a regular `apt-get upgrade`
with package removals disabled, and checks package consistency afterward. It
does not run `full-upgrade`, remove unused packages, or reboot the system.
