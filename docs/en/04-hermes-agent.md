# 04. Installing and Configuring Hermes Agent

## 1. Installation in Termux

In our configuration, Hermes Agent is installed from the **NousResearch APT repository (canary)**:

```sh
bash scripts/hermes-install.sh
```

The script [`scripts/hermes-install.sh`](../../scripts/hermes-install.sh):

- adds the GPG key and APT source `https://hermes-assets.nousresearch.com/releases/termux/canary`;
- installs the `hermes-agent` package (in our build — **v0.23.6+canary.20261204T064749Z**, venv Python 3.14.6, `$PREFIX/lib/hermes-agent/`);
- if the repository is unavailable, use the official Hermes Agent instructions for Termux.

Check:

```sh
hermes --version
hermes --help | head -30
```

> The logs may contain the warning `ModuleNotFoundError: No module named 'nemo_relay'` (Relay runtime) — in our build it is harmless and does not affect the gateway/tools.

## 2. Initial Hermes setup

Run `hermes setup` (or create `~/.hermes/config.yaml` manually from [`configs/config.example.yaml`](../../configs/config.example.yaml)):

```sh
hermes setup
```

Choose a **custom (OpenAI-compatible) endpoint**:

- Base URL: `http://127.0.0.1:8080/v1` (local `llama-server` on NPU);
- Model: `gpt-oss-20b-mxfp4` (alias of the active model, see `npu-active.conf`);
- API key: any non-empty value (for example, `local`); the local server does not check it.

Minimal working `~/.hermes/config.yaml` (without dashboard secrets!):

```yaml
model:
  provider: custom
  base_url: http://127.0.0.1:8080/v1
  default: gpt-oss-20b-mxfp4

platforms:
  api_server:
    enabled: true
    host: 127.0.0.1
    port: 8642
  telegram:
    enabled: true

auxiliary:
  vision:
    provider: custom
    base_url: http://127.0.0.1:8083/v1
    model: qwen3-vl-2b-instruct
    api_key: local
    timeout: 900

browser:
  executable_path: /data/data/com.termux/files/usr/bin/chromium-browser

approvals:
  mode: "off"          # осознанный риск: агент не спрашивает подтверждения

image_gen:
  provider: local-sd

plugins:
  enabled:
  - image_gen/local-sd
```

> **Never publish your real `config.yaml`:** on the first launch of `hermes dashboard`, Hermes adds a `dashboard.basic_auth` section with `password_hash` and `secret`. It is intentionally absent from the repository.

Environment variables (`~/.hermes/.env`, `chmod 600`) — see [`configs/env.example`](../../configs/env.example):

```sh
API_SERVER_KEY=<длинная случайная строка>
TELEGRAM_BOT_TOKEN=<токен из @BotFather>
TELEGRAM_ALLOWED_USERS=<ваш numeric user id>
TELEGRAM_HOME_CHANNEL=<ваш numeric chat id / user id для ЛС>
```

It is also convenient to store the API server key in `~/.hermes/api_server_key.txt` (used by the auxiliary scripts `chat_api.py`, `restart_gateway.py`; the format is just a line with the key; if it starts with `KEY=`, the scripts take that into account).

## 3. Starting the gateway and services

Startup order on the tablet (usually everything is handled by `boot-runner.sh` from [02](02-tablet-and-termux.md)):

```sh
# 1) NPU llama-server с активной моделью (от root)
su -c 'sh /data/local/tmp/hex-server-generic.sh'
curl -s http://127.0.0.1:8080/health

# 2) npu-helper (порт 9120) — в Termux
setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &

# 3) vision-proxy (порт 8083)
setsid nohup python ~/.hermes/scripts/vision-proxy.py >> ~/.hermes/logs/vision-proxy.log 2>&1 < /dev/null &

# 4) Hermes gateway (порты 8642 API, Telegram polling, cron)
setsid nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 < /dev/null &
```

Check:

```sh
curl -s http://127.0.0.1:9120/status | python -m json.tool | head -40
curl -s -H "Authorization: Bearer $API_SERVER_KEY" http://127.0.0.1:8642/v1/models
tail -n 20 ~/.hermes/logs/gateway.log
```

### Restarting the gateway from the PC

[`scripts/restart_gateway.py`](../../scripts/restart_gateway.py) cleanly stops the old `hermes gateway run`, waits for port 8642 to be released, starts a new one, and waits for health=200 (~20–60 s). Run it from Termux:

```sh
python /data/local/tmp/restart_gateway.py
```

