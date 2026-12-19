# 10. Monitoring, Diagnostics, and Backup

## Quick Check "Is Everything Alive" (from a PC after `adb forward`)

| Check | Command | Expected |
|---|---|---|
| helper 9120 | `curl -s http://127.0.0.1:19120/status` | `"ok": true`, `active.alias`, `gateway: 200`, `npu_health: true` |
| LLM NPU 8080 | `curl -s http://127.0.0.1:18080/health` | `{"status":"ok"}` |
| Hermes API 8642 | `curl -s http://127.0.0.1:18642/health` | `200` |
| vision-proxy 8083 | `curl -s http://127.0.0.1:18083/v1/models` | list of models, `qwen3-vl-2b-instruct` |
| SD helper | `curl -s http://127.0.0.1:19120/sd/status` | `ready: true`, `models[].ready` |
| Telegram API via VPN | `adb shell "curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/"` | `302 ~0.3s` |
| Moon/tunnel | `adb shell "ip -o addr show tun0"` | a line with `tun0` |

Port forwarding:

```sh
adb forward tcp:19120 tcp:9120
adb forward tcp:18080 tcp:8080
adb forward tcp:18642 tcp:8642
adb forward tcp:18083 tcp:8083
adb forward tcp:18084 tcp:8084
```

> After restarting the adb server/PC, forwards are reset — add them to autostart or run them before monitoring.

## Logs

| File (in Termux `~/.hermes/logs/`) | What's Inside |
|---|---|
| `gateway.log` | Hermes start/restart, Telegram polling, responses (`response ready: ... time=... api_calls=...`), cron, errors |
| `npu-helper.log` | model deployment, switches, vision acquire/release, SD jobs |
| `vision-proxy.log` | `vlm not running -> helper /vision/acquire`, `acquire done in ...s`, `vlm request done in ...s`, `release ok=True in ...s` |
| `model-switch.log` | scheduled/completed model switches |
| `sd-gen-*.log` | `sd-cli-vkhex` log for a specific generation (`[E]` errors, device lost, etc.) |
| `errors.log`, `agent.log` | tool/agent errors |

On the device (root):
- Shadow Link diagnostic log: `/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt` (see [09](09-shadow-link-and-network.md));
- NPU server logs: `/data/local/tmp/hexserver.log` (main LLM), `/data/local/tmp/vision-npu.log` (VLM).

Reminder: `gateway.log` uses local time, while the Shadow Link diagnostic log uses UTC.

## Background Tunnel and Gateway Monitor: `watch_tunnel.py`

[`scripts/watch_tunnel.py`](../../scripts/watch_tunnel.py) runs on a PC. Every 25 s it queries the helper (`http://127.0.0.1:19120/status`), checks `tun0` on the device, and writes changes to `tunnel_watch.log`. When `gateway != 200` or `tun0` disappears, it saves a copy of the Shadow Link diagnostic log (`nova_diag_<date>.txt`) next to the script.

Before starting:

```sh
adb forward tcp:19120 tcp:9120
# при необходимости:
# $env:ADB_SERIAL = "..."   (Windows PowerShell)  /  export ADB_SERIAL=... (bash)
python scripts/watch_tunnel.py
```

Environment variables: `ADB_PATH`, `ADB_SERIAL`, `HELPER_STATUS_URL`, `SHADOW_LINK_DIAG`, `WATCH_LOG`, `WATCH_HOURS` (default 4 hours). Example log lines:

```
[2026-12-19 13:33:57] state gw=200 npu=False active=qwen3-... job=waiting tun=True mem=6.99GB
[2026-12-19 13:34:47] state gw=200 npu=True active=gpt-oss-20b-mxfp4 job=gateway tun=True mem=5.24GB
[2026-12-19 13:41:30] state gw=0 npu=True active=gpt-oss-20b-mxfp4 job=gateway tun=True mem=5.42GB
[2026-12-19 13:41:30] diagnostic snapshot saved: ...\nova_diag_134130.txt
```

A brief `gw=0` during a model switch/gateway restart is normal. The important signal is `tun=False` or `gw=0` that does not recover within 1–2 minutes.

## Boot-loop Protection: `bootloop_guard.py`

Before a risky model/context change:

```sh
python scripts/bootloop_guard.py --safe-conf safe_npu_active.conf --safe-mark Qwen3-30B-A3B-Instruct-2507
```

See [03](03-models-and-npu-helper.md). Keep a safe config (GPT-OSS-20B or Qwen3-30B) and an ADB access method at hand.

## Backup

### What Must Be Backed Up

