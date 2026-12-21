# 06. Cron, Reminders, and Notifications

The Hermes scheduler runs **inside the gateway** (`hermes gateway run`); no separate daemon is needed. Data is stored in `~/.hermes/cron/` (`jobs.json`, `executions.db`, `output/`).

## Checking Status

```sh
hermes cron status
hermes cron list
hermes cron doctor
```

`hermes cron status` should show `Gateway is running — cron jobs will fire automatically` and a recent `Ticker heartbeat`. The scheduler tick is about once a minute; tasks whose time has come are launched within ~1 minute.

## Quick Delivery Without the LLM

```sh
echo "Привет из Termux $(date +%H:%M)" | hermes send -t telegram
# или:
hermes send -t telegram -f /path/to/text.txt
```

`hermes send` uses the token from `.env` and the platform from `config.yaml`; the LLM is not involved, so delivery is instant. This is the best way for simple notifications.

## No-agent Cron (Recommended for Reminders/Alerts)

The script is placed in `~/.hermes/scripts/`; its **stdout is delivered as a message** (empty output = nothing is sent). It runs instantly and does not occupy the NPU.

Example `~/.hermes/scripts/reminder.sh`:

```sh
#!/bin/sh
echo "Напоминание: проверить бэкап Hermes"
```

```sh
chmod +x ~/.hermes/scripts/reminder.sh
hermes cron create "5m" "ignored" --name reminder-backup \
  --script reminder.sh --no-agent --deliver telegram --repeat 1
```

