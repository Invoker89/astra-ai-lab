# Astra AI Lab

🌐 [Русский](README.md) | **English** | [हिन्दी](README.hi.md)

**Version: v1.0.10** (2026-12-26) · [Changelog](CHANGELOG.md)

Local AI lab on an Android tablet: **Termux + Hermes Agent + local LLMs on Hexagon NPU + Telegram bot + Vision + image generation + cron/notifications**.

The project is built from a working configuration on a **RedMagic Astra tablet (nubia NP05J, Snapdragon 8 Elite, Adreno 830, Android 16)** with root (Magisk) and the **Shadow Link** app to bypass the ISP block on the Telegram Bot API.

> ⚠️ **No secrets.** The repository contains no tokens, passwords, signing keys, personal IDs, or model weights. All sensitive values live only in `~/.hermes/.env`, `config.yaml` (dashboard section), and outside git. Before publishing your own config, check it for secrets.

## What the lab can do

- **Hermes Agent** (NousResearch, v0.23.6 canary) in Termux: an agent with tools (`terminal`, `file`, `browser`, `web`, `code_execution`, `cronjob`, `vision`, `image_gen`, `tts`, `delegation`, etc.), an API server on `127.0.0.1:8642`, and a dashboard on `127.0.0.1:9119`. Only local skills are loaded into the prompt (20 cybersecurity skills, `model-control`, `fetch-page-title`); 44 unused bundled skills are disabled via `hermes skills opt-out --remove --yes` to save tokens.
- **Local LLMs on Hexagon NPU** via `llama.cpp` (build b13721, HTP0:0–3): 8 GGUF models, slots ("Smart Universal" GPT-OSS-20B MXFP4, "Fast Universal" Qwen3-30B-A3B, "Mega Coder", "Cybersecurity", "Universal 14B", "Agent Reserve", "Fast Reserve", "Test 0.5B"), 64K context, switching and tool profiles via `npu-helper.py`.
- **Telegram bot** (`@BotFather`): direct messages only to allowed users, long polling via `api.telegram.org` (traffic goes through Shadow Link LinkNET/WARP because direct access is blocked by the ISP). Sends created files as attachments via the `telegram_send_file` tool (plugin `scripts/plugin-telegram-send/`, enabled as `telegram-send`): the agent passes real absolute paths, the tool sends the documents itself and returns the actual delivery status; secrets (`.env`, keys, keystore) are refused.
- **Cron, monitoring, and notifications**: a scheduler inside the gateway — `health-watchdog` every 15 min, morning digest at 09:00 (model/RAM/SD/gallery/Vision/Telegram/VPN, battery/charge/temperature and cooling mode, USD/EUR→RUB rates, optional weather, backup freshness), auto-backup at 09:05 (no secrets), `vpn-keeper` every 5 min (checks `tun0` + Telegram API and reconnects Shadow Link on failure), `resource-watchdog` every 5 min (battery/skin/SoC temperature, charge, free RAM and active model — alert on overheating/low memory/low battery, repeat at most once per hour, recovery notice; at ≥40 °C it switches the system "Cooling fan" app `cn.nubia.fan` to "Fast cooling" and returns to "Balanced heat dissipation" after cooling down); delivery to Telegram (including no-agent scripts and reminders).
- **Vision**: Qwen3-VL-2B on Hexagon NPU (port 8084) + smart `vision-proxy.py` (port 8083) with on-demand swapping of the main LLM.
- **Image generation**: SD-Turbo / SDXL-Turbo on the Adreno GPU (Vulkan turnip) + Real-ESRGAN ×4 upscale (HQ), helper API `/sd/*`, and Hermes plugin `image_gen/local-sd` (tool `image_generate`).
- **Shadow Link 3.7.16** (separate Android app, versionCode 107): LinkNET/DPI bypass, adaptive AUTO, network profiles with in-tunnel switching, stealth preset, DPI traffic log, diagnostic log. **Security:** ADB TCP 5555 on the tablet is blocked by `iptables`/`ip6tables` on every non-loopback interface (installed by `autostart.sh`); the helper keeps using `127.0.0.1:5555`.

