# 10. Мониторинг, диагностика и бэкап

## Быстрая проверка «всё ли живо» (с ПК после `adb forward`)

| Проверка | Команда | Ожидаемо |
|---|---|---|
| helper 9120 | `curl -s http://127.0.0.1:19120/status` | `"ok": true`, `active.alias`, `gateway: 200`, `npu_health: true` |
| LLM NPU 8080 | `curl -s http://127.0.0.1:18080/health` | `{"status":"ok"}` |
| Hermes API 8642 | `curl -s http://127.0.0.1:18642/health` | `200` |
| vision-proxy 8083 | `curl -s http://127.0.0.1:18083/v1/models` | список моделей, `qwen3-vl-2b-instruct` |
| SD helper | `curl -s http://127.0.0.1:19120/sd/status` | `ready: true`, `models[].ready` |
| Telegram API через VPN | `adb shell "curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/"` | `302 ~0.3s` |
| Луны/туннель | `adb shell "ip -o addr show tun0"` | строка с `tun0` |

Одной командой: `python scripts/extra/healthcheck.py` (на планшете в Termux) или `python scripts/extra/healthcheck.py --pc` (с ПК после `adb forward`) — печатает чек-лист `[OK]/[FAIL]/[WARN]` и возвращает код 0/1 (helper/NPU/gateway, SD-модели, vision-proxy, Telegram API, `tun0`, свежесть бэкапа, cron-задачи).

Проброс портов:

```sh
adb forward tcp:19120 tcp:9120
adb forward tcp:18080 tcp:8080
adb forward tcp:18642 tcp:8642
adb forward tcp:18083 tcp:8083
adb forward tcp:18084 tcp:8084
```

> После перезапуска adb-сервера/ПК пробросы сбрасываются — добавьте их в автозапуск или выполняйте перед мониторингом.

## Логи

| Файл (в Termux `~/.hermes/logs/`) | Что внутри |
|---|---|
| `gateway.log` | старт/перезапуск Hermes, Telegram polling, ответы (`response ready: ... time=... api_calls=...`), cron, ошибки |
| `npu-helper.log` | деплой моделей, переключения, vision acquire/release, SD-задачи |
| `vision-proxy.log` | `vlm not running -> helper /vision/acquire`, `acquire done in ...s`, `vlm request done in ...s`, `release ok=True in ...s` |
| `model-switch.log` | запланированные/выполненные переключения моделей |
| `sd-gen-*.log` | лог `sd-cli-vkhex` для конкретной генерации (ошибки `[E]`, device lost и т.п.) |
| `errors.log`, `agent.log` | ошибки инструментов/агента |

На устройстве (root):
- диагностический журнал Shadow Link: `/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt` (см. [09](09-shadow-link-and-network.md));
- логи NPU-сервера: `/data/local/tmp/hexserver.log` (основная LLM), `/data/local/tmp/vision-npu.log` (VLM).

Напоминание: в `gateway.log` время локальное, в диагностическом журнале Shadow Link — UTC.

## Фоновый монитор туннеля и gateway: `watch_tunnel.py`

[`scripts/watch_tunnel.py`](../scripts/watch_tunnel.py) запускается на ПК. Каждые 25 с опрашивает helper (`http://127.0.0.1:19120/status`), проверяет `tun0` на устройстве и пишет изменения в `tunnel_watch.log`. При `gateway != 200` или пропаже `tun0` снимает копию диагностического лога Shadow Link (`nova_diag_<дата>.txt`) рядом со скриптом.

Перед запуском:

```sh
adb forward tcp:19120 tcp:9120
# при необходимости:
# $env:ADB_SERIAL = "..."   (Windows PowerShell)  /  export ADB_SERIAL=... (bash)
python scripts/watch_tunnel.py
```

Переменные окружения: `ADB_PATH`, `ADB_SERIAL`, `HELPER_STATUS_URL`, `SHADOW_LINK_DIAG`, `WATCH_LOG`, `WATCH_HOURS` (по умолчанию 4 часа; `0` = бесконечно). Пример строки лога:

```
[2026-12-19 13:33:57] state gw=200 npu=False active=qwen3-... job=waiting tun=True mem=6.99GB
[2026-12-19 13:34:47] state gw=200 npu=True active=gpt-oss-20b-mxfp4 job=gateway tun=True mem=5.24GB
[2026-12-19 13:41:30] state gw=0 npu=True active=gpt-oss-20b-mxfp4 job=gateway tun=True mem=5.42GB
[2026-12-19 13:41:30] diagnostic snapshot saved: ...\nova_diag_134130.txt
```

Кратковременный `gw=0` при смене модели/перезапуске gateway — нормально. Важный сигнал — `tun=False` или `gw=0`, который не возвращается через 1–2 минуты.

**Постоянный монитор на ПК:** пример лаунчера — [`scripts/extra/run_watch_tunnel.example.cmd`](../scripts/extra/run_watch_tunnel.example.cmd) (копируется рядом с `watch_tunnel.py`, например в папку `monitor`, с `WATCH_HOURS=0`, `adb forward tcp:19120 tcp:9120` и запуском `pythonw.exe` без окна). В Планировщике Windows создана задача **`AstraAILabTunnelWatch`** (триггер «при входе в систему», скрытая, без ограничения времени выполнения, перезапуск при сбое) — она держит `watch_tunnel.py` постоянно и пишет `monitor\tunnel_watch.log`. Проверено 19.12.2026: задача `Running`, процесс `pythonw.exe` жив, первые записи `monitor started` / `state gw=200 npu=True active=gpt-oss-20b-mxfp4 job=None tun=True mem=5.52GB`.

## Защита от boot-loop: `bootloop_guard.py`

Перед рискованной сменой модели/контекста:

```sh
python scripts/bootloop_guard.py --safe-conf safe_npu_active.conf --safe-mark Qwen3-30B-A3B-Instruct-2507
```