(Copy the script to the tablet: `adb push scripts/restart_gateway.py /data/local/tmp/`; Termux can read `/data/local/tmp`.)

## 4. Agent tools

List/enable/disable toolsets for the API server (used by Telegram and `chat_api.py`):

```sh
hermes tools list --platform api_server
hermes tools enable --platform api_server browser web
hermes tools disable --platform api_server some_toolset
```

In our configuration, these are enabled: `browser` (Chromium), `clarify`, `code_execution`, `connections`, `cronjob`, `delegation`, `file`, `image_gen`, `memory`, `session_search`, `skills`, `terminal`, `todo`, `tts`, `vision`, `web`. MCP servers are disabled (to save RAM).

Notes:

- **Browser:** requires `TMPDIR=$PREFIX/tmp` (Hermes/helper set it themselves). Without it, Chromium crashes with `platform_shared_memory_region_posix.cc` / exit -5.
- **`approvals.mode: "off"`** — the agent executes tools without confirmations; in Telegram only your user id is allowed (`TELEGRAM_ALLOWED_USERS`).
- **`delegate_task`/`execute_code`/`tts`/`image_gen`** are available if enabled in the current model's profile (the helper applies the profile itself when switching slots, see [03](03-models-and-npu-helper.md)).
- The **Dynamic tool schema** for `image_generate` appears only if the `local-sd` plugin is enabled and the helper reports at least one ready SD model (`/sd/status` → `ready: true`). After installing the models, restart the gateway.

## 5. Local chat via the API

[`scripts/extra/chat_api.py`](../../scripts/extra/chat_api.py) sends a request to the Hermes API (8642) with the key from `~/.hermes/api_server_key.txt`:

```sh
python /data/local/tmp/chat_api.py "Привет! Кто ты?"
# или передать путь к файлу с промптом:
python /data/local/tmp/chat_api.py /data/local/tmp/prompt.txt
```

The timeout in the script is 420 s; GPT-OSS-20B in the agent responds in 1.5–4 minutes.

## 6. Dashboard

The dashboard is at `127.0.0.1:9119`:

```sh
hermes dashboard --no-open --host 127.0.0.1 --port 9119
```

From the PC: `adb forward tcp:19119 tcp:9119` and open `http://127.0.0.1:19119`. Access is protected by basic-auth; the login/password are generated by Hermes and stored in `config.yaml` (`dashboard.basic_auth`) — **do not publish them**.

## 7. Agent speed and behavior (2026-12-26)

- `auxiliary.title_generation.enabled: false` + `model_upgrade_enabled: false`: no background session-title LLM calls (they used to time out at 30 s and occupy the single NPU slot).
- `platform_toolsets.telegram`: 8 toolsets — `terminal`, `file`, `skills`, `web`, `vision`, `image_gen`, `telegram_send`, `cronjob` (14 tools, 18.9 KB of schemas vs 19 tools / 33 KB).
- `tools.tool_search.enabled: "off"`: bridge tools `tool_search`/`tool_describe`/`tool_call` are gone; all 14 tools are visible to the model at once, including `telegram_send_file`.
- `streaming.enabled: true`: Telegram replies are streamed (drafts/edits).
- `kanban.dispatch_in_gateway: false`, `notify_in_gateway: false`: no per-minute kanban dispatcher tick and no memory-pressure warnings in the log.
- `TERMINAL_MAX_FOREGROUND_TIMEOUT=2400` via env in `scripts/extra/autostart.sh`, `scripts/npu-helper.py`, `scripts/restart_gateway.py`: a model-supplied `timeout: 2000` no longer turns a command into a background process (`process_manage poll`); `SOUL.md` also says to omit `timeout` (default 180 s) or use ≤120.
- `SOUL.md` also: `/sdcard`/`/storage/emulated/0` only via `su -c '...'`; exact file names only (a missing file returns `similar_files` from `telegram_send_file`); do not reply to `[IMPORTANT: ...]`/`[INTERNAL NOTIFICATION ...]`; execute instead of narrating a plan.
- Measured after `/new` on 2026-12-26 15:36: prompt 9103 tokens, cold reply 15.7 s, `terminal ls -1` 0.2 s (no background), second reply 8.7 s (98% cache, 99 tokens). `hermes prompt-size --platform telegram`: system 18.3 KB + tool schemas 18.9 KB (14 tools). After editing `SOUL.md`/plugins an existing session keeps the old cached prompt — send `/new`.
