# 12. Порядок установки, запуска и использования скриптов (runbook)

Этот документ — единая шпаргалка: **какой скрипт куда положить, от кого запускать, в каком порядке и как проверить**. Подробности по каждому компоненту — в соответствующих главах.

## 0. Кто где работает

| Где | Кто | Что запускает |
|---|---|---|
| Планшет, Termux (u0_a486) | пользователь Termux | `npu-helper.py` (9120), `vision-proxy.py` (8083), Hermes (`hermes gateway run`, 8642/Telegram/cron), `model_control.py`, `restart_gateway.py`, `chat_api.py`, `hermes send` |
| Планшет, `su` (root) / `/data/local/tmp` | root/shell | `hex-server-generic.sh` (LLM на 8080), `start-vlm-npu.sh` / `stop-vlm-npu.sh` (VLM на 8084), `/data/local/tmp/sd-hex/run-job.sh` (экспериментальный SD на NPU), `99-hermes-autostart.sh` (Magisk service.d) |
| ПК | пользователь ПК + `adb` | `watch_tunnel.py`, `bootloop_guard.py`, `t_sd_api.py`, `restart_gateway.py` (копируется на планшет), проброс `adb forward` |

Скрипты из `scripts/` не выполняются «прямо из репозитория» на планшете: их нужно один раз скопировать в указанные места (через `adb push` + `su -c cp/chown/chmod` или `cp` в Termux).

## 1. Первичная установка — порядок действий

### Шаг 1. Подготовка планшета (без скриптов)
Root/Magisk, Termux из F-Droid/GitHub, пакеты, батарея, Shadow Link (LinkNET/WARP) — см. [02](02-tablet-and-termux.md), [09](09-shadow-link-and-network.md).

### Шаг 2. Hermes Agent
```sh
bash scripts/hermes-install.sh          # выполнить в Termux (или скопировать на планшет и запустить оттуда)
hermes --version                         # ожидаем 0.23.x
```
Далее `hermes setup` / `~/.hermes/config.yaml` и `~/.hermes/.env` — см. [04](04-hermes-agent.md), [05](05-telegram-bot.md). **Gateway пока не запускаем** (сначала NPU/helper) или запускаем и потом перезапускаем через `restart_gateway.py`.

### Шаг 3. NPU-движок и модель (root)
1. Развернуть `/data/local/tmp/llama-b13721/` и библиотеки (libcdsprpc, OpenCL) — [03](03-models-and-npu-helper.md).
2. Положить конфиг активной модели:
   ```sh
   adb push configs/npu-active.example.conf /data/local/tmp/npu-active.conf
   adb shell su -c 'chmod 644 /data/local/tmp/npu-active.conf'
   ```
   (поправьте `MODEL` на реальный путь к `.gguf` в `~/.hermes/models/`).
3. Скопировать лаунчер и VLM-скрипты:
   ```sh
   adb push scripts/hex-server-generic.sh scripts/start-vlm-npu.sh scripts/stop-vlm-npu.sh /data/local/tmp/
   adb shell su -c 'chmod 755 /data/local/tmp/hex-server-generic.sh /data/local/tmp/start-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh'
   ```
4. Запустить и проверить LLM:
   ```sh
   adb shell su -c 'sh /data/local/tmp/hex-server-generic.sh'
   adb shell 'curl -s http://127.0.0.1:8080/health'   # {"status":"ok"}
   ```
   Лог: `/data/local/tmp/hexserver.log`.

### Шаг 4. npu-helper и скилл model-control (Termux)
1. Скопировать helper:
   ```sh
   # с ПК:
   adb push scripts/npu-helper.py /data/local/tmp/npu-helper.py
   # на планшете в Termux:
   cp /data/local/tmp/npu-helper.py ~/.hermes/scripts/npu-helper.py
   chmod 700 ~/.hermes/scripts/npu-helper.py
   ```
2. Скопировать скилл:
   ```sh
   mkdir -p ~/.hermes/skills/model-control
   cp /data/local/tmp/model_control.py /data/local/tmp/SKILL.md ~/.hermes/skills/model-control/  # файлы предварительно push-нуть с ПК
   ```
3. Запустить helper (Termux):
   ```sh
   setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &
   curl -s http://127.0.0.1:9120/status        # ok:true, gateway/npu/gateway поля
   ```
   С ПК: `adb forward tcp:19120 tcp:9120` → `curl -s http://127.0.0.1:19120/status`.
