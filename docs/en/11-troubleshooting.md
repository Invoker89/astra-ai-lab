# 11. Troubleshooting / Common Issues

## Model and Agent

**The bot replies with ASCII art instead of an image when asked to draw something.**
- `~/.hermes/SOUL.md` must contain the rule to use `image_generate` (example: [`configs/SOUL.example.md`](../../configs/SOUL.example.md)). After editing `SOUL.md`, an **existing Telegram conversation keeps its cached system prompt** — send `/new` (or `/reset`) to the bot and repeat the request; the new session picks up the rule (verified 2026-12-19: after `/new` the agent found `image_generate` via `tool_search`/`tool_describe`, generated HQ 1024×768 and sent the photo to Telegram). Also make sure the `local-sd` plugin is enabled and `/sd/status` → `ready: true`.

**The bot replies strangely: repeats `[OUT-OF-BAND USER MESSAGE …]`, prints raw JSON `{"tool":"web_search",...}` instead of calling a tool.**
- `huihui-ai Qwen3-14B abliterated` ("Universal 14B") is active. It has weak tool-calling. Switch to "Smart Universal" (GPT-OSS-20B MXFP4):
  ```sh
  python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"
  ```
- Do not use 14B for agentic/Telegram tasks; only for simple chat.

**Bot/agent replies are very slow (1.5–4 minutes).**
- This is a GPT-OSS-20B agent characteristic: most of the time is hidden reasoning tokens and generation (NPU prefill 150–400 tok/s, decode 6–11 tok/s). Check `gateway.log` for `response ready: ... time=... api_calls=...` and `prompt eval time`/`eval time` in `/data/local/tmp/hexserver.log`.
- **Speedups (measured 2026-12-20):**
  - `agent.reasoning_effort: low` in `~/.hermes/config.yaml` (`hermes config set agent.reasoning_effort low`, then restart the gateway): for "Ответь одним словом: ок" the model generates 17–38 tokens instead of 336; the tool-call test dropped from 75.7 to 41.0 s (balanced), and tool-calling correctness was preserved. Revert to medium: `hermes config unset agent.reasoning_effort` + restart gateway. If complex tool-call quality degrades, raise to `medium` or use `low` only for simple chat.
  - `GGML_HEXAGON_POWER_MODE=burst` in `/data/local/tmp/hex-server-generic.sh` (instead of `balanced`) + restart the NPU server: decode 10.9 tok/s vs 6–8, prefill 409 vs 357 tok/s, warm API reply 2 s (the first request after restart takes ~20–25 s for a cold prefill of 8853 tokens), warm tool-call test 5.7 s. Battery after the test 31.3 °C, thermal zone ~42.8 °C — watch the heat; revert to `balanced`/`power_saver` to save battery.
  - The first request after a gateway/llama-server restart is always slower (cold KV cache); subsequent ones in the same/similar context are faster.
- Fallback option: the "Fast Universal" slot (Qwen3-30B-A3B Q2_K), but tests show lower "intelligence" and less RAM headroom; GPT-OSS remains the primary model.
- Do not run heavy tasks simultaneously (SDXL, multiple agentic cron jobs) — there is only one NPU.

**After `switch`, the gateway is temporarily unavailable / Telegram does not respond for 1–2 minutes.**
- Normal: the switch takes 45 s, then the helper restarts the NPU server and the gateway (~1–2 minutes). Wait for `helper /status`: `job.stage=done`, `gateway=200`. Do not switch again.

**The tablet froze/rebooted after a model deployment.**
- Keep `bootloop_guard.py` on hand for risky deployments; a safe config is GPT-OSS-20B or Qwen3-30B-A3B. Check ctx: **minimum 64K**; do not install models with a huge KV cache when RAM is short.
- After a reboot, check `/data/local/tmp/npu-active.conf` (`su -c cat ...`).

**Error `No module named 'nemo_relay'` in gateway.log.**
- A Relay runtime warning, harmless in our build; it does not affect Telegram/tools.

## Telegram

**`ConnectError('All connection attempts failed')`, `ReadError`, `RECORD_LAYER_FAILURE`, `All connection attempts failed`.**
- No access to `api.telegram.org`: check Shadow Link (LinkNET/WARP), `tun0`, `curl ... https://api.telegram.org/` → should be `302`. See [09](09-shadow-link-and-network.md). The gateway will restore polling by itself once the network returns.

**The bot is silent, but polling is "healthy".**
- Check `TELEGRAM_ALLOWED_USERS` (your numeric id), that you are writing to this particular bot, and `gateway.log` — whether `response ready` appears. The model may be busy (Vision/SDXL/another request).