## Architecture and ports

```
┌──────────────────────────── Планшет (Android 16, Termux) ────────────────────────────┐
│                                                                                      │
│  Hermes Gateway ── 127.0.0.1:8642 (OpenAI-совместимый API + Telegram + cron)          │
│    │  │  │                                                                           │
│    │  │  └─ image_generate → плагин local-sd ─┐                                      │
│    │  └──── vision_analyze → vision-proxy 127.0.0.1:8083                              │
│    │                              │                                                  │
│    │                              ├─ VLM Qwen3-VL-2B на NPU: 127.0.0.1:8084          │
│    │                              └─ npu-helper 127.0.0.1:9120 (/vision/acquire|release)│
│    └──── chat/completions → llama-server на NPU: 127.0.0.1:8080 (активная GGUF)      │
│                                                                                      │
│  npu-helper.py: 127.0.0.1:9120  (/status, /deploy, /labels, /hf/*, /sd/*, /vision/*)  │
│  vision-proxy.py: 127.0.0.1:8083                                                     │
│  dashboard: 127.0.0.1:9119                                                           │
│  Shadow Link (VPN/LinkNET) → выход в интернет → api.telegram.org                     │
└──────────────────────────────────────────────────────────────────────────────────────┘
                    ▲ adb (USB)                         ▲ adb forward с ПК
                    │                                   │ 19120→9120, 18080→8080,
               ПК (Windows): скрипты, мониторинг, бэкапы 18642→8642, 18083→8083
```

| Port (on the tablet) | Service |
|---|---|
| 8080 | `llama-server` — active LLM on Hexagon NPU (OpenAI `/v1`) |
| 8084 | `llama-server` — Qwen3-VL-2B VLM on NPU (started on demand) |
| 8083 | `vision-proxy.py` — Vision proxy with automatic model swapping |
| 8642 | Hermes API server (OpenAI-compatible, key from `.env`/`api_server_key.txt`) |
| 9119 | Hermes dashboard (local) |
| 9120 | `npu-helper.py` — model management, HF downloads, images, Vision swap |
| 5555 | `adbd` — loopback only (`127.0.0.1`); inbound connections from other interfaces are dropped by `iptables`/`ip6tables` |

## Documentation

1. [Overview and requirements](docs/en/01-overview.md)
2. [Tablet, root, Termux, autostart](docs/en/02-tablet-and-termux.md)
3. [GGUF models, NPU engine, and npu-helper](docs/en/03-models-and-npu-helper.md)
4. [Installing and configuring Hermes Agent](docs/en/04-hermes-agent.md)
5. [Telegram bot: setup from scratch](docs/en/05-telegram-bot.md)
6. [Cron, reminders, and notifications](docs/en/06-cron-and-notifications.md)
7. [Vision: Qwen3-VL-2B on NPU + proxy swap](docs/en/07-vision.md)
8. [Image generation: SD-Turbo / SDXL + Real-ESRGAN](docs/en/08-image-generation.md)
9. [Shadow Link and networking for Telegram](docs/en/09-shadow-link-and-network.md)
10. [Monitoring, diagnostics, and backup](docs/en/10-monitoring-and-backup.md)
11. [Troubleshooting / common issues](docs/en/11-troubleshooting.md)
12. [Script usage order and runbook](docs/en/12-scripts-runbook.md)

## Scripts and example configs

