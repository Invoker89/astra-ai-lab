# 05. Telegram Bot: Setting Up from Scratch

Yes, for a new user (or after a tablet reset), the Telegram bot **needs to be set up separately**. On our working tablet it is already configured and running; below is what exactly needs to be done and what went into the instructions.

## What You Will Need

1. A Telegram account and **your own numeric user id** (look it up via `@userinfobot` or a similar bot).
2. A bot token from **@BotFather**.
3. A working Hermes Agent in Termux ([04-hermes-agent.md](04-hermes-agent.md)).
4. Network access to `api.telegram.org`. If your provider blocks it by IP (as ours does), you need Shadow Link in LinkNET/WARP mode or another VPN/proxy — see [09-shadow-link-and-network.md](09-shadow-link-and-network.md).

> A bot token is a secret. Do not send it in chats, do not commit it to git, and do not show it in logs. If it leaks, immediately run `/revoke` in @BotFather.

## Step 1. Create a Bot in @BotFather

1. In Telegram, open **@BotFather** → `/newbot`.
2. Set a (display) name and a username ending in `bot`.
3. Copy the token in the form `123456789:AA...`.

Optionally, you can set a description, avatar, and commands (`/setcommands`). Hermes registers the command menu itself on startup (in the log: `set_my_commands OK`).

## Step 2. Write the Secrets to `~/.hermes/.env`

```sh
cat > ~/.hermes/.env <<'EOF'
API_SERVER_KEY=<длинная случайная строка>
TELEGRAM_BOT_TOKEN=<токен из BotFather>
TELEGRAM_ALLOWED_USERS=<ваш numeric user id>
TELEGRAM_HOME_CHANNEL=<ваш numeric user id (ЛС с ботом)>
EOF
chmod 600 ~/.hermes/.env
```

- `TELEGRAM_ALLOWED_USERS` — comma-separated list of allowed user ids; messages from anyone else are ignored. **Be sure to restrict access.**
- `TELEGRAM_HOME_CHANNEL` — chat_id for delivering cron/notifications; for direct messages this is your numeric user id. For a group — the group id (usually negative, e.g. `-100...`).
- `API_SERVER_KEY` — the key for the Hermes local API (also used in `api_server_key.txt`).

Template: [`configs/env.example`](../../configs/env.example).

## Step 3. Enable the Platform in `config.yaml`

In `~/.hermes/config.yaml`:

```yaml
platforms:
  api_server:
    enabled: true
    host: 127.0.0.1
    port: 8642
  telegram:
    enabled: true
```

## Step 4. Telegram Dependencies in the Hermes venv

Hermes uses Python from `/data/data/com.termux/files/usr/lib/hermes-agent/venv`. The following packages are required:

- `python-telegram-bot` **22.8**
- `aiolimiter` **1.2.1**
- `apscheduler` **3.11.3**
- `cachetools` **7.3.6**
- `tzlocal` **5.4.5**
- `tornado` **6.6.2** (a pure Python package, since the build may not find Rust)

In our build, automatic platform installation failed: `uv`/the build of `psutil` from git could not find `git`. So the packages were installed manually into the venv (Hermes `site-packages`). If the gateway log shows `ModuleNotFoundError: telegram` / `apscheduler` / `aiolimiter` on startup, install them into the Hermes venv:

```sh
VENV=/data/data/com.termux/files/usr/lib/hermes-agent/venv
# если в venv есть pip / uv:
# $VENV/bin/python -m pip install "python-telegram-bot==22.8" aiolimiter==1.2.1 apscheduler==3.11.3 cachetools==7.3.6 tzlocal==5.4.5 tornado==6.6.2
# либо через uv:
# uv pip install --python "$VENV/bin/python" ...
# либо колесами (whl, cp314/aarch64) вручную в $VENV/lib/python3.14/site-packages
```

Verify the imports:

```sh
$VENV/bin/python -c "import telegram, aiolimiter, apscheduler, cachetools, tzlocal, tornado; print('ok', telegram.__version__)"
```

> If you decide to install `git` and rebuild the dependencies via `hermes`/`uv`, do not install unnecessary heavy packages; plain `git` in Termux solves the "Git executable not found" error.

## Step 5. Network: Access to `api.telegram.org`

Check from the tablet (with VPN/Shadow Link enabled):

```sh
curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/
```

Expected: `302` in ~0.2–0.5 s. If you get a timeout/`000` — see [09](09-shadow-link-and-network.md).

Our experience:
- direct access without a VPN — timeout (blocking at the provider's IP level);
- **Shadow Link → LinkNET/WARP (RU or AUTO)** — works;
- ByeDPI Proxy mode (SOCKS5 `127.0.0.1:1080`) — does not bypass the Bot API block;
- **TG WS** in Shadow Link — MTProto only, for the Telegram client; it **does not proxy the Bot API** and does not help Hermes;
- if you already have an external SOCKS/HTTP proxy/VPS, you can set `HTTPS_PROXY` in `.env` instead of a VPN.

## Step 6. Launch and Verify

```sh
setsid nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 < /dev/null &
```

The log should show:

```
[Telegram] Connecting to Telegram ...
[Telegram] Telegram polling confirmed healthy: getUpdates progressing (generation 1)
[Telegram] Connected to Telegram (polling mode)
[Telegram] set_my_commands OK ...
```

Send the bot a DM: "Hello". The first response from GPT-OSS-20B may take 1.5–4 minutes (while it loads/thinks); the log will show `response ready: ... time=... api_calls=...`.

Testing delivery without the LLM (instant):

```sh
echo "Тест уведомления из Termux" | hermes send -t telegram
# вывод: Sent to telegram home channel (chat_id: ...)
```

## Step 7. Restart After Changes

After editing `.env`/`config.yaml`, restart the gateway ([`scripts/restart_gateway.py`](../../scripts/restart_gateway.py)):

```sh
python /data/local/tmp/restart_gateway.py
```

The old gateway shuts down in ~3–30 s (waiting for port 8642), the new one comes up in ~20–60 s, and Telegram polling connects after another ~10–20 s. The gateway also restarts when switching models (changing slots) — this is normal; the bot catches up on messages once it recovers.

## Common Issues

| Symptom | Cause / Solution |
|---|---|
| `Telegram network error` / `ReadError` / `RECORD_LAYER_FAILURE` in the log | the tunnel/network is gone. Check `tun0`, `curl api.telegram.org`, Shadow Link, the battery. The gateway reconnects on its own when the network returns |
| `ConnectError('All connection attempts failed')` | no access to `api.telegram.org` (VPN is off/in the wrong mode) |
| Bot is silent, but polling is healthy | the model is slow/busy (see `gateway.log`, `response ready`), or you are not in `TELEGRAM_ALLOWED_USERS`, or the bot is not in the right chat |
| `ModuleNotFoundError: telegram` | dependencies are not installed in the Hermes venv (step 4) |
| Replies with `[OUT-OF-BAND USER MESSAGE ...]` or raw JSON `{"tool":...}` | the weak "Universal 14B" model is active. Switch to "Smart Universal" (GPT-OSS-20B) via `model_control.py` |
| `set_my_commands` complains about the 60-command limit | normal: Hermes logs "60 commands registered, 5 hidden (over 60 limit)" |
| I want reminders/notifications | see [06-cron-and-notifications.md](06-cron-and-notifications.md); for simple messages use `hermes send -t telegram` or no-agent cron |
