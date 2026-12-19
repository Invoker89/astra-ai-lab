# 12. Procedure for Installing, Launching, and Using the Scripts (runbook)

This document is a single cheat sheet: **which script to put where, who should run it, in what order, and how to verify it**. Details on each component are in the corresponding chapters.

## 0. Who works where

| Where | Who | What they run |
|---|---|---|
| Tablet, Termux (u0_a486) | Termux user | `npu-helper.py` (9120), `vision-proxy.py` (8083), Hermes (`hermes gateway run`, 8642/Telegram/cron), `model_control.py`, `restart_gateway.py`, `chat_api.py`, `hermes send` |
| Tablet, `su` (root) / `/data/local/tmp` | root/shell | `hex-server-generic.sh` (LLM on 8080), `start-vlm-npu.sh` / `stop-vlm-npu.sh` (VLM on 8084), `/data/local/tmp/sd-hex/run-job.sh` (experimental SD on the NPU), `99-hermes-autostart.sh` (Magisk service.d) |
| PC | PC user + `adb` | `watch_tunnel.py`, `bootloop_guard.py`, `t_sd_api.py`, `restart_gateway.py` (copied to the tablet), `adb forward` port forwarding |

Scripts from `scripts/` are not run "directly from the repository" on the tablet: they must be copied once to the specified locations (via `adb push` + `su -c cp/chown/chmod` or `cp` in Termux).

## 1. Initial installation — order of steps

### Step 1. Preparing the tablet (no scripts)
Root/Magisk, Termux from F-Droid/GitHub, packages, battery, Shadow Link (LinkNET/WARP) — see [02](02-tablet-and-termux.md), [09](09-shadow-link-and-network.md).

### Step 2. Hermes Agent
```sh
bash scripts/hermes-install.sh          # выполнить в Termux (или скопировать на планшет и запустить оттуда)
hermes --version                         # ожидаем 0.23.x
```
Then `hermes setup` / `~/.hermes/config.yaml` and `~/.hermes/.env` — see [04](04-hermes-agent.md), [05](05-telegram-bot.md). **We do not start Gateway yet** (NPU/helper first), or we start it and then restart it via `restart_gateway.py`.

### Step 3. NPU engine and model (root)
1. Deploy `/data/local/tmp/llama-b12977/` and the libraries (libcdsprpc, OpenCL) — [03](03-models-and-npu-helper.md).
2. Put the active model config in place:
   ```sh
   adb push configs/npu-active.example.conf /data/local/tmp/npu-active.conf
   adb shell su -c 'chmod 644 /data/local/tmp/npu-active.conf'
   ```
   (fix `MODEL` to the real path to the `.gguf` in `~/.hermes/models/`).
3. Copy the launcher and VLM scripts:
   ```sh
   adb push scripts/hex-server-generic.sh scripts/start-vlm-npu.sh scripts/stop-vlm-npu.sh /data/local/tmp/
   adb shell su -c 'chmod 755 /data/local/tmp/hex-server-generic.sh /data/local/tmp/start-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh'
   ```
4. Start and check the LLM:
   ```sh
   adb shell su -c 'sh /data/local/tmp/hex-server-generic.sh'
   adb shell 'curl -s http://127.0.0.1:8080/health'   # {"status":"ok"}
   ```
   Log: `/data/local/tmp/hexserver.log`.

### Step 4. npu-helper and the model-control skill (Termux)
1. Copy the helper:
   ```sh
   # с ПК:
   adb push scripts/npu-helper.py /data/local/tmp/npu-helper.py
   # на планшете в Termux:
   cp /data/local/tmp/npu-helper.py ~/.hermes/scripts/npu-helper.py
   chmod 700 ~/.hermes/scripts/npu-helper.py
   ```
2. Copy the skill:
   ```sh
   mkdir -p ~/.hermes/skills/model-control
   cp /data/local/tmp/model_control.py /data/local/tmp/SKILL.md ~/.hermes/skills/model-control/  # файлы предварительно push-нуть с ПК
   ```
3. Start the helper (Termux):
   ```sh
   setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &
   curl -s http://127.0.0.1:9120/status        # ok:true, gateway/npu/gateway поля
   ```
   From a PC: `adb forward tcp:19120 tcp:9120` → `curl -s http://127.0.0.1:19120/status`.