- [`configs/config.example.yaml`](configs/config.example.yaml) — sanitized `~/.hermes/config.yaml`.
- [`configs/env.example`](configs/env.example) — template for `~/.hermes/.env`.
- [`configs/npu-active.example.conf`](configs/npu-active.example.conf) — example of `/data/local/tmp/npu-active.conf`.
- [`scripts/npu-helper.py`](scripts/npu-helper.py) — helper for managing models/NPU/Vision/images (port 9120).
- [`scripts/vision-proxy.py`](scripts/vision-proxy.py) — Vision proxy on 8083.
- [`scripts/start-vlm-npu.sh`](scripts/start-vlm-npu.sh), [`scripts/stop-vlm-npu.sh`](scripts/stop-vlm-npu.sh) — start/stop the VLM on Hexagon NPU.
- [`scripts/hex-server-generic.sh`](scripts/hex-server-generic.sh) — launcher for `llama-server` on NPU based on `npu-active.conf`.
- [`scripts/model-control/`](scripts/model-control/) — the `model-control` agent skill (`model_control.py` + `SKILL.md`): slots, status, switching with a 45-second delay.
- [`scripts/plugin-local-sd/`](scripts/plugin-local-sd/) — Hermes plugin `image_gen/local-sd` (local images via helper 9120).
- [`scripts/hermes-install.sh`](scripts/hermes-install.sh) — installs Hermes Agent from the NousResearch APT repository (Termux canary).
- [`scripts/99-hermes-autostart.sh`](scripts/99-hermes-autostart.sh) — Termux autostart after boot (Magisk `service.d`).
- [`scripts/boot-runner.example.sh`](scripts/boot-runner.example.sh) — example `~/.hermes/boot-runner.sh`: starts the NPU server, helper, vision-proxy and gateway after boot.
- [`scripts/restart_gateway.py`](scripts/restart_gateway.py) — clean restart of the Hermes gateway with a health wait.
- [`scripts/watch_tunnel.py`](scripts/watch_tunnel.py) — background tunnel/gateway monitor running on the PC (collects diagnostics on failure; `WATCH_HOURS=0` runs forever, example launcher [`scripts/extra/run_watch_tunnel.example.cmd`](scripts/extra/run_watch_tunnel.example.cmd), Task Scheduler task `AstraAILabTunnelWatch`).
- [`scripts/bootloop_guard.py`](scripts/bootloop_guard.py) — boot-loop safeguard for risky model changes (restores the safe `npu-active.conf`).
- [`scripts/extra/healthcheck.py`](scripts/extra/healthcheck.py) — one-command healthcheck: on the tablet (`python healthcheck.py`) or from a PC (`--pc`, after `adb forward`).
- [`scripts/extra/vpn_keeper.sh`](scripts/extra/vpn_keeper.sh) — VPN keeper for the no-agent cron `vpn-keeper` (`*/5 * * * *`).
- [`scripts/extra/resource_watchdog.sh`](scripts/extra/resource_watchdog.sh) — temperature (battery/skin/SoC), charge and free RAM monitor under load (no-agent cron `resource-watchdog`, `*/5 * * * *`).
- [`scripts/plugin-telegram-send/`](scripts/plugin-telegram-send/) — Hermes plugin `telegram-send`: the `telegram_send_file` tool for deterministic Telegram attachment delivery (path checks, 50 MB limit, secrets refused, real delivery status).
- [`CHANGELOG.md`](CHANGELOG.md) — version history; [`scripts/extra/`](scripts/extra/) — auxiliary scripts (`chat_api.py`, `run-job.sh`, `pack-vk.sh`, `test_vision_tool.py`, `test_image_tool.py`, `check_docs.py`, etc.).

## Quick start (short version)

1. Prepare the tablet: root (Magisk), Termux (not from the Play Store), packages, disabling OTA, battery permissions. → [docs/02](docs/en/02-tablet-and-termux.md)
2. Install Hermes Agent in Termux and run `hermes gateway run`. → [docs/04](docs/en/04-hermes-agent.md)
3. Deploy the `llama.cpp` NPU engine and helper 9120, and download the GGUF models. → [docs/03](docs/en/03-models-and-npu-helper.md)
4. Set up the Telegram bot (BotFather, `.env`, dependencies, networking through Shadow Link). → [docs/05](docs/en/05-telegram-bot.md), [docs/09](docs/en/09-shadow-link-and-network.md)
5. Connect Vision and/or image generation. → [docs/07](docs/en/07-vision.md), [docs/08](docs/en/08-image-generation.md)
6. Set up cron/reminders and backup. → [docs/06](docs/en/06-cron-and-notifications.md), [docs/10](docs/en/10-monitoring-and-backup.md)
7. Check everything with one command: `python scripts/extra/healthcheck.py` (on the tablet in Termux) or `python scripts/extra/healthcheck.py --pc` (on a PC after `adb forward`).

