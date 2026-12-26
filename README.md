# Astra AI Lab

🌐 **Русский** | [English](README.en.md) | [हिन्दी](README.hi.md)

**Версия: v1.0.10** (26.12.2026) · [История изменений](CHANGELOG.md)

Локальная AI-лаборатория на Android-планшете: **Termux + Hermes Agent + локальные LLM на Hexagon NPU + Telegram-бот + Vision + генерация изображений + cron/уведомления**.

Проект собран по рабочей конфигурации на планшете **RedMagic Astra (nubia NP05J, Snapdragon 8 Elite, Adreno 830, Android 16)** с root (Magisk) и приложением **Shadow Link** для обхода блокировки Telegram Bot API у интернет-провайдера.

> ⚠️ **Без секретов.** В репозитории нет токенов, паролей, ключей подписи, личных ID и весов моделей. Все чувствительные значения — только в `~/.hermes/.env`, `config.yaml` (секция dashboard) и вне git. Перед публикацией собственного конфига проверяйте его на секреты.

## Что умеет лаборатория

- **Hermes Agent** (NousResearch, v0.23.6 canary) в Termux: агент с инструментами (`terminal`, `file`, `browser`, `web`, `code_execution`, `cronjob`, `vision`, `image_gen`, `tts`, `delegation` и др.), API-сервер на `127.0.0.1:8642`, дашборд на `127.0.0.1:9119`. В промпт загружаются только локальные скиллы (20 cybersecurity, `model-control`, `fetch-page-title`); 44 неиспользуемых bundled-скилла отключены через `hermes skills opt-out --remove --yes` для экономии токенов.
- **Локальные LLM на Hexagon NPU** через `llama.cpp` (сборка b13721, HTP0:0–3): 8 GGUF-моделей, слоты («Умный универсал» GPT-OSS-20B MXFP4, «Быстрый универсал» Qwen3-30B-A3B, «Мега кодер», «Кибербез», «Универсал 14B», «Агент-резерв», «Быстрый резерв», «Тест 0.5B»), контекст 64K, переключение и профили инструментов через `npu-helper.py`.
- **Telegram-бот** (`@BotFather`): личные сообщения только разрешённым пользователям, long polling через `api.telegram.org` (трафик идёт через Shadow Link LinkNET/WARP, т.к. прямой доступ заблокирован провайдером). Присылает созданные файлы вложениями через инструмент `telegram_send_file` (плагин `scripts/plugin-telegram-send/`, включён как `telegram-send`): агент передаёт реальные абсолютные пути, инструмент сам отправляет документы и возвращает фактический результат; секреты (`.env`, ключи, keystore) отклоняются.
- **Cron, мониторинг и уведомления**: планировщик внутри gateway — `health-watchdog` каждые 15 мин, утренний дайджест в 09:00 (модель/RAM/SD/галерея/Vision/Telegram/VPN, батарея/заряд/температура и режим охлаждения, курсы USD/EUR→RUB, погода по желанию, свежесть бэкапа), автобэкап в 09:05 (без секретов), `vpn-keeper` каждые 5 мин (проверяет `tun0` + Telegram API и переподключает Shadow Link при обрыве), `resource-watchdog` каждые 5 мин (температура батареи/корпуса/SoC, заряд, свободная RAM и активная модель — алерт при перегреве/низкой памяти/разряде, повтор не чаще раза в час, уведомление о восстановлении; при температуре ≥40 °C переключает системный «Охлаждающий вентилятор» `cn.nubia.fan` в режим «Быстрое охлаждение», а после остывания возвращает «Сбалансированное рассеяние тепла»); доставка в Telegram (в т.ч. no-agent скрипты и напоминания).
- **Vision**: Qwen3-VL-2B на Hexagon NPU (порт 8084) + умный `vision-proxy.py` (порт 8083) с on-demand свопом основной LLM.
- **Генерация изображений**: SD-Turbo / SDXL-Turbo на Adreno GPU (Vulkan turnip) + Real-ESRGAN ×4 апскейл (HQ), helper API `/sd/*` и плагин Hermes `image_gen/local-sd` (инструмент `image_generate`).
- **Shadow Link 3.7.16** (отдельное Android-приложение, versionCode 107): LinkNET/DPI-обход, адаптивный AUTO, профили сети и переключение в туннеле, stealth-пресет, журнал трафика DPI, диагностический журнал. **Безопасность:** ADB TCP 5555 на планшете закрыт правилами `iptables`/`ip6tables` для всех интерфейсов, кроме loopback (ставит `autostart.sh`); helper продолжает работать через `127.0.0.1:5555`.

