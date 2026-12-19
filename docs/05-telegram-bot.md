# 05. Telegram-бот: настройка с нуля

Да, для нового пользователя (или после сброса планшета) Telegram-бота **нужно настроить отдельно**. На нашем рабочем планшете он уже настроен и работает; ниже — что именно нужно сделать и что вошло в инструкцию.

## Что понадобится

1. Аккаунт Telegram и **свой numeric user id** (узнать через `@userinfobot` или аналогичного бота).
2. Токен бота от **@BotFather**.
3. Работающий Hermes Agent в Termux ([04-hermes-agent.md](04-hermes-agent.md)).
4. Сеть до `api.telegram.org`. Если провайдер блокирует его по IP (как у нас), нужен Shadow Link в режиме LinkNET/WARP или другой VPN/прокси — см. [09-shadow-link-and-network.md](09-shadow-link-and-network.md).

> Токен бота — секрет. Не отправляйте его в чаты, не коммитьте в git, не показывайте в логах. При утечке сразу `/revoke` в @BotFather.

## Шаг 1. Создать бота в @BotFather

1. В Telegram откройте **@BotFather** → `/newbot`.
2. Задайте имя (отображаемое) и username, заканчивающийся на `bot`.
3. Скопируйте токен вида `123456789:AA...`.

Дополнительно можно задать описание, аватар, команды (`/setcommands`). Hermes сам регистрирует меню команд при старте (в логе: `set_my_commands OK`).

## Шаг 2. Прописать секреты в `~/.hermes/.env`

```sh
cat > ~/.hermes/.env <<'EOF'
API_SERVER_KEY=<длинная случайная строка>
TELEGRAM_BOT_TOKEN=<токен из BotFather>
TELEGRAM_ALLOWED_USERS=<ваш numeric user id>
TELEGRAM_HOME_CHANNEL=<ваш numeric user id (ЛС с ботом)>
EOF
chmod 600 ~/.hermes/.env
```

- `TELEGRAM_ALLOWED_USERS` — список разрешённых user id через запятую; чужие сообщения игнорируются. **Обязательно ограничьте доступ.**
- `TELEGRAM_HOME_CHANNEL` — chat_id для доставки cron/уведомлений; для личных сообщений это ваш numeric user id. Для группы — id группы (обычно отрицательный, например `-100...`).
- `API_SERVER_KEY` — ключ локального API Hermes (используется также в `api_server_key.txt`).

Шаблон: [`configs/env.example`](../configs/env.example).

## Шаг 3. Включить платформу в `config.yaml`

В `~/.hermes/config.yaml`:

```yaml
platforms:
  api_server:
    enabled: true
    host: 127.0.0.1
    port: 8642
  telegram:
    enabled: true
```

## Шаг 4. Зависимости Telegram в venv Hermes

Hermes использует Python из `/data/data/com.termux/files/usr/lib/hermes-agent/venv`. Нужны пакеты:

- `python-telegram-bot` **22.8**
- `aiolimiter` **1.2.1**
- `apscheduler` **3.11.3**
- `cachetools` **7.3.6**
- `tzlocal` **5.4.5**
- `tornado` **6.6.2** (чистый Python-пакет, т.к. сборка может не найти Rust)

В нашей сборке автоустановка платформы падала: `uv`/сборка `psutil` из git не находила `git`. Поэтому пакеты были установлены вручную в venv (`site-packages` Hermes). Если при старте gateway в логе ошибка `ModuleNotFoundError: telegram` / `apscheduler` / `aiolimiter` — установите их в venv Hermes:

```sh
VENV=/data/data/com.termux/files/usr/lib/hermes-agent/venv
# если в venv есть pip / uv:
# $VENV/bin/python -m pip install "python-telegram-bot==22.8" aiolimiter==1.2.1 apscheduler==3.11.3 cachetools==7.3.6 tzlocal==5.4.5 tornado==6.6.2
# либо через uv:
# uv pip install --python "$VENV/bin/python" ...
# либо колесами (whl, cp314/aarch64) вручную в $VENV/lib/python3.14/site-packages
```

