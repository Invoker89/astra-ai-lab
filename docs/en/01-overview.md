# 01. Overview and Requirements

## What this is

A fully local AI lab on an Android tablet: models never go to the cloud (except the Telegram bot, which receives messages via the Telegram Bot API and contacts `api.telegram.org`). Everything else — LLM, Vision, image generation, agent tools, cron — runs on the tablet itself.

Components:

| Layer | Component | Where | Port |
|---|---|---|---|
| LLM engine | `llama.cpp` b13721 (Snapdragon build, Hexagon HTP) | `/data/local/tmp/llama-b13721` | 8080 |
| Model management | `npu-helper.py` (Termux, Python) | `~/.hermes/scripts/` | 9120 |
| Agent | Hermes Agent v0.23.6 canary (Termux, venv Python 3.14) | `$PREFIX/lib/hermes-agent` | 8642 (API), 9119 (dashboard) |
| Bot | Hermes Telegram platform (`python-telegram-bot`) | inside Hermes | — |
| Scheduler | Hermes cron scheduler (inside the gateway) | `~/.hermes/cron/` | — |
| Vision | Qwen3-VL-2B-Instruct (GGUF Q4_K_M + mmproj Q8) on NPU + proxy | `~/.hermes/vision/` | 8084 / 8083 |
| Images | stable-diffusion.cpp `sd-cli-vkhex` (Vulkan turnip + Hexagon), SD-Turbo/SDXL-Turbo, Real-ESRGAN ×4 | `~/.hermes/sd/`, `/data/local/tmp/sd-hex/` | via helper 9120 (`/sd/*`) |
| Networking for Telegram | Shadow Link (LinkNET/WARP) | Android app | VPN |

## Requirements

**Tablet:**
- Android 16 (SDK 36), arm64-v8a; verified on nubia NP05J / RedMagic Astra (Snapdragon 8 Elite, Adreno 830, Hexagon HTP v79).
- 24 GB RAM (the configuration has "Extended RAM" enabled, +12 GB swap). With 12–16 GB, a 20B/30B model with a 64K ctx may not fit.
- Root (Magisk 31.1) — required for the NPU engine from `/data/local/tmp`, reading models from Termux via root paths, and autostart via `service.d`.
- Termux from F-Droid/GitHub (not from the Play Store).
- Free space: ~25–40 GB for models (LLM ~30+ GB, Vision ~1.6 GB, images ~12.5 GB with both models).
- For Telegram: access to `api.telegram.org`. On our network direct access is blocked by the ISP — Shadow Link in LinkNET/WARP mode is required (see [09-shadow-link-and-network.md](09-shadow-link-and-network.md)).

**PC (Windows/Linux/macOS) — recommended:**
- `adb` (Android platform-tools) for port forwarding, installing helper scripts, monitoring, and backups.
- Python 3.10+ for auxiliary scripts (`watch_tunnel.py`, `bootloop_guard.py`, `restart_gateway.py`, etc.).

## What is downloaded externally (not included in the repository)

- Hermes Agent — NousResearch APT repository (`hermes-install.sh`).
- `llama.cpp` b13721 Snapdragon build (GitHub release, ~77 MB archive).
- GGUF models (HuggingFace): GPT-OSS-20B MXFP4, Qwen3-30B-A3B-Instruct-2507 Q2_K, Qwen3-Coder-30B-A3B abliterated Q2_K, WhiteRabbitNeo/Cyber 9B Q4, Qwen3-14B abliterated Q4, Hermes-4-14B Q4, DeepSeek-Coder-V2-Lite Q2_K, Qwen2.5-0.5B smoke — see [03](03-models-and-npu-helper.md).
- Qwen3-VL-2B-Instruct Q4_K_M + mmproj Q8_0 (Vision) — see [07](07-vision.md).
- `stable-diffusion.cpp` (build `sd-cli-vkhex`), turnip libraries (Mesa), SD-Turbo (`sd_turbo.safetensors`, 5.21 GB), SDXL-Turbo (`sd_xl_turbo_1.0_fp16.safetensors`, 6.94 GB), Real-ESRGAN x4plus (67 MB) — see [08](08-image-generation.md).
- Shadow Link APK — the author's private repository; the public instructions assume any solution that provides access to `api.telegram.org` (see [09](09-shadow-link-and-network.md)).

## Security and privacy

- **Never commit:** `~/.hermes/.env`, the real `~/.hermes/config.yaml` (`dashboard` stores generated secrets), `api_server_key.txt`, `release.keystore`, tokens, `exit_region.json` (the device's file is not critical, but it is better not to publish personal IDs).
- In the repository all secrets are replaced with placeholders (`configs/env.example`).
- `.env` in Termux must have permissions `600`: `chmod 600 ~/.hermes/.env`.
- If the Telegram bot token leaks — use `/revoke` in @BotFather and update `.env`.
- In the local lab `approvals.mode: "off"` — the agent executes tools without confirmations; use this only on your own device and with an allowed list of Telegram users.
- Shadow Link: APK signing keys are stored in GitHub Actions Secrets, not in the repository; do not publish the keystore/passwords.

## Limitations verified in practice

- GPT-OSS-20B in the agent responds slowly: a single Telegram reply may take 80–210 s; an agent cron task — ~100 s; creating a reminder by the agent "from scratch" — 314 s and 18 calls (do not do it that way, use no-agent cron).
- 14B abliterated (`huihui-ai_Qwen3-14B-abliterated-Q4_K_M.gguf`) is poor at calling tools: it repeats `[OUT-OF-BAND USER MESSAGE ...]` and prints raw JSON `{"tool":"web_search",...}`. Do not assign it to Telegram/the agent.
- A Vision request with GPT-OSS-20B active takes ~58 s (of which ~30 s is restoring the main model after the NPU swap); at the time of the request the main LLM is unavailable.
- Direct SDXL/SD-Turbo generation at 1024×1024 on Vulkan turnip is unstable (`device lost`); the stable path is 512–768 and Real-ESRGAN ×4 + resize (helper HQ mode).
- Qwen-Image 2.1 on Adreno 830/turnip is too heavy — we do not use it.

## Where to go next

- Initial tablet setup: [02-tablet-and-termux.md](02-tablet-and-termux.md)
- Models and helper: [03-models-and-npu-helper.md](03-models-and-npu-helper.md)
- Hermes: [04-hermes-agent.md](04-hermes-agent.md)