## Архитектура и порты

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

| Порт (на планшете) | Сервис |
|---|---|
| 8080 | `llama-server` — активная LLM на Hexagon NPU (OpenAI `/v1`) |
| 8084 | `llama-server` — VLM Qwen3-VL-2B на NPU (запускается по требованию) |
| 8083 | `vision-proxy.py` — прокси Vision с автоматическим свопом моделей |
| 8642 | Hermes API-сервер (OpenAI-совместимый, ключ из `.env`/`api_server_key.txt`) |
| 9119 | Hermes dashboard (локально) |
| 9120 | `npu-helper.py` — управление моделями, HF-загрузки, картинки, Vision-своп |
| 5555 | `adbd` — только loopback (`127.0.0.1`); входящие подключения с других интерфейсов отбрасываются `iptables`/`ip6tables` |

## Документация

1. [Обзор и требования](docs/01-overview.md)
2. [Планшет, root, Termux, автозапуск](docs/02-tablet-and-termux.md)
3. [Модели GGUF, NPU-движок и npu-helper](docs/03-models-and-npu-helper.md)
4. [Установка и настройка Hermes Agent](docs/04-hermes-agent.md)
5. [Telegram-бот: настройка с нуля](docs/05-telegram-bot.md)
6. [Cron, напоминания и уведомления](docs/06-cron-and-notifications.md)
7. [Vision: Qwen3-VL-2B на NPU + прокси-своп](docs/07-vision.md)
8. [Генерация изображений: SD-Turbo / SDXL + Real-ESRGAN](docs/08-image-generation.md)
9. [Shadow Link и сеть для Telegram](docs/09-shadow-link-and-network.md)
10. [Мониторинг, диагностика и бэкап](docs/10-monitoring-and-backup.md)
11. [Troubleshooting / частые проблемы](docs/11-troubleshooting.md)
12. [Порядок установки и запуска скриптов (runbook)](docs/12-scripts-runbook.md)

## Скрипты и примеры конфигов