4. Проверить управление слотами:
   ```sh
   $PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py slots
   $PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py status
   ```
   Переключение — только `switch "<слот>"` (задержка 45 с, затем перезапуск NPU и gateway). Перед рискованной моделью — `bootloop_guard.py` (см. ниже).

### Шаг 5. Vision (опционально)
1. Скачать VLM-модели в `~/.hermes/vision/` — [07](07-vision.md).
2. Запустить прокси (Termux, после helper'а):
   ```sh
   setsid nohup python ~/.hermes/scripts/vision-proxy.py >> ~/.hermes/logs/vision-proxy.log 2>&1 < /dev/null &
   curl -s http://127.0.0.1:8083/v1/models
   ```
3. Проверить инструментом: `python /data/local/tmp/test_vision_tool.py` (через Hermes venv) — см. [07](07-vision.md).

### Шаг 6. Генерация изображений (опционально)
1. Развернуть `~/.hermes/sd/` (бинарник, модели, Real-ESRGAN, `vk/`) — [08](08-image-generation.md).
2. Перезапустить helper (после изменения `sd/`): `pkill -f npu-helper.py`, затем снова запустить (как в шаге 4).
3. Установить плагин:
   ```sh
   # скопировать scripts/plugin-local-sd/{plugin.yaml,__init__.py} в ~/.hermes/plugins/image_gen/local-sd/
   hermes config set image_gen.provider local-sd
   # добавить "image_gen/local-sd" в plugins.enabled в config.yaml (вручную/через ruamel, если hermes plugins enable падает на git)
   ```
4. Перезапустить gateway (см. шаг 7) и проверить:
   ```sh
   curl -s http://127.0.0.1:9120/sd/status     # ready:true
   hermes plugins list | grep -A1 local-sd       # enabled
   # тест инструмента Hermes:
   $PREFIX/lib/hermes-agent/venv/bin/python /data/local/tmp/test_image_tool.py "red apple, studio light" square
   ```

### Шаг 7. Hermes gateway (Termux)
```sh
setsid nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 < /dev/null &
# проверка:
curl -s http://127.0.0.1:8642/health
grep -a 'Connected to Telegram' ~/.hermes/logs/gateway.log | tail -n 1
echo "Тест" | hermes send -t telegram
```
После любых изменений `.env`/`config.yaml`/плагинов используйте [`restart_gateway.py`](../scripts/restart_gateway.py): скопируйте на планшет (`adb push scripts/restart_gateway.py /data/local/tmp/`) и запустите в Termux `python /data/local/tmp/restart_gateway.py` — он дождётся остановки старого gateway, поднимет новый и покажет health (ожидаем 200 за ~20–60 с).

### Шаг 8. Автозапуск после перезагрузки (root)
1. `boot-runner`: скопировать [`scripts/boot-runner.example.sh`](../scripts/boot-runner.example.sh) в `~/.hermes/boot-runner.sh` (Termux, chmod 755) — он поднимает NPU-сервер, helper, vision-proxy и gateway.
2. `99-hermes-autostart.sh`: скопировать в `/data/adb/service.d/` (root, chmod 755) — см. [02](02-tablet-and-termux.md#4-автозапуск-после-перезагрузки).
3. Проверить после перезагрузки логи: `/data/local/tmp/hermes-boot-service.log`, `~/.hermes/logs/boot-runner.log`, `~/.hermes/logs/autostart.log`.

## 2. Порядок запуска после перезагрузки

1. Android загрузился → Shadow Link поднял VPN (LinkNET/WARP; проверьте `tun0`).
2. Magisk service.d → `99-hermes-autostart.sh` → `boot-runner.sh`:
   1) `termux-wake-lock`;
   2) (опционально) `su -c 'sh /data/local/tmp/hex-server-generic.sh'` → ждём `8080/health`;
   3) `npu-helper.py` (9120);
   4) `vision-proxy.py` (8083);
   5) `hermes gateway run` (8642; Telegram + cron).
3. Проверка: `curl 127.0.0.1:9120/status` → `ok`, `gateway: 200`, `npu_health: true`; `grep 'Connected to Telegram' gateway.log` свежий.

## 3. Ежедневные сценарии