- `~/.hermes/scripts/` — `npu-helper.py`, `vision-proxy.py`, `autostart.sh`, `boot-runner.sh`, etc.;
- `~/.hermes/skills/model-control/`, `~/.hermes/plugins/image_gen/local-sd/`;
- `~/.hermes/config.yaml` and `.env` — **secret** (keep only in a secure place/an encrypted archive; never in public git);
- `~/.hermes/cron/jobs.json` (schedules), optionally `model_labels.json`, `api_server_key.txt`;
- `scripts/*` on the PC and `/data/local/tmp/npu-active.conf`, `hex-server-generic.sh`, `start/stop-vlm-npu.sh`, `99-hermes-autostart.sh`;
- the Shadow Link APK/Hermes app builds (if you use them); the keystore — separately and securely.

### What Is Usually Excluded from Frequent Backups (Large/Recoverable)

`~/.hermes/models/` (GGUF), `~/.hermes/vision/` (VLM), `~/.hermes/llama-cpu/`, `~/.hermes/sd/` (safetensors, RealESRGAN, binaries), `~/.hermes/cache/`, `~/.hermes/images/`, `~/.hermes/logs/`, `~/.termux` (except settings, if needed).

### Example Archive (Termux)

```sh
cd ~
tar czf ~/storage/downloads/hermes-cfg-$(date +%Y%m%d-%H%M).tar.gz \
  .hermes/scripts .hermes/skills .hermes/plugins .hermes/config.yaml .hermes/.env \
  .hermes/model_labels.json .hermes/cron/jobs.json .hermes/boot-runner.sh \
  .hermes/api_server_key.txt 2>/dev/null
```

A full "post-root" backup (like `post-root-backup.tar.gz`): `.hermes` without the large directories + `.termux` (optional) — tens of MB. Treat `.env`/`config.yaml`/keys inside the archive as secrets.

From a PC you can run `adb exec-out su -c 'tar ...' > backup.tar.gz` or copy via `adb pull`.

### Recovery Procedure After a Reset/Reinstall

1. Termux (F-Droid/GitHub) + packages + battery permissions; optionally root (Magisk) for the NPU/autostart.
2. Install Hermes Agent ([04](04-hermes-agent.md)); check `hermes --version`.
3. Deploy `llama.cpp` b12977, `npu-active.conf`, and the launch scripts; download the GGUF models.
4. Restore `~/.hermes` (scripts, config, .env, skills, plugins, cron); set permissions `chmod 600 ~/.hermes/.env`.
5. Install helper dependencies: Python packages in the Hermes venv (telegram and others — see [05](05-telegram-bot.md)), `vision-proxy.py`, and if needed the Vision ([07](07-vision.md)) and SD ([08](08-image-generation.md)) models.
6. Enable the `image_gen/local-sd` plugin if you use images; restart the gateway.
7. Set up Shadow Link/LinkNET (VPN) for `api.telegram.org`, check `curl` → `302`.
8. Start the services (helper 9120 → vision-proxy 8083 → gateway) and run the checklist from the top of this document. For autostart — `99-hermes-autostart.sh` + `boot-runner.sh`.

### Automatic Backup via cron (Optional)

A Hermes no-agent job can, for example, put the configs into `~/storage/downloads/` once a day; or use a simple scheduled shell script in Termux. Do not send archives containing secrets to public chats/clouds without encryption.

### Our Production Auto-Backup (tablet + PC + OneDrive)

- **Tablet:** cron `daily-backup` (`id af38376cd2d6`) runs `~/.hermes/scripts/daily_backup.sh` daily at **09:05 MSK**. At the start it immediately sends a Telegram message "🗄️ Автобэкап Hermes: начал формирование бэкапа (DD.MM HH:MM)", then creates `~/.hermes/backups/hermes-cfg-YYYYMMDD-HHMMSS.tar.gz` (mode 600; scripts, skills, plugins, `config.yaml`, `.env`, `model_labels.json`, `cron/jobs.json`, `boot-runner.sh`, `api_server_key.txt`, `npu-active.conf`, `SOUL.md`; without models/logs/images), keeping the last 7 archives. Silent after success; on failure it reports to Telegram and `~/.hermes/logs/backup.log`.
- **PC:** [`scripts/extra/backup_pull.py`](../../scripts/extra/backup_pull.py) pulls fresh archives from the tablet over ADB into `backup-20261217-post-root/tablet-autobackups/` (a OneDrive folder) and verifies the latest archive (`tarfile`; checks `config.yaml`, `.env`, `scripts/npu-helper.py`, `cron/jobs.json`, `SOUL.md` and non-zero data size). If no tablet is connected, it exits quietly with code 0.
- A Windows Task Scheduler task **`AstraAILabPullBackups`** runs daily at **10:00** (after the tablet backup) with `backup_pull.py --dest ".../backup-20261217-post-root/tablet-autobackups"`. Manual run: `python scripts/extra/backup_pull.py --dest "<folder>"`.
- Verified 2026-12-19: 2 archives pulled, the latest one (`hermes-cfg-20261219-163901.tar.gz`) passed verification — 453 members, ~3.58 MB uncompressed, all required files present.