- [`configs/config.example.yaml`](configs/config.example.yaml) — санитизированный `~/.hermes/config.yaml`.
- [`configs/env.example`](configs/env.example) — шаблон `~/.hermes/.env`.
- [`configs/npu-active.example.conf`](configs/npu-active.example.conf) — пример `/data/local/tmp/npu-active.conf`.
- [`scripts/npu-helper.py`](scripts/npu-helper.py) — helper управления моделями/NPU/Vision/картинками (порт 9120).
- [`scripts/vision-proxy.py`](scripts/vision-proxy.py) — прокси Vision на 8083.
- [`scripts/start-vlm-npu.sh`](scripts/start-vlm-npu.sh), [`scripts/stop-vlm-npu.sh`](scripts/stop-vlm-npu.sh) — запуск/остановка VLM на Hexagon NPU.
- [`scripts/hex-server-generic.sh`](scripts/hex-server-generic.sh) — лаунчер `llama-server` на NPU по `npu-active.conf`.
- [`scripts/model-control/`](scripts/model-control/) — скилл агента `model-control` (`model_control.py` + `SKILL.md`): слоты, статус, переключение с задержкой 45 с.
- [`scripts/plugin-local-sd/`](scripts/plugin-local-sd/) — плагин Hermes `image_gen/local-sd` (локальные картинки через helper 9120).
- [`scripts/hermes-install.sh`](scripts/hermes-install.sh) — установка Hermes Agent из APT-репозитория NousResearch (Termux canary).
- [`scripts/99-hermes-autostart.sh`](scripts/99-hermes-autostart.sh) — автозапуск Termux после загрузки (Magisk `service.d`).
- [`scripts/boot-runner.example.sh`](scripts/boot-runner.example.sh) — пример `~/.hermes/boot-runner.sh`: поднимает NPU-сервер, helper, vision-proxy и gateway после загрузки.
- [`scripts/restart_gateway.py`](scripts/restart_gateway.py) — аккуратный перезапуск Hermes gateway с ожиданием health.
- [`scripts/watch_tunnel.py`](scripts/watch_tunnel.py) — фоновый монитор туннеля/gateway с ПК (снимает диагностику при сбое; `WATCH_HOURS=0` — постоянно, пример лаунчера [`scripts/extra/run_watch_tunnel.example.cmd`](scripts/extra/run_watch_tunnel.example.cmd), задача Планировщика `AstraAILabTunnelWatch`).
- [`scripts/bootloop_guard.py`](scripts/bootloop_guard.py) — страховка от boot-loop при рискованной смене модели (возврат безопасного `npu-active.conf`).
- [`scripts/extra/healthcheck.py`](scripts/extra/healthcheck.py) — healthcheck одной командой: на планшете (`python healthcheck.py`) или с ПК (`--pc`, после `adb forward`).
- [`scripts/extra/vpn_keeper.sh`](scripts/extra/vpn_keeper.sh) — VPN keeper для no-agent cron `vpn-keeper` (`*/5 * * * *`).
- [`scripts/extra/resource_watchdog.sh`](scripts/extra/resource_watchdog.sh) — контроль температуры (батарея/корпус/SoC), заряда и свободной RAM при нагрузке (no-agent cron `resource-watchdog`, `*/5 * * * *`).
- [`scripts/plugin-telegram-send/`](scripts/plugin-telegram-send/) — плагин Hermes `telegram-send`: инструмент `telegram_send_file` для детерминированной отправки файлов в Telegram вложениями (проверка путей, лимит 50 МБ, запрет секретов, фактический статус доставки).
- [`CHANGELOG.md`](CHANGELOG.md) — история версий; [`scripts/extra/`](scripts/extra/) — вспомогательные скрипты (`chat_api.py`, `run-job.sh`, `pack-vk.sh`, `test_vision_tool.py`, `test_image_tool.py`, `check_docs.py` и др.).

## Быстрый старт (кратко)

1. Подготовьте планшет: root (Magisk), Termux (не из Play Store), пакеты, отключение OTA, разрешения батареи. → [docs/02](docs/02-tablet-and-termux.md)
2. Установите Hermes Agent в Termux и запустите `hermes gateway run`. → [docs/04](docs/04-hermes-agent.md)
3. Разверните NPU-движок `llama.cpp` и helper 9120, скачайте GGUF-модели. → [docs/03](docs/03-models-and-npu-helper.md)
4. Настройте Telegram-бота (BotFather, `.env`, зависимости, сеть через Shadow Link). → [docs/05](docs/05-telegram-bot.md), [docs/09](docs/09-shadow-link-and-network.md)
5. Подключите Vision и/или генерацию изображений. → [docs/07](docs/07-vision.md), [docs/08](docs/08-image-generation.md)
6. Настройте cron/напоминания и бэкап. → [docs/06](docs/06-cron-and-notifications.md), [docs/10](docs/10-monitoring-and-backup.md)
7. Проверьте всё одной командой: `python scripts/extra/healthcheck.py` (на планшете в Termux) или `python scripts/extra/healthcheck.py --pc` (с ПК после `adb forward`).

