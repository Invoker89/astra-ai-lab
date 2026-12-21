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

## Наши рабочие cron-задачи (установлены 19–20.12.2026)

Скрипты лежат в `~/.hermes/scripts/`, копии-примеры — в `scripts/extra/` (`health_watchdog.sh`, `morning_digest.sh`, `daily_backup.sh`, `vpn_keeper.sh`):

- **health-watchdog** (`id 289d7574f340`, `every 15m`, no-agent): проверяет helper 9120 (`gateway=200`, `npu_health`, не идёт ли деплой), `/sd/status` (`ready`), vision-proxy 8083 (`"proxy": true`) и `https://api.telegram.org/` (ожидается `302`; при сбое — до двух повторов, чтобы краткий обрыв WARP не вызывал ложную тревогу). Если всё хорошо — молчит; при проблеме шлёт `⚠️ Astra Lab watchdog ЧЧ:ММ: ...` в Telegram.
- **morning-digest** (`id f1c21b969e97`, `0 9 * * *`, no-agent): утренняя сводка — активная модель и ctx, gateway/NPU, свободная RAM, готовность SD-моделей, число картинок в галерее, vision-прокси, доступность Telegram API, статус `tun0`, **батарея/заряд** (`su -c 'dumpsys battery'`: процент, статус charging/discharging/full, температура, идёт ли зарядка) и **режим охлаждения** (`settings get system fan_state_of_mode`: быстрое/сбалансированное), курсы USD/EUR→RUB (open.er-api.com), погода (если задан город в `~/.hermes/digest_city.txt`, например `Москва`; open-meteo.com, без ключа), свежесть последнего бэкапа (предупреждение, если архив старше 26 ч). Доставка в Telegram в 09:00 (МСК). Прямое чтение `/sys/class/power_supply` из Termux без root запрещено — поэтому используется `su -c dumpsys battery`.
- **daily-backup** (`id af38376cd2d6`, `5 9 * * *`, no-agent): локальный архив `~/.hermes/backups/hermes-cfg-YYYYMMDD-HHMMSS.tar.gz` (scripts, skills, plugins, `config.yaml`, `memories`, `model_labels.json`, `cron/jobs.json`, `boot-runner.sh`, `npu-active.conf`, `SOUL.md`; права 600; без моделей/логов/картинок), хранит последние 7 архивов. **Секреты в архив не попадают:** `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt` исключены (также `*.bak*`, `__pycache__`, `.curator_*`) — их храните отдельно (менеджер паролей/шифрованный архив). При старте сразу отправляет в Telegram уведомление «🗄️ Автобэкап Hermes: начал формирование бэкапа…»; при успехе больше молчит, при ошибке пишет в Telegram и `~/.hermes/logs/backup.log`.
- **vpn-keeper** (`id 440724478d57`, `*/5 * * * *`, no-agent): проверяет `tun0` и `https://api.telegram.org/` (`302`); при сбое, если экран активен, пытается переподключить Shadow Link через `shadow_auto_connect.sh` (UI-фолбэк), пишет в `~/.hermes/logs/vpn_keeper.log`; после восстановления отправляет одно короткое уведомление в Telegram. Пока VPN лежит, Telegram-уведомления с планшета технически не доставляются — сообщение о восстановлении придёт, когда туннель вернётся.
- **resource-watchdog** (`id a00e4d823ff5`, `*/5 * * * *`, no-agent, скрипт [`scripts/extra/resource_watchdog.sh`](../scripts/extra/resource_watchdog.sh)): следит за ресурсами при нагрузке — температура батареи (`dumpsys battery`, порог 40.0 °C), корпус (`skin-msm-therm`, 40.0 °C), max SoC (зоны cpu/gpuss/aoss/ddr и др., 75.0 °C), свободная RAM (<400 МБ) и заряд (≤15% и не заряжается). При превышении шлёт в Telegram алерт с причиной, батареей/температурами/RAM/активной моделью и рекомендацией; повторный алерт — не чаще раза в час (`RES_COOLDOWN=3600`), после нормализации — одно сообщение «✅ ресурсы в норме». При норме молчит. Пороги переопределяются env (`RES_TEMP_WARN`, `RES_SKIN_WARN`, `RES_SOC_WARN`, `RES_MEM_WARN_MB`, `RES_BATTERY_LOW`, `RES_STATE_FILE`). Проверено 20.12: при RAM 251–313 МБ на «Мега кодере» алерт доставлен (`delivery_outcome=delivered`), состояние хранится в `~/.hermes/.resource_watchdog_state`.
  - **Авто-охлаждение при температуре:** если причина срабатывания — температура (батарея ≥40.0 °C, корпус ≥40.0 °C или SoC ≥75.0 °C), watchdog (при `RES_FAN_LAUNCH=1`, по умолчанию) будит экран, открывает системное приложение вентилятора `cn.nubia.fan` (`am start -a cn.nubia.fan.action.FAN_MODE_CHOOSE_ACTIVITY`), через `uiautomator dump` находит пункт «Быстрое охлаждение» / «Fast cooling», нажимает его, проверяет `checked=true` и возвращается на рабочий стол (HOME); в алерте появляется строка «Охлаждение: включён режим …». Действия с вентилятором не зависят от часового кулдауна алертов: если температура пересекла порог при активном кулдауне (например, после алерта по RAM), watchdog всё равно сразу включает «Быстрое охлаждение» и шлёт короткое уведомление о температуре. По умолчанию `RES_FAN_RESTORE=1`: как только температура вернулась в норму (батарея/корпус <40 °C и SoC <75 °C), watchdog возвращает «Сбалансированное рассеяние тепла» — даже если RAM всё ещё ниже порога; `RES_FAN_RESTORE=0` отключает авто-возврат. Ручной тест: `RES_FAN_TEST=fast|balanced bash ~/.hermes/scripts/resource_watchdog.sh`. Нюансы: нужен root (`su`), снятая блокировка экрана (если экран защищён PIN/паролем, UI-переключение не сработает — алерт всё равно придёт с причиной ошибки) и включённый режим в самом приложении; проверено 20.12: `RES_FAN_TEST=fast` → `fan_state_of_mode=0`, `balanced` → `fan_state_of_mode=1`.