См. [03](03-models-and-npu-helper.md#5-защита-от-boot-loop-bootloop_guardpy). Держите под рукой безопасный конфиг (GPT-OSS-20B или Qwen3-30B) и способ зайти по ADB.

## Бэкап

### Что обязательно бэкапить

- `~/.hermes/scripts/` — `npu-helper.py`, `vision-proxy.py`, `autostart.sh`, `boot-runner.sh` и др.;
- `~/.hermes/skills/model-control/`, `~/.hermes/plugins/image_gen/local-sd/`;
- `~/.hermes/config.yaml` и `.env` — **секретно** (хранить только в защищённом месте/шифрованном архиве; не в публичном git);
- `~/.hermes/cron/jobs.json` (расписания), при желании `model_labels.json`, `api_server_key.txt`;
- `scripts/*` на ПК и `/data/local/tmp/npu-active.conf`, `hex-server-generic.sh`, `start/stop-vlm-npu.sh`, `99-hermes-autostart.sh`;
- APK Shadow Link/сборки Hermes-приложения (если используете); keystore — отдельно и надёжно.

### Что обычно исключают из частого бэкапа (большое/восстановимое)

`~/.hermes/models/` (GGUF), `~/.hermes/vision/` (VLM), `~/.hermes/llama-cpu/`, `~/.hermes/sd/` (safetensors, RealESRGAN, бинарники), `~/.hermes/cache/`, `~/.hermes/images/`, `~/.hermes/logs/`, `~/.termux` (кроме настроек, если нужно).

### Пример архива (Termux)

```sh
cd ~
tar czf ~/storage/downloads/hermes-cfg-$(date +%Y%m%d-%H%M).tar.gz \
  .hermes/scripts .hermes/skills .hermes/plugins .hermes/config.yaml .hermes/.env \
  .hermes/model_labels.json .hermes/cron/jobs.json .hermes/boot-runner.sh \
  .hermes/api_server_key.txt 2>/dev/null
```

Полный «пост-root» бэкап (как `post-root-backup.tar.gz`): `.hermes` без крупных каталогов + `.termux` (по желанию) — десятки МБ. `.env`/`config.yaml`/ключи внутри архива считайте секретами. В ежедневном автобэкапе (ниже) секреты намеренно **не** включаются — `.env` и `*_key.txt`/`*_token.txt` храните отдельно (менеджер паролей или зашифрованный архив).

С ПК можно снять `adb exec-out su -c 'tar ...' > backup.tar.gz` или скопировать через `adb pull`.

### Порядок восстановления после сброса/переустановки

1. Termux (F-Droid/GitHub) + пакеты + разрешения батареи; по желанию root (Magisk) для NPU/автозапуска.
2. Установить Hermes Agent ([04](04-hermes-agent.md)); проверить `hermes --version`.
3. Развернуть `llama.cpp` b13721, `npu-active.conf`, скрипты запуска; скачать GGUF-модели.
4. Восстановить `~/.hermes` (скрипты, config, .env, skills, plugins, cron); выставить права `chmod 600 ~/.hermes/.env`.
5. Установить helper-зависимости: Python-пакеты Hermes venv (telegram и др. — см. [05](05-telegram-bot.md)), `vision-proxy.py`, при необходимости — модели Vision ([07](07-vision.md)) и SD ([08](08-image-generation.md)).
6. Включить плагин `image_gen/local-sd` при использовании картинок; перезапустить gateway.
7. Настроить Shadow Link/LinkNET (VPN) для `api.telegram.org`, проверить `curl` → `302`.
8. Запустить сервисы (helper 9120 → vision-proxy 8083 → gateway) и проверить чек-лист из начала этого документа. Для автозапуска — `99-hermes-autostart.sh` + `boot-runner.sh`.

### Автоматический бэкап по cron (по желанию)

No-agent задача в Hermes может, например, раз в сутки складывать конфиги в `~/storage/downloads/`; либо простой shell-скрипт в Termux по расписанию. Не отправляйте архивы с секретами в публичные чаты/облака без шифрования.

### Наш рабочий автобэкап (планшет + ПК + OneDrive)

- **Планшет:** cron `daily-backup` (`id af38376cd2d6`) ежедневно в **09:05 МСК** запускает `~/.hermes/scripts/daily_backup.sh`. В начале скрипт сразу отправляет в Telegram «🗄️ Автобэкап Hermes: начал формирование бэкапа (ДД.ММ ЧЧ:ММ)», затем создаёт `~/.hermes/backups/hermes-cfg-YYYYMMDD-HHMMSS.tar.gz` (chmod 600; scripts, skills, plugins, `memories`, `config.yaml`, `model_labels.json`, `cron/jobs.json`, `boot-runner.sh`, `npu-active.conf`, `SOUL.md`; без моделей/логов/картинок, без `*.bak*`/`__pycache__`), хранит последние 7 архивов. **Секреты исключены:** `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt` в архив не попадают (перед архивацией владелец файлов приводится к пользователю Termux). После успеха молчит; при ошибке пишет в Telegram и `~/.hermes/logs/backup.log`.
- **ПК:** [`scripts/extra/backup_pull.py`](../scripts/extra/backup_pull.py) забирает свежие архивы с планшета по ADB в `backup-20261217-post-root/tablet-autobackups/` (папка OneDrive) и проверяет последний архив (`tarfile`: наличие `config.yaml`, `scripts/npu-helper.py`, `cron/jobs.json`, `SOUL.md`, ненулевой размер данных и **отсутствие** секретных файлов `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`; при утечке — `SECRETS FOUND` и код 1). Если планшет не подключён — тихо выходит с кодом 0.
- На ПК создана задача планировщика Windows **`AstraAILabPullBackups`** — ежедневно в **10:00** (после бэкапа на планшете) запускает `backup_pull.py --dest ".../backup-20261217-post-root/tablet-autobackups"`. Запуск вручную: `python scripts/extra/backup_pull.py --dest "<папка>"`.
- Проверено 19–20.12.2026: старые архивы с `.env` удалены; новый архив `hermes-cfg-20261219-235149.tar.gz` (1 125 597 Б, 621 элемент, ~3.62 МБ распакованных данных) прошёл `backup_pull.py` — `verify: ... OK`, секретов в архиве нет; восстановление из архива в чистый каталог проверено (обязательные файлы на месте, `.env` отсутствует) — [12](12-scripts-runbook.md).