| Сценарий | Что делать |
|---|---|
| Сменить модель | `model_control.py switch "<слот>"` → подождать 45 с + 1–2 мин (NPU + gateway перезапускаются) → проверить `/status` и Telegram polling в логе. Рискованную модель — под `bootloop_guard.py` |
| Перезапустить только gateway | `python /data/local/tmp/restart_gateway.py` (Termux) |
| Перезапустить helper | `pkill -f '/npu-helper.py'; setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &` |
| Перезапустить NPU-LLM | `su -c 'sh /data/local/tmp/hex-server-generic.sh'`; проверка `curl 127.0.0.1:8080/health` |
| Напоминание/уведомление | `echo "текст" \| hermes send -t telegram` или no-agent cron (`hermes cron create ... --script ... --no-agent --deliver telegram`) — см. [06](06-cron-and-notifications.md) |
| Проверить генерацию картинок | `curl 127.0.0.1:9120/sd/status`; с ПК `python scripts/extra/t_sd_api.py 512 512 "prompt"`; при ошибке — `~/.hermes/logs/sd-gen-*.log` |
| Проверить Vision | `curl 127.0.0.1:8083/v1/models`; тест `test_vision_tool.py` (в Hermes venv) |
| Наблюдение за туннелем (ПК) | `adb forward tcp:19120 tcp:9120`, затем `python scripts/watch_tunnel.py` (лог `tunnel_watch.log`, снимки диагностики при сбое; `WATCH_HOURS=0` — постоянно, задача `AstraAILabTunnelWatch`) |
| Healthcheck одной командой | на планшете: `python scripts/extra/healthcheck.py`; на ПК после `adb forward`: `python scripts/extra/healthcheck.py --pc` |
| VPN keeper вручную | `bash ~/.hermes/scripts/vpn_keeper.sh; echo rc=$?` (молчит при норме, лог `~/.hermes/logs/vpn_keeper.log`; cron `vpn-keeper` каждые 5 мин) |
| Dial-over/тест Hermes API | `python /data/local/tmp/chat_api.py "привет"` (или путь к файлу с промптом) |

## 4. Вспомогательные скрипты и их место

| Скрипт | Куда положить | Кто/чем запускает | Когда |
|---|---|---|---|
| [`scripts/hermes-install.sh`](../scripts/hermes-install.sh) | любой каталог Termux | `bash hermes-install.sh` (Termux) | один раз при установке Hermes |
| [`scripts/hex-server-generic.sh`](../scripts/hex-server-generic.sh) | `/data/local/tmp/` | `su -c 'sh ...'` или boot-runner | старт/перезапуск LLM на NPU (8080) |
| [`scripts/npu-helper.py`](../scripts/npu-helper.py) | `~/.hermes/scripts/` | `python ...` (Termux, в фоне) | после NPU-сервера; постоянно |
| [`scripts/model-control/model_control.py`](../scripts/model-control/model_control.py) + `SKILL.md` | `~/.hermes/skills/model-control/` | `$PREFIX/bin/python ... slots/status/switch` или скилл агента | смена модели, просмотр слотов |
| [`scripts/start-vlm-npu.sh`](../scripts/start-vlm-npu.sh) / [`stop-vlm-npu.sh`](../scripts/stop-vlm-npu.sh) | `/data/local/tmp/` | helper/vision-proxy автоматически; вручную `su -c 'sh ...'` | Vision на NPU (8084); вручную для отладки |
| [`scripts/vision-proxy.py`](../scripts/vision-proxy.py) | `~/.hermes/scripts/` | `python ...` (Termux, в фоне) | после helper'а; постоянно при Vision |
| [`scripts/plugin-local-sd/`](../scripts/plugin-local-sd/) | `~/.hermes/plugins/image_gen/local-sd/` | Hermes загружает сам (плагин) | после установки SD-моделей; включается в config |
| [`scripts/restart_gateway.py`](../scripts/restart_gateway.py) | `/data/local/tmp/` или `~/.hermes/scripts/` | `python ...` (Termux) | после правок config/.env/плагинов |
| [`scripts/boot-runner.example.sh`](../scripts/boot-runner.example.sh) | `~/.hermes/boot-runner.sh` | `99-hermes-autostart.sh` (root → run-as Termux) | при каждой загрузке |
| [`scripts/99-hermes-autostart.sh`](../scripts/99-hermes-autostart.sh) | `/data/adb/service.d/` | Magisk service.d (root) | при каждой загрузке |
| [`scripts/watch_tunnel.py`](../scripts/watch_tunnel.py) | ПК | `python scripts/watch_tunnel.py` | фоновый мониторинг (по желанию) |
| [`scripts/bootloop_guard.py`](../scripts/bootloop_guard.py) | ПК | `python scripts/bootloop_guard.py --safe-conf ... --safe-mark ...` | перед рискованной сменой модели |
| [`scripts/extra/t_sd_api.py`](../scripts/extra/t_sd_api.py) | ПК (при `adb forward 19120→9120`) | `python scripts/extra/t_sd_api.py W H "prompt"` | проверка `/sd/generate` |
| [`scripts/extra/chat_api.py`](../scripts/extra/chat_api.py) | `/data/local/tmp/` | `python /data/local/tmp/chat_api.py ...` (Termux) | проверка Hermes API 8642 без Telegram |
| [`scripts/extra/test_vision_tool.py`](../scripts/extra/test_vision_tool.py) | `/data/local/tmp/` | Hermes venv Python | проверка `vision_analyze` |
| [`scripts/extra/test_image_tool.py`](../scripts/extra/test_image_tool.py) | `/data/local/tmp/` | Hermes venv Python | проверка `image_generate`/плагина local-sd |
| [`scripts/extra/shadow_auto_connect.sh`](../scripts/extra/shadow_auto_connect.sh) | `~/.hermes/scripts/` | `autostart.sh` (Termux, `su` для UI/tun0) | автоподключение VPN Shadow Link после перезагрузки |
| [`scripts/extra/pack-vk.sh`](../scripts/extra/pack-vk.sh) | Termux (одноразово) | `bash pack-vk.sh` | упаковка turnip-бандла `vk/` для SD |
| [`scripts/extra/run-job.sh`](../scripts/extra/run-job.sh) | `/data/local/tmp/sd-hex/` | админом/helper'ом | только для экспериментального SD на NPU |
| [`scripts/extra/healthcheck.py`](../scripts/extra/healthcheck.py) | Termux или ПК | `python healthcheck.py` / `python healthcheck.py --pc` | быстрая проверка всего стека |
| [`scripts/extra/vpn_keeper.sh`](../scripts/extra/vpn_keeper.sh) | `~/.hermes/scripts/` | no-agent cron `vpn-keeper` (`*/5 * * * *`) | контроль `tun0` + Telegram API, переподключение VPN |
| [`scripts/extra/run_watch_tunnel.example.cmd`](../scripts/extra/run_watch_tunnel.example.cmd) | ПК (рядом с `watch_tunnel.py`) | Планировщик Windows / вручную | постоянный монитор туннеля (пример лаунчера) |