**The bot does not send created files — it pastes their contents as text, invents file names, or only prints the path.**
- The Telegram transport can send any file (`MEDIA:/absolute/path` in the reply or `hermes send -t telegram "MEDIA:/..."`), but GPT-OSS-20B and Qwen3-Coder often ignore the text-only rule: they invent names (`first.txt`), paste contents, or claim "sent" without attaching anything. Therefore a deterministic tool **`telegram_send_file`** is installed — plugin [`scripts/plugin-telegram-send/`](../../scripts/plugin-telegram-send/) (`~/.hermes/plugins/telegram-send/`, enabled in `plugins.enabled` as `telegram-send`): the agent calls it with real absolute paths, the tool itself sends documents via `hermes send`, and returns the actual `{"ok": true/false}`; secrets (`.env`, keys, keystore) are refused.
- `SOUL.md` (example: [`configs/SOUL.example.md`](../../configs/SOUL.example.md)) requires: on "send files", first find exact paths (`ls`), then call `telegram_send_file` (if not in the tool list, discover it via `tool_search`/`tool_describe`) with a `paths` array, and report success only when `ok: true`. After a SOUL/plugin change the existing session caches the old prompt — send the bot **`/new`** and repeat the request.
- Verify: `hermes plugins list | grep telegram-send` → enabled; `hermes tools list --platform telegram | grep telegram_send` → enabled. Manually: `hermes send -t telegram "MEDIA:/data/data/com.termux/files/home/.hermes/tmp/test.txt"` (expect `Sent to telegram home channel`, the file arrives as a document).
- If the tool returns `ok: false`, the reply contains the real reason (file not found, empty, >50 MB Telegram Bot API document limit, network/VPN error). Never send secrets (`.env`, keys, keystore) via the tool or MEDIA. The API server (8642) does not inline non-image `MEDIA:` tags — use Telegram/the tool for files.

**`ModuleNotFoundError: telegram` / `apscheduler` / `aiolimiter` on startup.**
- Telegram dependencies are not installed in the Hermes venv. See [05](05-telegram-bot.md).

**`hermes plugins enable ...` / `hermes` fails on `uv sync` and `psutil @ git+https://github.com/...`: Git executable not found.**
- The environment has no git, which `uv` needs to build psutil. Install `git` (`pkg install git`) or enable user plugins manually: add the key to `plugins.enabled` in `~/.hermes/config.yaml` (e.g. `image_gen/local-sd`) and restart the gateway. The plugin still passes `hermes plugins validate` and loads.

## Vision

**Vision is slow (50–90 s) or the main bot is unavailable during the request.**
- Normal with a heavy main LLM: the proxy stops it, starts the VLM on the NPU, then brings the main model back (~30 s). If the main model is light (7–8B) and `MemAvailable >= 7 GB`, the VLM can be resident and responds faster.

**Vision timeout / connection refused on 8083.**
- Check whether `vision-proxy.py` is running (`ps`, `curl http://127.0.0.1:8083/v1/models`), whether helper 9120 is alive, and the logs `~/.hermes/logs/vision-proxy.log`, `/data/local/tmp/vision-npu.log`. Make sure `auxiliary.vision.base_url = http://127.0.0.1:8083/v1` and `timeout: 900`.

**The VLM does not start on 8084.**
- Check that `~/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf` and `mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` exist, and run `su -c 'sh /data/local/tmp/start-vlm-npu.sh'` manually, then check the log `/data/local/tmp/vision-npu.log`. The Hexagon libraries from `llama-b12977/lib` are required.

## Image Generation

**`ready: false` in `/sd/status`, `image_generate` unavailable.**
- Check that the files exist in `~/.hermes/sd/` (`sd-cli-vkhex`, `sd_turbo.safetensors`, `sdxl_turbo_fp16.safetensors`, `RealESRGAN_x4plus.pth`, `vk/`). Permissions: `sd-cli-vkhex` 755, the rest 644, owner — the Termux user.
- Restart the helper after changes; check `curl http://127.0.0.1:9120/sd/status` and `~/.hermes/logs/npu-helper.log`.

**`vk::Queue::submit: ErrorDeviceLost` / `[E] ... VAE decode`.**
- Always use `--vae-tiling` (the helper already passes it). Do not generate 1024×1024 directly — use HQ (base ≤768 + Real-ESRGAN). Real-ESRGAN tile = 128.

**`sd-cli` does not see Vulkan0 / crashes while loading libvulkan.**
- Check `LD_LIBRARY_PATH=~/.hermes/sd/vk:$PREFIX/lib`, `VK_ICD_FILENAMES`/`VK_DRIVER_FILES` pointing to `~/.hermes/sd/vk/freedreno_icd.json`, and that `library_path` in the JSON points to the real path `.../vk/libvulkan_freedreno.so`. Permissions on `vk/*.so` — 755 (the Android partition may require the x bit).