> ⚠️ **Line endings:** shell-скрипты в `~/.hermes/scripts/` должны быть с **LF**, не CRLF. Если скрипт попал на планшет из CRLF-рабочей копии (например, после `adb push` файла с Windows), cron падает с кодом 2: `health_watchdog.sh: строка 7: $'\r': команда не найдена`. Лечение: `sed -i 's/\r$//' ~/.hermes/scripts/*.sh`, затем `bash -n ~/.hermes/scripts/*.sh` и `hermes cron run <job_id>`. В репозитории LF закреплён в `.gitattributes`, а `install_termux_files.sh` снимает CR при копировании.

Проверка и управление: `hermes cron list`, `hermes cron runs <id>`, `hermes cron pause|resume|remove <id>`. Скрипты можно запускать вручную: `bash ~/.hermes/scripts/health_watchdog.sh` и т.д. `--timezone Europe/Moscow` в этой сборке может быть недоступен (нет tzdata в zoneinfo) — используется системный часовой пояс (UTC+3).

## Ограничения

- Планировщик живёт внутри gateway: если gateway остановлен/упал, задачи не запускаются, пока он снова не поднимется. `cron.catch_up_missed`/`--catch-up` определяют поведение пропущенных запусков при возвращении.
- Часовой пояс — системный (в нашей конфигурации UTC+3, Europe/Moscow); можно задать `--timezone`.
- Время в `gateway.log` и `executions.db` — локальное; в диагностическом логе Shadow Link — UTC.
