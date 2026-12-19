# 09. Shadow Link and Network for Telegram

## The Problem

With our provider, `api.telegram.org` (and some other resources) is blocked at the IP level: a direct `curl https://api.telegram.org/` from the tablet times out (`149.154.166.110:443`, `149.154.167.220:443`). The Hermes Telegram bot uses the **Bot API** (HTTPS long polling via `api.telegram.org`), so it needs a working route to that host.

## What Was Tested

| Option | Result |
|---|---|
| Direct, no VPN | timeout — does not work |
| ByeDPI Proxy mode (SOCKS5 `127.0.0.1:1080`, `byedpi_mode=proxy`) | did not help: SOCKS5 does not establish a connection to a Telegram API IP |
| TG WS (`127.0.0.1:1082`) in Shadow Link | **MTProto** only, for the Telegram client; **does not proxy the Bot API**; useless for Hermes |
| **Shadow Link → LinkNET/WARP (RU)** | `api.telegram.org` responds `302` in ~0.25–0.34 s — **working option** |
| External SOCKS/HTTP proxy or VPS | an alternative if you have one; set via `HTTPS_PROXY`/`ALL_PROXY` in the gateway environment |

## Shadow Link (v3.6.x)

The **Shadow Link** app (`io.github.ewenloy.byedpixtg`) is the author's separate Android project (sources and releases are in the private GitHub repository `Invoker89/shadow-link`; its code is not in this public repository). The lab uses version **3.6.5** (versionCode 83).

What matters in 3.6.x:

- **LinkNET/WARP** — the main mode for the Telegram Bot API. Choose the mode "Tunnel · LinkNET" and the exit **WARP (RU)** (or another available one).
- **AUTO (adaptive)** — remembers the last successful exit in `files/exit_region.json` (`{"region":"auto","auto_preferred_exit":"ru"}`) and tries it first when connecting; on failure it goes through the other modes (MASQUE → WARP AWG, etc.). On our network, WARP RU comes up reliably; MASQUE attempts may time out — that is normal, AUTO falls back to WARP.
- **Battery optimization exemption** is requested when the app is opened: allow it (`io.github.ewenloy.byedpixtg` should appear in `dumpsys deviceidle whitelist`). Without this, Android may put the VPN to sleep in the background.
- **Diagnostic log**: enable the debug log (in the app/via settings). The settings file on the device:
  `/data/data/io.github.ewenloy.byedpixtg/files/diagnostic_log_settings.json` = `{"enabled":true,"level":"debug"}`;
  the log: `/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt` (kept ~48 h, up to 2 MB). **Times in the log are UTC** (MSK = UTC+3).
- `android:allowBackup="false"`; the APK signature must stay the same (the key is stored in GitHub Actions Secrets, not in the repository).
- **ByeDPI Proxy mode** (`byedpi_mode=proxy`) is not suitable for the Telegram Bot API — keep `byedpi_mode=vpn`.

## Setting Up the Network for Telegram (Step by Step)

1. Install the Shadow Link APK (version ≥3.6.2 with adaptive AUTO and the layout fix; 3.6.5 recommended).
2. Open the app and allow the Android VPN connection.
3. In the settings:
   - Mode: **Tunnel (VPN)** (`byedpi_mode=vpn`);
   - Type: **LinkNET** (not ByeDPI/Proxy);
   - Exit: **WARP RU** (or **AUTO**);
   - Battery: "Unrestricted" / allow the optimization exemption request.
4. Connect (button/toggle). You should see "CONNECTED" and `tun0` on the device.
5. Check from the tablet (Termux) or via `adb shell`:

```sh
curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/
# ожидается: 302 ~0.3s
```

6. After that, start/restart the Hermes gateway — Telegram polling will connect on its own. In `gateway.log`:

```
[Telegram] Telegram polling confirmed healthy: getUpdates progressing (generation 1)
[Telegram] Connected to Telegram (polling mode)
```

## Auto-connecting after a reboot

- `autostart.sh` (started by `boot-runner.sh` after boot) checks `tun0`; if the tunnel is missing, it calls `shadow_auto_connect.sh` — opens Shadow Link, taps "Connect" if the button is present, and waits for `tun0` plus a `302` from `api.telegram.org`.
- In addition, the package `io.github.ewenloy.byedpixtg` is added to the ZTE AutoLaunch whitelist (`/data/system/autoLaunch.db`, `/data/system/autolaunch_cache`), but on ZTE the background `LinkNetBootReceiver` may be blocked by AutoLaunch — the UI fallback in `autostart.sh` is more reliable.
- Verified by a cold reboot on 2026-12-19: `tun0` came up, `api.telegram.org` returned `302`, and Telegram polling recovered automatically (`Connected to Telegram (polling mode)`).

## If You Want to Avoid Shadow Link

Any method that gives stable HTTPS access to `api.telegram.org` from Termux will do:
- an external SOCKS5/HTTP proxy or VPS (WireGuard/OpenVPN at the Android level or a proxy in Termux);
- a system VPN on the tablet;
- does NOT work: TG WS (MTProto only), ByeDPI Proxy mode (SOCKS5 1080), "DNS" tricks.

## Diagnosing Disconnects

- When the VPN/network drops, Telegram polling in `gateway.log` logs errors (`httpx.ReadError`, `ConnectError`, `RECORD_LAYER_FAILURE`) and reconnects on its own when the network returns; after the tunnel is restored, polling catches up on the queued messages (`Cold boot: preserving Telegram updates queued while offline`).
- If the tunnel is down, check: whether `tun0` exists (`ip -o addr show tun0`), whether the app process is alive, whether it is in the battery whitelist, and what is in `nova_diagnostic_log.txt`.
- Our case: nighttime WARP drops with the screen off; we enabled the diagnostic log, AUTO with a saved preferred exit, and the battery exemption; monitoring — [`watch_tunnel.py`](../../scripts/watch_tunnel.py), see [10](10-monitoring-and-backup.md).
- Enable the Shadow Link debug log **before** the next disconnect to catch the cause.

## Publishing and Secrets

- Do not publish the keystore, signing passwords, release APKs with personal signatures, or GitHub Actions secrets.
- This repository does not contain the Shadow Link APK or its sources; the instructions only describe network setup.