**SDXL hangs/the model does not come back after generation.**
- The helper stops `llama-server` on 8080 via `adb shell pkill -f 'bin/llama-server'` and brings up `/data/local/tmp/hex-server-generic.sh`. Make sure the device is reachable over ADB locally (`127.0.0.1:5555` or the helper's root method), the file `hex-server-generic.sh` is in place, and `/status` shows `npu_health: true`. Manual NPU restart: `su -c 'sh /data/local/tmp/hex-server-generic.sh'`.

**Error "Real-ESRGAN upscaler (x4plus) not found".**
- Put `RealESRGAN_x4plus.pth` in `~/.hermes/sd/` (not x2/x2plus — they are not supported).

## Browser, Terminal, Agent

**Chromium crashes (`platform_shared_memory_region_posix.cc`, exit -5) during `browser_exec`.**
- `TMPDIR` is missing. Set `TMPDIR=$PREFIX/tmp` in the gateway/helper environment (in our build, the helper and `restart_gateway.py`/autostart set it). Check `browser.executable_path` in `config.yaml`.

**`process_manage: command not found` or similar in the tool log.**
- The agent is trying to call a non-existent wrapper or made a mistake with a command in `terminal`; usually a one-off. Look at the final answer and the `session` logs.

**The `image_generate` tool is not visible in the agent's schema.**
- The `local-sd` plugin is not enabled in `plugins.enabled` or there is no ready SD model (`/sd/status` → `ready: false`). After installing the models, restart the gateway. Check: `hermes plugins list | grep local-sd`, `hermes tools list --platform api_server`.

## Cron

**A job does not fire.**
- The gateway must be running (`hermes cron status` → `Gateway is running`, fresh heartbeat). Check `hermes cron list` (completed one-shot jobs disappear from active ones) and `hermes cron runs <id>`/`executions.db`. Remember the ~1 minute tick.

**An agentic cron job hangs/does extra work.**
- GPT-OSS is slow as an agent; complex wording can lead to dozens of calls. For reminders and notifications, use no-agent cron (`--script ... --no-agent`) or `hermes send -t telegram`.

## Misc

**Nothing came up after a reboot.**
- Check `/data/local/tmp/hermes-boot-service.log`, `~/.hermes/logs/autostart.log`; Termux permissions (battery/autostart), the presence of `/data/adb/service.d/99-hermes-autostart.sh`, `boot-runner.sh`.

**The bot says it cannot read the battery level (Permission denied on `/sys/class/power_supply`).**
- From Termux without root, reading `/sys/class/power_supply` is indeed denied, but the tablet has root: the right command is `su -c 'dumpsys battery'` (fields `level`, `status` 2=charging/3=discharging/4=not charging/5=full, `temperature` in tenths of °C); cooling mode — `su -c 'settings get system fan_state_of_mode'` (0 fast, 1 balanced). This is now in the "Device status" rule in `SOUL.md` (needs `/new`) and in the morning digest `morning_digest.sh` (since 2026-12-21): line "Батарея: …% (charging), 31.2 °C; зарядка: да/нет" and "Охлаждение: …".

**Out of memory (OOM).**
- Look at `MemAvailable` in `/status`; do not run SDXL+Vision+heavy agentic tasks at the same time; if needed, switch to a lighter model (Qwen3-30B uses less RAM, 7–8B is even lighter). 12 GB of swap helps, but it is slow.

**Need to roll back a model/slot.**
- `python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"` (or another slot). As a last resort, manually edit `SOURCE` in `~/.hermes/npu-active.conf` and restart the helper/NPU server.

## Bot behavior fixes (2026-12-26)

**The bot "does not understand", calls `process_manage poll`, and replies "Understood." to system notifications.**
- Cause: the model passed `terminal.timeout=2000`; Hermes (600 s cap) promoted the command to a background process with `notify_on_complete`, then the model polled it and replied to `[IMPORTANT: Background process ...]` / `[INTERNAL NOTIFICATION ...]` messages. Fixed: `TERMINAL_MAX_FOREGROUND_TIMEOUT=2400` in `autostart.sh`/`npu-helper.py`/`restart_gateway.py` plus `SOUL.md` rules (omit timeout; do not answer system notifications; use `ls -1` instead of `ls -alh`). Verified after `/new`: `terminal ls -1` without timeout, reply in 25.9 s (2 API calls), no background and no extra messages. Send `/new` after SOUL edits.
- Note: `GGML_HEXAGON_POWER_MODE=performance` is obsolete in b13721 (unknown -> burst); the launcher now sets `burst` explicitly, KV `-ctk f16 -ctv q8_0`, `ngram-mod` 16/24/64, official prebuilt b13721 — see [03](03-models-and-npu-helper.md#engine-acceleration-2026-12-26).

**Bot says "file not found" / sends the wrong file (e.g. `install.log`).**
- `telegram_send_file` now returns `similar_files` (up to 6 similar names in the same folder) and `hint` when a path is missing; `SOUL.md` tells the model to send the closest real matches and state exact names. Example: there is no `install.log` in `~/`, but `hermes-install.log`, `chromium-install.log`, `hermes-install2.log` exist.
- Files from `/storage/emulated/0` must first be copied into Termux home (`su -c 'cat /storage/emulated/0/...' > ~/file`), then sent with `telegram_send_file`. Secrets are still refused.

**`/sdcard` / `/storage/emulated/0`: Permission denied from the bot terminal.**
- The Termux user has no storage permission (no `~/storage`). Use root: `su -c 'ls -la /storage/emulated/0/'` (trailing slash lists directory contents; plain `ls /sdcard` shows only the symlink).