## Status and limitations

- These instructions describe a configuration verified on a **RedMagic Astra (NP05J), Android 16, firmware 11.0.8MR1, Magisk 31.1** (OTA updates are intentionally disabled).
- The NPU part targets **Hexagon HTP v79 (Snapdragon 8 Elite)** and `llama.cpp` build b13721 (b12977 kept for fallback/VLM); on other SoCs the NPU paths/`libggml-htp-v79.so` may not work (CPU/GPU would remain, but this has not been tested).
- Image generation is verified on the Adreno 830 via **Vulkan turnip**; direct 1024×1024 is unstable (use ≤768 and Real-ESRGAN upscaling).
- Vision on the 2B model answers simple questions about an image; with a heavy main LLM (GPT-OSS-20B/Qwen3-30B), the main model is stopped for the duration of a Vision request and then restored.
- The Telegram bot works via long polling; a GPT-OSS-20B reply in the agent may take 1.5–4 minutes (the model is slow in the agent, but "smarter" and more stable than 14B abliterated). Disabling bundled skills and pruning test sessions reduce the system prompt (see `hermes prompt-size --platform telegram`) but do not change the model's own speed. Since 2026-12-20, `agent.reasoning_effort: low` and `GGML_HEXAGON_POWER_MODE=burst` are enabled: a warm "ок" reply takes 2.0 s and the tool-call test 5.7 s (baseline 33 and 75.7 s), but the first request after a gateway/llama-server restart takes ~25 s (cold prefill of 8853 tokens), and complex multi-step tasks may still take minutes. Details and rollback — [docs/11](docs/en/11-troubleshooting.md).
- **Do not use "Universal 14B" (huihui-ai Qwen3-14B-abliterated) for the agent/Telegram** — the model is poor at calling tools. For simple chat only.
- **Backups without secrets:** the daily Hermes auto-backup intentionally excludes `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`; keep them separately (password manager or encrypted archive). Old archives that contained secrets were deleted.
- **Telegram while the VPN is down:** while `tun0`/VPN is unavailable the tablet cannot deliver messages to Telegram — the outage is logged in `vpn_keeper.log` and the PC monitor log `watch_tunnel.py`, and the recovery notice arrives once the tunnel is back. The persistent PC monitor requires the PC to be on and the tablet connected via ADB.
- **Line endings:** shell scripts in the repo and on the tablet must stay LF (`.gitattributes`; `install_termux_files.sh` strips CR on copy); a CRLF copy in `~/.hermes/scripts/` breaks cron with `$'\r': команда не найдена`.
- **Network:** Telegram Bot API is reachable only through Shadow Link LinkNET/WARP (direct access is blocked by the ISP); ADB TCP 5555 listens for loopback only, inbound connections from other interfaces are dropped by `iptables`/`ip6tables`.

## Examples

| Fox in autumn leaves (SD-Turbo HQ 1024×768, Telegram) | Cabin in a winter forest (SD-Turbo HQ 1024×1024) |
|---|---|
| ![Fox in autumn leaves](docs/examples/fox-autumn.jpg) | ![Cabin in a winter forest](docs/examples/cabin-hq.jpg) |

## License

MIT (see [LICENSE](LICENSE)). Third-party components (Hermes Agent, llama.cpp, stable-diffusion.cpp, Qwen3-VL, SD-Turbo, SDXL-Turbo, Real-ESRGAN, Shadow Link, etc.) are distributed under their own licenses; model weights are not included in the repository.