- `"5m"` — a single run in 5 minutes; `every 2h`, cron expressions like `0 9 * * *`, etc. are also supported.
- `--repeat 1` — a one-shot task; after it runs, it disappears from `hermes cron list`.
- `--deliver telegram` — to `TELEGRAM_HOME_CHANNEL`; you can also use `telegram:<chat_id>` or `local`.
- Viewing history/results: `hermes cron runs <job_id>` or `sqlite3 ~/.hermes/cron/executions.db "select job_id,status,delivery_outcome,started_at,finished_at from executions order by rowid desc limit 5"` (sqlite3 may not be installed — use Python's `sqlite3`).

A battle-tested no-agent example is [`scripts/extra/health_watchdog.sh`](../../scripts/extra/health_watchdog.sh) (silent while everything is healthy). In our test, the no-agent job completed in <1 s, `status=completed`, `delivery_outcome=delivered`.

## Agentic Cron Job

If you need the job to be executed by the agent (an LLM with tools):

```sh
hermes cron create "2m" "Напиши в чат ровно одну строку: Проверка cron-агента прошла." \
  --name cron-agent-test --deliver telegram --repeat 1
```

- In our test, such a job finished in **~107 s** (GPT-OSS-20B), `completed`, `delivered`.
- You can pin the model/provider: `--model`, `--provider`, `--reasoning-effort`; for speed, use a lighter model/less context, but keep tool quality in mind.
- The agent **does not always** follow a simple prompt: in another test (the request "create a reminder in 2 minutes"), GPT-OSS took 314 s and 18 API calls to create a job with a garbage name, then tried to create a `telegram-reminder` skill with the wrong command `hermes telegram send` (the correct one is `hermes send -t telegram`). Conclusion: **for reminders, use no-agent cron or `hermes send`, not the agent**.

## Useful Examples

- **Daily summary/reminder at 9:00**:

```sh
hermes cron create "0 9 * * *" "ignored" --name morning-reminder \
  --script morning.sh --no-agent --deliver telegram
```

- **Check every hour that the gateway/tunnel is alive** (a no-agent script checks `curl -m 3 http://127.0.0.1:9120/status` and stays silent if everything is OK):

```sh
#!/bin/sh
# ~/.hermes/scripts/watchdog.sh
curl -s -m 4 http://127.0.0.1:9120/status | grep -q '"gateway": 200' || echo "Hermes helper/gateway недоступен $(date +%H:%M)"
```

```sh
hermes cron create "every 15m" "ignored" --name watchdog --script watchdog.sh --no-agent --deliver telegram
```

- **Removal/pause**:

```sh
hermes cron pause <job_id>
hermes cron resume <job_id>
hermes cron cancel <job_id>    # остановить текущий запуск
hermes cron remove <job_id>
```

## Our production cron jobs (installed 2026-12-19/20)

The scripts live in `~/.hermes/scripts/`; example copies are in `scripts/extra/` (`health_watchdog.sh`, `morning_digest.sh`, `daily_backup.sh`, `vpn_keeper.sh`):

- **health-watchdog** (`id 289d7574f340`, `every 15m`, no-agent): checks helper 9120 (`gateway=200`, `npu_health`, no deploy in progress), `/sd/status` (`ready`), vision-proxy 8083 (`"proxy": true`) and `https://api.telegram.org/` (expects `302`; retries twice so a brief WARP drop does not raise a false alarm). Silent when everything is OK; on failure sends `⚠️ Astra Lab watchdog HH:MM: ...` to Telegram.
- **morning-digest** (`id f1c21b969e97`, `0 9 * * *`, no-agent): morning summary — active model and ctx, gateway/NPU, free RAM, SD model readiness, number of gallery images, vision proxy, Telegram API reachability, `tun0` status, **battery/charge** (`su -c 'dumpsys battery'`: percent, charging/discharging/full status, temperature, charging yes/no) and **cooling mode** (`settings get system fan_state_of_mode`: fast/balanced), USD/EUR→RUB rates (open.er-api.com), weather (if a city is set in `~/.hermes/digest_city.txt`, e.g. `Москва`; open-meteo.com, no API key), and backup archive freshness (warns if older than 26 h). Delivered to Telegram at 09:00 (MSK). Direct `/sys/class/power_supply` reads from Termux without root are denied — hence `su -c dumpsys battery`.
- **daily-backup** (`id af38376cd2d6`, `5 9 * * *`, no-agent): local archive `~/.hermes/backups/hermes-cfg-YYYYMMDD-HHMMSS.tar.gz` (scripts, skills, plugins, `config.yaml`, `memories`, `model_labels.json`, `cron/jobs.json`, `boot-runner.sh`, `npu-active.conf`, `SOUL.md`; mode 600; without models/logs/images), keeps the last 7 archives. **Secrets are not included:** `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt` are excluded (also `*.bak*`, `__pycache__`, `.curator_*`) — store them separately (password manager/encrypted archive). Sends an immediate Telegram notification «🗄️ Автобэкап Hermes: начал формирование бэкапа…» at start; stays silent afterwards on success, and on failure reports to Telegram and writes `~/.hermes/logs/backup.log`.
- **vpn-keeper** (`id 440724478d57`, `*/5 * * * *`, no-agent): checks `tun0` and `https://api.telegram.org/` (`302`); on failure, if the screen is awake, tries to reconnect Shadow Link via `shadow_auto_connect.sh` (UI fallback), logs to `~/.hermes/logs/vpn_keeper.log`, and after recovery sends one short Telegram notification. While the VPN is down, Telegram alerts from the tablet cannot be delivered — the recovery message arrives once the tunnel is back.
- **resource-watchdog** (`id a00e4d823ff5`, `*/5 * * * *`, no-agent, script [`scripts/extra/resource_watchdog.sh`](../../scripts/extra/resource_watchdog.sh)): monitors resources under load — battery temperature (`dumpsys battery`, threshold 40.0 °C), skin (`skin-msm-therm`, 40.0 °C), max SoC (cpu/gpuss/aoss/ddr zones, 75.0 °C), free RAM (<400 MB) and charge (≤15% and not charging). When a threshold is exceeded it sends a Telegram alert with the reason, battery/temperatures/RAM/active model and a recommendation; repeat alerts at most once per hour (`RES_COOLDOWN=3600`), and one "✅ resources normal" message after recovery. Silent when healthy. Thresholds can be overridden via env (`RES_TEMP_WARN`, `RES_SKIN_WARN`, `RES_SOC_WARN`, `RES_MEM_WARN_MB`, `RES_BATTERY_LOW`, `RES_STATE_FILE`). Verified 2026-12-20: with RAM 251–313 MB on "Мега кодер" the alert was delivered (`delivery_outcome=delivered`), state in `~/.hermes/.resource_watchdog_state`.
  - **Auto-cooling on temperature:** when the trigger is temperature (battery ≥40.0 °C, skin ≥40.0 °C or SoC ≥75.0 °C), the watchdog (`RES_FAN_LAUNCH=1`, default) wakes the screen, opens the system cooling fan app `cn.nubia.fan` (`am start -a cn.nubia.fan.action.FAN_MODE_CHOOSE_ACTIVITY`), finds the "Быстрое охлаждение" / "Fast cooling" row via `uiautomator dump`, taps it, verifies `checked=true`, and returns HOME; the alert includes a "Cooling: …" line. Fan actions are independent of the 1-hour alert cooldown: if temperature crosses the threshold while an alert cooldown is active (for example after a RAM alert), the watchdog still switches to "Fast cooling" immediately and sends a short temperature notice. By default `RES_FAN_RESTORE=1`: as soon as temperature is normal again (battery/skin <40 °C and SoC <75 °C) the watchdog switches back to "Сбалансированное рассеяние тепла" / "Balanced heat dissipation" — even if RAM is still below its threshold; `RES_FAN_RESTORE=0` disables auto-restore. Manual test: `RES_FAN_TEST=fast|balanced bash ~/.hermes/scripts/resource_watchdog.sh`. Notes: requires root (`su`) and an unlocked screen (a secure PIN/password lock blocks the UI switch — the alert is still sent with the failure reason); verified 2026-12-20: `RES_FAN_TEST=fast` → `fan_state_of_mode=0`, `balanced` → `fan_state_of_mode=1`.

> ⚠️ **Line endings:** shell scripts in `~/.hermes/scripts/` must use **LF**, not CRLF. If a script reaches the tablet from a CRLF working copy (for example, after `adb push` of a Windows-edited file), cron fails with code 2: `health_watchdog.sh: строка 7: $'\r': команда не найдена`. Fix: `sed -i 's/\r$//' ~/.hermes/scripts/*.sh`, then `bash -n ~/.hermes/scripts/*.sh` and `hermes cron run <job_id>`. The repo enforces LF via `.gitattributes`, and `install_termux_files.sh` strips CR when copying.

Inspect/manage: `hermes cron list`, `hermes cron runs <id>`, `hermes cron pause|resume|remove <id>`. You can run the scripts manually: `bash ~/.hermes/scripts/health_watchdog.sh`, etc. `--timezone Europe/Moscow` may be unavailable in this build (no tzdata in zoneinfo) — the system time zone (UTC+3) is used instead.

## Limitations

- The scheduler lives inside the gateway: if the gateway is stopped/crashed, jobs will not run until it comes up again. `cron.catch_up_missed`/`--catch-up` determine how missed runs are handled when it returns.
- The time zone is the system one (in our configuration UTC+3, Europe/Moscow); you can set `--timezone`.
- Times in `gateway.log` and `executions.db` are local; in the Shadow Link diagnostic log they are UTC.