Проверка импортов:

```sh
$VENV/bin/python -c "import telegram, aiolimiter, apscheduler, cachetools, tzlocal, tornado; print('ok', telegram.__version__)"
```

> Если решите поставить `git` и пересобрать зависимости через `hermes`/`uv` — не ставьте лишние тяжёлые пакеты; чистый `git` в Termux решает ошибку «Git executable not found».

## Шаг 5. Сеть: доступ к `api.telegram.org`

Проверьте с планшета (при включённом VPN/Shadow Link):

```sh
curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/
```

Ожидаемо: `302` за ~0.2–0.5 с. Если timeout/`000` — см. [09](09-shadow-link-and-network.md).

Наш опыт:
- прямой доступ без VPN — таймаут (блокировка на уровне IP у провайдера);
- **Shadow Link → LinkNET/WARP (RU или AUTO)** — работает;
- Proxy-режим ByeDPI (SOCKS5 `127.0.0.1:1080`) — не обходит блокировку Bot API;
- **TG WS** в Shadow Link — только MTProto для клиентского Telegram, **не проксирует Bot API** и не помогает Hermes;
- если внешний SOCKS/HTTP-прокси/VPS уже есть — можно задать `HTTPS_PROXY` в `.env` вместо VPN.

## Шаг 6. Запуск и проверка

```sh
setsid nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 < /dev/null &
```

В логе должно появиться:

```
[Telegram] Connecting to Telegram ...
[Telegram] Telegram polling confirmed healthy: getUpdates progressing (generation 1)
[Telegram] Connected to Telegram (polling mode)
[Telegram] set_my_commands OK ...
```

Напишите боту в ЛС: «Привет». Первый ответ GPT-OSS-20B может занять 1.5–4 минуты (пока грузится/думает); в логе будет `response ready: ... time=... api_calls=...`.

Проверка доставки без LLM (мгновенно):

```sh
echo "Тест уведомления из Termux" | hermes send -t telegram
# вывод: Sent to telegram home channel (chat_id: ...)
```

## Шаг 7. Перезапуск после изменений

После правок `.env`/`config.yaml` перезапустите gateway ([`scripts/restart_gateway.py`](../scripts/restart_gateway.py)):

```sh
python /data/local/tmp/restart_gateway.py
```

Старый gateway завершается ~3–30 с (ждёт порт 8642), новый поднимается ~20–60 с, Telegram polling подключается ещё через ~10–20 с. Во время переключения модели (смена слота) gateway тоже перезапускается — это нормально, бот догоняет сообщения после восстановления.

## Частые проблемы

| Симптом | Причина / решение |
|---|---|
| В логе `Telegram network error` / `ReadError` / `RECORD_LAYER_FAILURE` | пропал туннель/сеть. Проверьте `tun0`, `curl api.telegram.org`, Shadow Link, батарею. Gateway сам переподключается, когда сеть возвращается |
| `ConnectError('All connection attempts failed')` | нет доступа к `api.telegram.org` (VPN выключен/не тот режим) |
| Бот молчит, но polling healthy | модель медленная/занята (см. `gateway.log`, `response ready`), либо вы не в `TELEGRAM_ALLOWED_USERS`, либо бот не в том чате |
| `ModuleNotFoundError: telegram` | не установлены зависимости в venv Hermes (шаг 4) |
| Ответы с `[OUT-OF-BAND USER MESSAGE ...]` или сырым JSON `{"tool":...}` | активна слабая модель «Универсал 14B». Переключите на «Умный универсал» (GPT-OSS-20B) через `model_control.py` |
| `set_my_commands` ругается на лимит 60 команд | нормально: Hermes пишет «60 commands registered, 5 hidden (over 60 limit)» |
| Хочу напоминания/уведомления | см. [06-cron-and-notifications.md](06-cron-and-notifications.md); для простых сообщений используйте `hermes send -t telegram` или no-agent cron |