4. Check slot control:
   ```sh
   $PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py slots
   $PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py status
   ```
   Switching is done only with `switch "<слот>"` (45 s delay, then restart of the NPU and gateway). Before a risky model — `bootloop_guard.py` (see below).

### Step 5. Vision (optional)
1. Download the VLM models into `~/.hermes/vision/` — [07](07-vision.md).
2. Start the proxy (Termux, after the helper):
   ```sh
   setsid nohup python ~/.hermes/scripts/vision-proxy.py >> ~/.hermes/logs/vision-proxy.log 2>&1 < /dev/null &
   curl -s http://127.0.0.1:8083/v1/models
   ```
3. Test with the tool: `python /data/local/tmp/test_vision_tool.py` (via the Hermes venv) — see [07](07-vision.md).

### Step 6. Image generation (optional)
1. Deploy `~/.hermes/sd/` (binary, models, Real-ESRGAN, `vk/`) — [08](08-image-generation.md).
2. Restart the helper (after changing `sd/`): `pkill -f npu-helper.py`, then start it again (as in step 4).
3. Install the plugin:
   ```sh
   # скопировать scripts/plugin-local-sd/{plugin.yaml,__init__.py} в ~/.hermes/plugins/image_gen/local-sd/
   hermes config set image_gen.provider local-sd
   # добавить "image_gen/local-sd" в plugins.enabled в config.yaml (вручную/через ruamel, если hermes plugins enable падает на git)
   ```
4. Restart the gateway (see step 7) and check:
   ```sh
   curl -s http://127.0.0.1:9120/sd/status     # ready:true
   hermes plugins list | grep -A1 local-sd       # enabled
   # тест инструмента Hermes:
   $PREFIX/lib/hermes-agent/venv/bin/python /data/local/tmp/test_image_tool.py "red apple, studio light" square
   ```

### Step 7. Hermes gateway (Termux)
```sh
setsid nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 < /dev/null &
# проверка:
curl -s http://127.0.0.1:8642/health
grep -a 'Connected to Telegram' ~/.hermes/logs/gateway.log | tail -n 1
echo "Тест" | hermes send -t telegram
```
After any changes to `.env`/`config.yaml`/plugins, use [`restart_gateway.py`](../../scripts/restart_gateway.py): copy it to the tablet (`adb push scripts/restart_gateway.py /data/local/tmp/`) and run `python /data/local/tmp/restart_gateway.py` in Termux — it waits for the old gateway to stop, brings up the new one, and shows health (expect 200 in ~20–60 s).

### Step 8. Autostart after reboot (root)
1. `boot-runner`: copy [`scripts/boot-runner.example.sh`](../../scripts/boot-runner.example.sh) to `~/.hermes/boot-runner.sh` (Termux, chmod 755) — it brings up the NPU server, helper, vision-proxy, and gateway.
2. `99-hermes-autostart.sh`: copy it to `/data/adb/service.d/` (root, chmod 755) — see [02](02-tablet-and-termux.md).
3. After a reboot, check the logs: `/data/local/tmp/hermes-boot-service.log`, `~/.hermes/logs/boot-runner.log`, `~/.hermes/logs/autostart.log`.

## 2. Startup order after a reboot

1. Android boots → Shadow Link brings up the VPN (LinkNET/WARP; check `tun0`).
2. Magisk service.d → `99-hermes-autostart.sh` → `boot-runner.sh`:
   1) `termux-wake-lock`;
   2) (optional) `su -c 'sh /data/local/tmp/hex-server-generic.sh'` → wait for `8080/health`;
   3) `npu-helper.py` (9120);
   4) `vision-proxy.py` (8083);
   5) `hermes gateway run` (8642; Telegram + cron).
3. Check: `curl 127.0.0.1:9120/status` → `ok`, `gateway: 200`, `npu_health: true`; `grep 'Connected to Telegram' gateway.log` is fresh.

## 3. Daily scenarios

