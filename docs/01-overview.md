# 01. Обзор и требования

## Что это

Полностью локальная AI-лаборатория на Android-планшете: модели не уходят в облако (кроме Telegram-бота, который принимает сообщения через Telegram Bot API и обращается к `api.telegram.org`). Всё остальное — LLM, Vision, генерация картинок, агентские инструменты, cron — работает на самом планшете.

Компоненты:

| Слой | Компонент | Где | Порт |
|---|---|---|---|
| LLM-движок | `llama.cpp` b12977 (Snapdragon build, Hexagon HTP) | `/data/local/tmp/llama-b12977` | 8080 |
| Управление моделями | `npu-helper.py` (Termux, Python) | `~/.hermes/scripts/` | 9120 |
| Агент | Hermes Agent v0.23.6 canary (Termux, venv Python 3.14) | `$PREFIX/lib/hermes-agent` | 8642 (API), 9119 (dashboard) |
| Бот | Hermes Telegram platform (`python-telegram-bot`) | внутри Hermes | — |
| Планировщик | Hermes cron scheduler (внутри gateway) | `~/.hermes/cron/` | — |
| Vision | Qwen3-VL-2B-Instruct (GGUF Q4_K_M + mmproj Q8) на NPU + прокси | `~/.hermes/vision/` | 8084 / 8083 |
| Картинки | stable-diffusion.cpp `sd-cli-vkhex` (Vulkan turnip + Hexagon), SD-Turbo/SDXL-Turbo, Real-ESRGAN ×4 | `~/.hermes/sd/`, `/data/local/tmp/sd-hex/` | через helper 9120 (`/sd/*`) |
| Сеть для Telegram | Shadow Link (LinkNET/WARP) | Android-приложение | VPN |

## Требования

**Планшет:**
- Android 16 (SDK 36), arm64-v8a; проверено на nubia NP05J / RedMagic Astra (Snapdragon 8 Elite, Adreno 830, Hexagon HTP v79).
- RAM 24 ГБ (в конфигурации включено «Расширенное ОЗУ» +12 ГБ swap). На 12–16 ГБ модель 20B/30B с ctx 64K может не поместиться.
- Root (Magisk 31.1) — нужен для NPU-движка из `/data/local/tmp`, чтения моделей из Termux по root-путям и автозапуска через `service.d`.
- Termux из F-Droid/GitHub (не из Play Store).
- Свободное место: ~25–40 ГБ на модели (LLM ~30+ ГБ, Vision ~1.6 ГБ, картинки ~12.5 ГБ с обеими моделями).
- Для Telegram: доступ к `api.telegram.org`. В нашей сети прямой доступ заблокирован провайдером — нужен Shadow Link в режиме LinkNET/WARP (см. [09-shadow-link-and-network.md](09-shadow-link-and-network.md)).

**ПК (Windows/Linux/macOS) — желательно:**
- `adb` (Android platform-tools) для проброса портов, установки helper-скриптов, мониторинга и бэкапов.
- Python 3.10+ для вспомогательных скриптов (`watch_tunnel.py`, `bootloop_guard.py`, `restart_gateway.py` и т.д.).

## Что скачивается извне (не входит в репозиторий)

- Hermes Agent — APT-репозиторий NousResearch (`hermes-install.sh`).
- `llama.cpp` b12977 Snapdragon-сборка (GitHub release, ~72 МБ архив).
- GGUF-модели (HuggingFace): GPT-OSS-20B MXFP4, Qwen3-30B-A3B-Instruct-2507 Q2_K, Qwen3-Coder-30B-A3B abliterated Q2_K, WhiteRabbitNeo/Cyber 9B Q4, Qwen3-14B abliterated Q4, Hermes-4-14B Q4, DeepSeek-Coder-V2-Lite Q2_K, Qwen2.5-0.5B smoke — см. [03](03-models-and-npu-helper.md).
- Qwen3-VL-2B-Instruct Q4_K_M + mmproj Q8_0 (Vision) — см. [07](07-vision.md).
- `stable-diffusion.cpp` (сборка `sd-cli-vkhex`), turnip-библиотеки (Mesa), SD-Turbo (`sd_turbo.safetensors`, 5.21 ГБ), SDXL-Turbo (`sd_xl_turbo_1.0_fp16.safetensors`, 6.94 ГБ), Real-ESRGAN x4plus (67 МБ) — см. [08](08-image-generation.md).
- Shadow Link APK — приватный репозиторий автора; публичная инструкция предполагает любое решение, дающее доступ к `api.telegram.org` (см. [09](09-shadow-link-and-network.md)).

## Безопасность и приватность

- **Никогда не коммитьте:** `~/.hermes/.env`, реальный `~/.hermes/config.yaml` (в `dashboard` хранятся сгенерированные секреты), `api_server_key.txt`, `release.keystore`, токены, `exit_region.json` устройства не критичен, но лучше не публиковать личные ID.
- В репозитории все секреты заменены плейсхолдерами (`configs/env.example`).
- `.env` в Termux должен иметь права `600`: `chmod 600 ~/.hermes/.env`.
- При утечке токена Telegram-бота — `/revoke` в @BotFather и обновить `.env`.
- В локальной лаборатории `approvals.mode: "off"` — агент выполняет инструменты без подтверждений; используйте только на своём устройстве и с разрешённым списком Telegram-пользователей.
- Shadow Link: ключи подписи APK хранятся в GitHub Actions Secrets, а не в репозитории; не публикуйте keystore/пароли.

## Ограничения, проверенные на практике

- GPT-OSS-20B на агенте отвечает медленно: один Telegram-ответ может занимать 80–210 с; агентская cron-задача — ~100 с; создание напоминания агентом «с нуля» — 314 с и 18 вызовов (не делайте так, используйте no-agent cron).
- 14B abliterated (`huihui-ai_Qwen3-14B-abliterated-Q4_K_M.gguf`) плохо вызывает инструменты: повторяет `[OUT-OF-BAND USER MESSAGE ...]`, печатает сырой JSON `{"tool":"web_search",...}`. Не ставьте её на Telegram/агента.
- Vision-запрос при активной GPT-OSS-20B занимает ~58 с (из них ~30 с — возврат основной модели после свопа NPU); в момент запроса основной LLM недоступна.
- Прямая генерация SDXL/SD-Turbo 1024×1024 на Vulkan turnip нестабильна (`device lost`); стабильный путь — 512–768 и Real-ESRGAN ×4 + ресайз (HQ-режим helper).
- Qwen-Image 2.1 на Adreno 830/turnip слишком тяжёлая — не используем.

## Куда идти дальше

- Первичная настройка планшета: [02-tablet-and-termux.md](02-tablet-and-termux.md)
- Модели и helper: [03-models-and-npu-helper.md](03-models-and-npu-helper.md)
- Hermes: [04-hermes-agent.md](04-hermes-agent.md)
