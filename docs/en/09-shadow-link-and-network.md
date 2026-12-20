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

## Shadow Link (v3.7.x)

The **Shadow Link** app (`io.github.ewenloy.byedpixtg`) is the author's separate Android project (sources and releases are in the private GitHub repository `Invoker89/shadow-link`; its code is not in this public repository). The lab uses version **3.7.16** (versionCode 107, build #63; updated 2026-12-20 from 3.6.5). A backup APK of 3.6.5 is kept in the PC backup.

What matters in 3.7.x:

- **LinkNET/WARP** — the main mode for the Telegram Bot API. Choose the mode "Tunnel · LinkNET" and the exit **WARP (RU)** (or another available one). Since 3.6.6: full LinkNET network profiles with background switching inside the tunnel (without dropping the VPN), encrypted full backup, auto-MTU, DoH recheck/status.
- **New in 3.7.x:** Zapret2 strategy pack + QUIC probe, Blockcheck2 classifier/autotune, hostlist domain profiles; stealth preset (VLESS Reality/MASQUE, rotating SNI, generated AWG obfuscation); **DPI traffic log** screen (OPEN/FIRST/FLOW/STALL/RETRY/CLOSE, host, bytes, TTFB, rate, errors; share/clear) and inclusion of the DPI log in saved logs; hybrid quick-settings tile / "YouTube via LinkNET" shortcut (switch mode → start tunnel → open YouTube); DNS/DoH, IPv6 and QUIC/UDP fixes, closing stalled small googlevideo connections, parallel InnerTube client queries in 3.7.16. For the Telegram Bot API, "Tunnel · LinkNET" + WARP RU/AUTO is still enough; the stealth preset is a separate mode for DPI bypass on other services.
- **AUTO (adaptive)** — remembers the last successful exit in `files/exit_region.json` (`{"region":"auto","auto_preferred_exit":"ru"}`) and tries it first when connecting; on failure it goes through the other modes (MASQUE → WARP AWG, etc.). On our network, WARP RU comes up reliably; MASQUE attempts may time out — that is normal, AUTO falls back to WARP.
- **Battery optimization exemption** is requested when the app is opened: allow it (`io.github.ewenloy.byedpixtg` should appear in `dumpsys deviceidle whitelist`). Without this, Android may put the VPN to sleep in the background.
- **Diagnostic log**: enable the debug log (in the app/via settings). The settings file on the device:
  `/data/data/io.github.ewenloy.byedpixtg/files/diagnostic_log_settings.json` = `{"enabled":true,"level":"debug"}`;
  the log: `/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt` (kept ~48 h, up to 2 MB). **Times in the log are UTC** (MSK = UTC+3).
- `android:allowBackup="false"`; the APK signature must stay the same (the key is stored in GitHub Actions Secrets, not in the repository).
- **ByeDPI Proxy mode** (`byedpi_mode=proxy`) is not suitable for the Telegram Bot API — keep `byedpi_mode=vpn`.

## Setting Up the Network for Telegram (Step by Step)

1. Install the Shadow Link APK (current recommendation — **3.7.16**, versionCode 107; use `arm64-v8a` for the tablet; `adb install -r` preserves settings on update).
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

## VPN Keeper (Keeping the Tunnel Up on the Tablet)

- The no-agent cron **vpn-keeper** (`id 440724478d57`, `*/5 * * * *`, script [`scripts/extra/vpn_keeper.sh`](../../scripts/extra/vpn_keeper.sh)) checks `tun0` and `https://api.telegram.org/` (expects `302`) every 5 minutes. When healthy it stays silent and does not occupy the NPU.
- On failure it writes to `~/.hermes/logs/vpn_keeper.log` and creates the `~/.hermes/.vpn_keeper_down` flag; if the screen is awake (`mWakefulness=Awake`), it runs `shadow_auto_connect.sh` (opens Shadow Link and taps "Connect"). On a locked screen it does not touch the UI and waits for auto-recovery.
- After recovery (`tun0` + `302`) it removes the flag and sends one Telegram message "✅ VPN/Telegram API снова в норме (HH:MM)". Note: while the VPN is down, the tablet cannot send anything to Telegram — the PC monitor [`watch_tunnel.py`](../../scripts/watch_tunnel.py) records the outage locally (log + Shadow Link diagnostic snapshot), and the tablet reports the recovery.

## Security: ADB TCP 5555 on Loopback Only

- On the tablet, `adbd` listens on TCP 5555 (`service.adb.tcp.port=5555`); the helper uses `127.0.0.1:5555` for local `adb shell` operations. Without a filter, the port would be reachable over Wi-Fi and other interfaces.
- `autostart.sh` (with root) adds rules dropping inbound 5555 connections that do not come from `lo`:
  ```sh
  iptables  -C INPUT ! -i lo -p tcp --dport 5555 -j DROP || iptables  -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP
  ip6tables -C INPUT ! -i lo -p tcp --dport 5555 -j DROP || ip6tables -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP
  ```
  `127.0.0.1:5555` (the helper, USB `adb forward` from the PC) keeps working.
- Verify: `su -c '/system/bin/iptables -S INPUT | grep 5555'` → rule `! -i lo ... --dport 5555 -j DROP` (same for `ip6tables -S INPUT`). Rules are not persistent across reboots — `autostart.sh` re-adds them on every boot.
- USB debugging (`adb` over cable) is unaffected. Do not remove the rule while the helper needs local ADB; from the PC use USB `adb forward`, not network ADB.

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