| Scenario | What to do |
|---|---|
| Change the model | `model_control.py switch "<слот>"` → wait 45 s + 1–2 min (NPU + gateway restart) → check `/status` and Telegram polling in the log. For a risky model — under `bootloop_guard.py` |
| Restart only the gateway | `python /data/local/tmp/restart_gateway.py` (Termux) |
| Restart the helper | `pkill -f '/npu-helper.py'; setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &` |
| Restart the NPU LLM | `su -c 'sh /data/local/tmp/hex-server-generic.sh'`; check `curl 127.0.0.1:8080/health` |
| Reminder/notification | `echo "текст" \| hermes send -t telegram` or no-agent cron (`hermes cron create ... --script ... --no-agent --deliver telegram`) — see [06](06-cron-and-notifications.md) |
| Check image generation | `curl 127.0.0.1:9120/sd/status`; from a PC `python scripts/extra/t_sd_api.py 512 512 "prompt"`; on error — `~/.hermes/logs/sd-gen-*.log` |
| Check Vision | `curl 127.0.0.1:8083/v1/models`; test with `test_vision_tool.py` (in the Hermes venv) |
| Tunnel monitoring (PC) | `adb forward tcp:19120 tcp:9120`, then `python scripts/watch_tunnel.py` (log `tunnel_watch.log`, diagnostic snapshots on failure; `WATCH_HOURS=0` runs forever, task `AstraAILabTunnelWatch`) |
| One-command healthcheck | on the tablet: `python scripts/extra/healthcheck.py`; on a PC after `adb forward`: `python scripts/extra/healthcheck.py --pc` |
| VPN keeper manually | `bash ~/.hermes/scripts/vpn_keeper.sh; echo rc=$?` (silent when healthy, log `~/.hermes/logs/vpn_keeper.log`; cron `vpn-keeper` every 5 min) |
| Dial-over/Hermes API test | `python /data/local/tmp/chat_api.py "привет"` (or a path to a file with the prompt) |

## 4. Helper scripts and where they go

| Script | Where to put it | Who/what runs it | When |
|---|---|---|---|
| [`scripts/hermes-install.sh`](../../scripts/hermes-install.sh) | any Termux directory | `bash hermes-install.sh` (Termux) | once when installing Hermes |
| [`scripts/hex-server-generic.sh`](../../scripts/hex-server-generic.sh) | `/data/local/tmp/` | `su -c 'sh ...'` or boot-runner | start/restart of the LLM on the NPU (8080) |
| [`scripts/npu-helper.py`](../../scripts/npu-helper.py) | `~/.hermes/scripts/` | `python ...` (Termux, in the background) | after the NPU server; permanently |
| [`scripts/model-control/model_control.py`](../../scripts/model-control/model_control.py) + `SKILL.md` | `~/.hermes/skills/model-control/` | `$PREFIX/bin/python ... slots/status/switch` or the agent's skill | changing the model, viewing slots |
| [`scripts/start-vlm-npu.sh`](../../scripts/start-vlm-npu.sh) / [`stop-vlm-npu.sh`](../../scripts/stop-vlm-npu.sh) | `/data/local/tmp/` | automatically by the helper/vision-proxy; manually `su -c 'sh ...'` | Vision on the NPU (8084); manually for debugging |
| [`scripts/vision-proxy.py`](../../scripts/vision-proxy.py) | `~/.hermes/scripts/` | `python ...` (Termux, in the background) | after the helper; permanently when using Vision |
| [`scripts/plugin-local-sd/`](../../scripts/plugin-local-sd/) | `~/.hermes/plugins/image_gen/local-sd/` | loaded by Hermes itself (plugin) | after installing the SD models; enabled in config |
| [`scripts/restart_gateway.py`](../../scripts/restart_gateway.py) | `/data/local/tmp/` or `~/.hermes/scripts/` | `python ...` (Termux) | after edits to config/.env/plugins |
| [`scripts/boot-runner.example.sh`](../../scripts/boot-runner.example.sh) | `~/.hermes/boot-runner.sh` | `99-hermes-autostart.sh` (root → run-as Termux) | on every boot |
| [`scripts/99-hermes-autostart.sh`](../../scripts/99-hermes-autostart.sh) | `/data/adb/service.d/` | Magisk service.d (root) | on every boot |
| [`scripts/watch_tunnel.py`](../../scripts/watch_tunnel.py) | PC | `python scripts/watch_tunnel.py` | background monitoring (optional) |
| [`scripts/bootloop_guard.py`](../../scripts/bootloop_guard.py) | PC | `python scripts/bootloop_guard.py --safe-conf ... --safe-mark ...` | before a risky model change |
| [`scripts/extra/t_sd_api.py`](../../scripts/extra/t_sd_api.py) | PC (with `adb forward 19120→9120`) | `python scripts/extra/t_sd_api.py W H "prompt"` | checking `/sd/generate` |
| [`scripts/extra/chat_api.py`](../../scripts/extra/chat_api.py) | `/data/local/tmp/` | `python /data/local/tmp/chat_api.py ...` (Termux) | checking the Hermes API 8642 without Telegram |
| [`scripts/extra/test_vision_tool.py`](../../scripts/extra/test_vision_tool.py) | `/data/local/tmp/` | Hermes venv Python | checking `vision_analyze` |
| [`scripts/extra/test_image_tool.py`](../../scripts/extra/test_image_tool.py) | `/data/local/tmp/` | Hermes venv Python | checking `image_generate`/the local-sd plugin |
| [`scripts/extra/shadow_auto_connect.sh`](../../scripts/extra/shadow_auto_connect.sh) | `~/.hermes/scripts/` | `autostart.sh` (Termux, `su` for UI/tun0) | auto-connecting the Shadow Link VPN after reboot |
| [`scripts/extra/pack-vk.sh`](../../scripts/extra/pack-vk.sh) | Termux (one-time) | `bash pack-vk.sh` | packing the turnip bundle `vk/` for SD |
| [`scripts/extra/run-job.sh`](../../scripts/extra/run-job.sh) | `/data/local/tmp/sd-hex/` | by the admin/helper | only for the experimental SD on the NPU |
| [`scripts/extra/healthcheck.py`](../../scripts/extra/healthcheck.py) | Termux or PC | `python healthcheck.py` / `python healthcheck.py --pc` | quick check of the whole stack |
| [`scripts/extra/vpn_keeper.sh`](../../scripts/extra/vpn_keeper.sh) | `~/.hermes/scripts/` | no-agent cron `vpn-keeper` (`*/5 * * * *`) | watch `tun0` + Telegram API, reconnect VPN |
| [`scripts/extra/run_watch_tunnel.example.cmd`](../../scripts/extra/run_watch_tunnel.example.cmd) | PC (next to `watch_tunnel.py`) | Windows Task Scheduler / manually | persistent tunnel monitor (example launcher) |

