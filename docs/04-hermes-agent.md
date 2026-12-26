# 04. Установка и настройка Hermes Agent

## 1. Установка в Termux

В нашей конфигурации Hermes Agent установлен из **APT-репозитория NousResearch (canary)**:

```sh
bash scripts/hermes-install.sh
```

Скрипт [`scripts/hermes-install.sh`](../scripts/hermes-install.sh):

- добавляет GPG-ключ и APT-источник `https://hermes-assets.nousresearch.com/releases/termux/canary`;
- ставит пакет `hermes-agent` (в нашей сборке — **v0.23.6+canary.20261204T064749Z**, venv Python 3.14.6, `$PREFIX/lib/hermes-agent/`);
- при недоступности репозитория используйте официальную инструкцию Hermes Agent для Termux.

Проверка:

```sh
hermes --version
hermes --help | head -30
```

> В логах может встречаться предупреждение `ModuleNotFoundError: No module named 'nemo_relay'` (Relay runtime) — в нашей сборке оно безвредно и не влияет на gateway/инструменты.

## 2. Первичная настройка Hermes

Запустите `hermes setup` (или создайте `~/.hermes/config.yaml` вручную по [`configs/config.example.yaml`](../configs/config.example.yaml)):

```sh
hermes setup
```

Выберите **custom (OpenAI-совместимый) endpoint**:

- Base URL: `http://127.0.0.1:8080/v1` (локальный `llama-server` на NPU);
- Model: `gpt-oss-20b-mxfp4` (алиас активной модели, см. `npu-active.conf`);
- API key: любой непустой (например, `local`), он не проверяется локальным сервером.

Минимальный рабочий `~/.hermes/config.yaml` (без секретов dashboard!):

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

> **Никогда не публикуйте свой реальный `config.yaml`:** при первом запуске `hermes dashboard` Hermes добавляет секцию `dashboard.basic_auth` с `password_hash` и `secret`. В репозитории её нет намеренно.

Переменные окружения (`~/.hermes/.env`, `chmod 600`) — см. [`configs/env.example`](../configs/env.example):

```sh
API_SERVER_KEY=<длинная случайная строка>
TELEGRAM_BOT_TOKEN=<токен из @BotFather>
TELEGRAM_ALLOWED_USERS=<ваш numeric user id>
TELEGRAM_HOME_CHANNEL=<ваш numeric chat id / user id для ЛС>
```

Ключ API-сервера также удобно хранить в `~/.hermes/api_server_key.txt` (им пользуются вспомогательные скрипты `chat_api.py`, `restart_gateway.py`; формат — просто строка с ключом; если начинается с `KEY=`, скрипты это учитывают).

## 3. Запуск gateway и сервисов