## Статус и ограничения

- Инструкции описывают конфигурацию, проверенную на **RedMagic Astra (NP05J), Android 16, прошивка 11.0.8MR1, Magisk 31.1** (обновления OTA намеренно отключены).
- NPU-часть рассчитана на **Hexagon HTP v79 (Snapdragon 8 Elite)** и сборку `llama.cpp` b13721 (b12977 — запасной/VLM); на других SoC пути NPU/`libggml-htp-v79.so` могут не подойти (останется CPU/GPU, но это не проверялось).
- Генерация изображений проверена на Adreno 830 через **Vulkan turnip**; прямой 1024×1024 нестабилен (используйте ≤768 и апскейл Real-ESRGAN).
- Vision на 2B-модели отвечает на простые вопросы по картинке; при тяжёлой основной LLM (GPT-OSS-20B/Qwen3-30B) на время Vision-запроса основная модель останавливается и затем возвращается.
- Telegram-бот работает через long polling; для ответа GPT-OSS-20B на агенте может требоваться 1.5–4 минуты (модель медленная на агенте, зато «умнее» и стабильнее 14B abliterated). Отключение bundled-скиллов и чистка тестовых сессий уменьшают системный промпт (см. `hermes prompt-size --platform telegram`), но не меняют скорость самой модели. С 20.12 включены `agent.reasoning_effort: low` и `GGML_HEXAGON_POWER_MODE=burst`: тёплый ответ «ок» — 2.0 с, tool-call тест — 5.7 с (базовые значения 33 и 75.7 с), но первый запрос после перезапуска gateway/llama-server занимает ~25 с (холодный prefill 8853 токенов), а сложные многошаговые задачи всё ещё могут идти минутами. Подробности и откат — [docs/11](docs/11-troubleshooting.md).
- **Не используйте «Универсал 14B» (huihui-ai Qwen3-14B-abliterated) для агента/Telegram** — модель плохо вызывает инструменты. Только простой чат.
- **Бэкапы без секретов:** ежедневный автобэкап Hermes намеренно не включает `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`; храните их отдельно (менеджер паролей или шифрованный архив). Архивы, содержавшие секреты, удалены.
- **Telegram при обрыве VPN:** пока `tun0`/VPN не работает, планшет не может доставить сообщение в Telegram — сбой фиксируется в `vpn_keeper.log` и в логе ПК-монитора `watch_tunnel.py`, а уведомление о восстановлении приходит после возврата туннеля. Постоянный ПК-монитор требует включённого ПК и подключённого по ADB планшета.
- **Line endings:** shell-скрипты в репозитории и на планшете должны быть в LF (`.gitattributes`, `install_termux_files.sh` снимает CR при копировании); CRLF-копия в `~/.hermes/scripts/` ломает cron ошибкой `$'\r': команда не найдена`.
- **Сеть:** Telegram Bot API доступен только через Shadow Link LinkNET/WARP (прямой доступ заблокирован провайдером); ADB TCP 5555 слушает только для loopback, входящие с других интерфейсов блокируются `iptables`/`ip6tables`.

## Примеры

| Лиса в осенних листьях (SD-Turbo HQ 1024×768, Telegram) | Избушка в зимнем лесу (SD-Turbo HQ 1024×1024) |
|---|---|
| ![Лиса в осенних листьях](docs/examples/fox-autumn.jpg) | ![Избушка в зимнем лесу](docs/examples/cabin-hq.jpg) |

## Лицензия

MIT (см. [LICENSE](LICENSE)). Сторонние компоненты (Hermes Agent, llama.cpp, stable-diffusion.cpp, Qwen3-VL, SD-Turbo, SDXL-Turbo, Real-ESRGAN, Shadow Link и др.) распространяются под своими лицензиями; веса моделей в репозиторий не входят.