## 5. Важные предостережения

- **Секреты** (`.env`, ключи, keystore) не копируйте в `/data/local/tmp` (доступно shell-пользователю) и не коммитьте.
- Скрипты под `su` (`hex-server-generic.sh`, `start-vlm-npu.sh`, `run-job.sh`) запускайте только из доверенных источников; после правок проверяйте `chmod 755` / владельца.
- `bootloop_guard.py` требует заранее подготовленный `safe_npu_active.conf` (например, с GPT-OSS-20B) и работающий ADB; держите его под рукой перед экспериментами.
- Не запускайте два переключения модели или SD-генерацию + SDXL одновременно с Vision-свопом: NPU один, возможны гонки и OOM.
- После перезагрузки Android без разблокировки экрана CE-хранилище Termux может быть недоступно — `99-hermes-autostart.sh` ждёт разблокировку; проверяйте `/data/local/tmp/hermes-boot-service.log`.

## 6. Проверка и восстановление из автобэкапа

Архив `~/.hermes/backups/hermes-cfg-*.tar.gz` не содержит секретов (`.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`). Проверка восстановления в чистый каталог (Termux):

```sh
F=$(ls -t ~/.hermes/backups/hermes-cfg-*.tar.gz | head -1)
T=$(mktemp -d)
tar xzf "$F" -C "$T"
ls "$T/.hermes/config.yaml" "$T/.hermes/SOUL.md" "$T/.hermes/scripts/npu-helper.py" "$T/.hermes/cron/jobs.json"
find "$T/.hermes" -maxdepth 2 \( -name '.env' -o -name 'api_server_key.txt' -o -name 'hf_token.txt' -o -name 'dashboard_token.txt' \)   # должно быть пусто
rm -rf "$T"
```

На ПК: `python scripts/extra/backup_pull.py --dest "<папка>"` скачивает новые архивы и печатает `verify: <архив> members=... bytes=... OK` (или `SECRETS FOUND` / `MISSING=...` с кодом 1). Секреты `.env`/ключи после восстановления конфигов из архива нужно положить вручную из защищённого хранилища. Проверено 20.12.2026 на архиве `hermes-cfg-20261219-235149.tar.gz` (621 элемент, ~3.62 МБ, секретов нет, обязательные файлы на месте).