Порядок запуска на планшете (обычно всё делает `boot-runner.sh` из [02](02-tablet-and-termux.md#4-автозапуск-после-перезагрузки)):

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

Проверка:

```sh
curl -s http://127.0.0.1:9120/status | python -m json.tool | head -40
curl -s -H "Authorization: Bearer $API_SERVER_KEY" http://127.0.0.1:8642/v1/models
tail -n 20 ~/.hermes/logs/gateway.log
```

### Перезапуск gateway с ПК

[`scripts/restart_gateway.py`](../scripts/restart_gateway.py) аккуратно останавливает старый `hermes gateway run`, ждёт освобождения порта 8642, запускает новый и ждёт health=200 (~20–60 с). Запускать из Termux:

```sh
python /data/local/tmp/restart_gateway.py
```

(Скопируйте скрипт на планшет: `adb push scripts/restart_gateway.py /data/local/tmp/`; Termux может читать `/data/local/tmp`.)

## 4. Инструменты агента

Посмотреть/включить/выключить тулсеты для API-сервера (его использует Telegram и `chat_api.py`):

```sh
hermes tools list --platform api_server
hermes tools enable --platform api_server browser web
hermes tools disable --platform api_server some_toolset
```

В нашей конфигурации включены: `browser` (Chromium), `clarify`, `code_execution`, `connections`, `cronjob`, `delegation`, `file`, `image_gen`, `memory`, `session_search`, `skills`, `terminal`, `todo`, `tts`, `vision`, `web`. MCP-серверы отключены (экономия RAM).

Особенности:

- **Browser:** нужен `TMPDIR=$PREFIX/tmp` (Hermes/helper выставляют его сами). Без него Chromium падает с `platform_shared_memory_region_posix.cc` / exit -5.
- **`approvals.mode: "off"`** — агент выполняет инструменты без подтверждений; в Telegram разрешён только ваш user id (`TELEGRAM_ALLOWED_USERS`).
- **`delegate_task`/`execute_code`/`tts`/`image_gen`** доступны, если включены в профиле текущей модели (helper сам применяет профиль при переключении слота, см. [03](03-models-and-npu-helper.md#профили-инструментов-при-смене-модели)).
- **Dynamic tool schema** для `image_generate` появляется, только если плагин `local-sd` включён и helper сообщает хотя бы об одной готовой SD-модели (`/sd/status` → `ready: true`). После установки моделей перезапустите gateway.

### Скорость и поведение агента (26.12.2026)

- `auxiliary.title_generation.enabled: false` и `model_upgrade_enabled: false` — нет фоновых LLM-вызовов заголовков сессий (раньше ловили таймауты 30 с и занимали единственный слот NPU).
- `platform_toolsets.telegram`: 8 тулсетов — `terminal`, `file`, `skills`, `web`, `vision`, `image_gen`, `telegram_send`, `cronjob` (14 инструментов, схемы 18.9 КБ против 19 инструментов/33 КБ).
- `tools.tool_search.enabled: "off"` — bridge-инструменты `tool_search`/`tool_describe`/`tool_call` убраны, все 14 инструментов видны модели сразу (включая `telegram_send_file`).
- `streaming.enabled: true` — ответы в Telegram доставляются потоково (правки/черновики).
- `kanban.dispatch_in_gateway: false`, `notify_in_gateway: false` — kanban-диспетчер в gateway не тикает каждую минуту (нет memory-pressure warning в логе).
- `TERMINAL_MAX_FOREGROUND_TIMEOUT=2400` — env в `scripts/extra/autostart.sh`, `scripts/npu-helper.py`, `scripts/restart_gateway.py`: если модель попросит `timeout: 2000`, команда остаётся foreground, а не превращается в background-процесс с `process_manage poll`. В `SOUL.md` правило: `timeout` не указывать (по умолчанию 180 с) или ≤120.
- В `SOUL.md` также правила: `/sdcard`/`/storage/emulated/0` — только через `su -c '...'`; не выдумывать имена файлов (при ошибке `telegram_send_file` возвращает `similar_files`); не отвечать на системные `[IMPORTANT: …]`/`[INTERNAL NOTIFICATION …]`; выполнять, а не пересказывать план.
- Замер после `/new` 26.12.2026 15:36: промпт 9103 токена, холодный ответ 15.7 с, затем `terminal ls -1` 0.2 с (без background) и второй ответ 8.7 с (кэш 98%, 99 токенов). `hermes prompt-size --platform telegram`: system 18.3 КБ + схемы 18.9 КБ (14 tools). После правки `SOUL.md`/плагинов существующая сессия кэширует старый промпт — отправьте `/new`.

## 5. Локальный чат через API

[`scripts/extra/chat_api.py`](../scripts/extra/chat_api.py) отправляет запрос в Hermes API (8642) с ключом из `~/.hermes/api_server_key.txt`:

```sh
python /data/local/tmp/chat_api.py "Привет! Кто ты?"
# или передать путь к файлу с промптом:
python /data/local/tmp/chat_api.py /data/local/tmp/prompt.txt
```

Таймаут в скрипте — 420 с; GPT-OSS-20B на агенте отвечает 1.5–4 минуты.

## 6. Dashboard

Дашборд на `127.0.0.1:9119`:

```sh
hermes dashboard --no-open --host 127.0.0.1 --port 9119
```

С ПК: `adb forward tcp:19119 tcp:9119` и открыть `http://127.0.0.1:19119`. Доступ защищён basic-auth, логин/пароль генерируются Hermes и хранятся в `config.yaml` (`dashboard.basic_auth`) — **не публикуйте их**.
