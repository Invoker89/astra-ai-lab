# 06. Cron, напоминания и уведомления

Планировщик Hermes работает **внутри gateway** (`hermes gateway run`), отдельный демон не нужен. Данные лежат в `~/.hermes/cron/` (`jobs.json`, `executions.db`, `output/`).

## Проверка состояния

```sh
hermes cron status
hermes cron list
hermes cron doctor
```

`hermes cron status` должен показать `Gateway is running — cron jobs will fire automatically` и свежий `Ticker heartbeat`. Тик планировщика — примерно раз в минуту; задачи, у которых подошло время, запускаются в пределах ~1 минуты.

## Быстрая доставка без LLM

```sh
echo "Привет из Termux $(date +%H:%M)" | hermes send -t telegram
# или:
hermes send -t telegram -f /path/to/text.txt
```

`hermes send` использует токен из `.env` и платформу из `config.yaml`, LLM не задействуется — доставка мгновенная. Это лучший способ для простых уведомлений.

## No-agent cron (рекомендуется для напоминаний/алертов)

Скрипт кладётся в `~/.hermes/scripts/`; его **stdout доставляется как сообщение** (пустой вывод = ничего не отправлять). Работает мгновенно и не занимает NPU.

Пример `~/.hermes/scripts/reminder.sh`:

```sh
#!/bin/sh
echo "Напоминание: проверить бэкап Hermes"
```

```sh
chmod +x ~/.hermes/scripts/reminder.sh
hermes cron create "5m" "ignored" --name reminder-backup \
  --script reminder.sh --no-agent --deliver telegram --repeat 1
```

- `"5m"` — один запуск через 5 минут; поддерживаются `every 2h`, cron-выражения `0 9 * * *` и т.п.
- `--repeat 1` — одноразовая задача; после выполнения она исчезает из `hermes cron list`.
- `--deliver telegram` — в `TELEGRAM_HOME_CHANNEL`; можно `telegram:<chat_id>` или `local`.
- Просмотр истории/результатов: `hermes cron runs <job_id>` или `sqlite3 ~/.hermes/cron/executions.db "select job_id,status,delivery_outcome,started_at,finished_at from executions order by rowid desc limit 5"` (sqlite3 может отсутствовать — используйте Python `sqlite3`).

Проверенный на практике no-agent пример — [`scripts/extra/health_watchdog.sh`](../scripts/extra/health_watchdog.sh) (молчит, пока всё в норме). В нашем тесте no-agent задача выполнилась за <1 с, `status=completed`, `delivery_outcome=delivered`.

## Агентская cron-задача

Если нужно, чтобы задача выполнилась агентом (LLM с инструментами):

```sh
hermes cron create "2m" "Напиши в чат ровно одну строку: Проверка cron-агента прошла." \
  --name cron-agent-test --deliver telegram --repeat 1
```

- В нашем тесте такая задача завершилась за **~107 с** (GPT-OSS-20B), `completed`, `delivered`.
- Можно закрепить модель/провайдера: `--model`, `--provider`, `--reasoning-effort`; для скорости — лёгкая модель/меньше контекста, но помните про качество инструментов.
- Агент **не всегда** следует простому промпту: в другом тесте (просьба «создай напоминание через 2 минуты») GPT-OSS за 314 с и 18 API-вызовов создал задачу с мусорным именем, потом пытался создать скилл `telegram-reminder` с неверной командой `hermes telegram send` (правильно — `hermes send -t telegram`). Вывод: **для напоминаний используйте no-agent cron или `hermes send`, а не агента**.

## Полезные примеры

- **Ежедневная сводка/напоминание в 9:00**:

```sh
hermes cron create "0 9 * * *" "ignored" --name morning-reminder \
  --script morning.sh --no-agent --deliver telegram
```

- **Раз в час проверять, что gateway/туннель живы** (no-agent скрипт проверяет `curl -m 3 http://127.0.0.1:9120/status` и молчит, если всё ок):

```sh
#!/bin/sh
# ~/.hermes/scripts/watchdog.sh
curl -s -m 4 http://127.0.0.1:9120/status | grep -q '"gateway": 200' || echo "Hermes helper/gateway недоступен $(date +%H:%M)"
```

```sh
hermes cron create "every 15m" "ignored" --name watchdog --script watchdog.sh --no-agent --deliver telegram
```

- **Удаление/пауза**:

```sh
hermes cron pause <job_id>
hermes cron resume <job_id>
hermes cron cancel <job_id>    # остановить текущий запуск
hermes cron remove <job_id>
```

## Наши рабочие cron-задачи (установлены 19.12.2026)

Скрипты лежат в `~/.hermes/scripts/`, копии-примеры — в `scripts/extra/` (`health_watchdog.sh`, `morning_digest.sh`, `daily_backup.sh`):

- **health-watchdog** (`id 289d7574f340`, `every 15m`, no-agent): проверяет helper 9120 (`gateway=200`, `npu_health`, не идёт ли деплой), `/sd/status` (`ready`), vision-proxy 8083 (`"proxy": true`) и `https://api.telegram.org/` (ожидается `302`). Если всё хорошо — молчит; при проблеме шлёт `⚠️ Astra Lab watchdog ЧЧ:ММ: ...` в Telegram.
- **morning-digest** (`id f1c21b969e97`, `0 9 * * *`, no-agent): утренняя сводка — активная модель и ctx, gateway/NPU, свободная RAM, готовность SD-моделей, число картинок в галерее, vision-прокси, доступность Telegram API; доставка в Telegram в 09:00 (МСК).
- **daily-backup** (`id af38376cd2d6`, `5 9 * * *`, no-agent): локальный архив `~/.hermes/backups/hermes-cfg-YYYYMMDD-HHMMSS.tar.gz` (scripts, skills, plugins, `config.yaml`, `.env`, `cron/jobs.json` и др.; права 600), хранит последние 7 архивов. При старте сразу отправляет в Telegram уведомление «🗄️ Автобэкап Hermes: начал формирование бэкапа…»; при успехе больше молчит, при ошибке пишет в Telegram и `~/.hermes/logs/backup.log`.

Проверка и управление: `hermes cron list`, `hermes cron runs <id>`, `hermes cron pause|resume|remove <id>`. Скрипты можно запускать вручную: `bash ~/.hermes/scripts/health_watchdog.sh` и т.д. `--timezone Europe/Moscow` в этой сборке может быть недоступен (нет tzdata в zoneinfo) — используется системный часовой пояс (UTC+3).

## Ограничения

- Планировщик живёт внутри gateway: если gateway остановлен/упал, задачи не запускаются, пока он снова не поднимется. `cron.catch_up_missed`/`--catch-up` определяют поведение пропущенных запусков при возвращении.
- Часовой пояс — системный (в нашей конфигурации UTC+3, Europe/Moscow); можно задать `--timezone`.
- Время в `gateway.log` и `executions.db` — локальное; в диагностическом логе Shadow Link — UTC.