## 5. Important cautions

- **Secrets** (`.env`, keys, keystore) — do not copy them to `/data/local/tmp` (accessible to the shell user) and do not commit them.
- Scripts run under `su` (`hex-server-generic.sh`, `start-vlm-npu.sh`, `run-job.sh`) should only be launched from trusted sources; after edits, check `chmod 755` / the owner.
- `bootloop_guard.py` requires a pre-prepared `safe_npu_active.conf` (for example, with GPT-OSS-20B) and a working ADB; keep it at hand before experiments.
- Do not run two model switches or SD generation + SDXL at the same time as a Vision swap: the NPU is a single one, races and OOM are possible.
- After an Android reboot without unlocking the screen, Termux's CE storage may be unavailable — `99-hermes-autostart.sh` waits for the unlock; check `/data/local/tmp/hermes-boot-service.log`.

## 6. Verifying and Restoring from the Auto-Backup

The archive `~/.hermes/backups/hermes-cfg-*.tar.gz` contains no secrets (`.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`). Restore test into a clean directory (Termux):

```sh
F=$(ls -t ~/.hermes/backups/hermes-cfg-*.tar.gz | head -1)
T=$(mktemp -d)
tar xzf "$F" -C "$T"
ls "$T/.hermes/config.yaml" "$T/.hermes/SOUL.md" "$T/.hermes/scripts/npu-helper.py" "$T/.hermes/cron/jobs.json"
find "$T/.hermes" -maxdepth 2 \( -name '.env' -o -name 'api_server_key.txt' -o -name 'hf_token.txt' -o -name 'dashboard_token.txt' \)   # must be empty
rm -rf "$T"
```

On the PC: `python scripts/extra/backup_pull.py --dest "<folder>"` pulls new archives and prints `verify: <archive> members=... bytes=... OK` (or `SECRETS FOUND` / `MISSING=...` with exit code 1). After restoring the configs from the archive, put `.env`/keys back manually from secure storage. Verified 2026-12-20 on `hermes-cfg-20261219-235149.tar.gz` (621 members, ~3.62 MB uncompressed, no secrets, required files present).
