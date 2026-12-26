# 02. Планшет, root, Termux и автозапуск

## 1. Прошивка, root и OTA

Рабочая конфигурация:

- Прошивка **11.0.8MR1**, Android 16 (SDK 36), arm64-v8a; обновления OTA **намеренно отключены** (не обновляйте выше 11.0.8MR1 — конфигурация NPU/root проверена именно на ней).
- Root: **Magisk 31.1** (пропатченный `init_boot`, постоянный root).

Отключение OTA-пакетов (root/shell):

```sh
pm disable-user --user 0 com.zte.zdm
pm disable-user --user 0 com.zte.zdmdaemon
pm disable-user --user 0 com.zte.zdmdaemon.install
```

> Не отключайте OTA-пакеты, если не уверены: это лишь рекомендация из нашей конфигурации, чтобы обновление не сломало root/NPU.

Root нужен для:
- запуска `llama-server`/`sd-cli` из `/data/local/tmp` и доступа к Hexagon DSP (`libcdsprpc.so`, `ADSP_LIBRARY_PATH`);
- чтения GGUF из Termux-домашней папки (`/data/data/com.termux/files/home/.hermes/models/...`) процессом из `/data/local/tmp` (через `su`);
- автозапуска Termux после перезагрузки (`/data/adb/service.d/99-hermes-autostart.sh`).

## 2. Termux и базовые пакеты

Установите Termux **не из Play Store** (версия оттуда устарела):
- GitHub releases: `termux-app_v0.119.0-beta.3+apt-android-7-github-debug_arm64-v8a.apk` (или новее);
- либо F-Droid.

Первый запуск:

```sh
termux-setup-storage          # разрешить доступ к файлам (для APK/моделей при желании)
pkg update -y && pkg upgrade -y
pkg install -y python clang cmake ninja git curl wget openssl-tool termux-api
```

Для браузера (`browser_exec` в Hermes):

```sh
pkg install x11-repo -y
pkg install -y chromium
# проверить:
chromium-browser --version
```

Для сборки/запуска картинок (Vulkan turnip, шейдеры):

```sh
pkg install -y shaderc glslang spirv-tools spirv-headers vulkan-loader mesa-vulkan-icd-freedreno python-pillow
```

> Восстановление turnip-бандла для `sd-cli` описано в [08-image-generation.md](08-image-generation.md). Для Vision/LLM NPU этого не требуется.

Разрешения Android:
- Настройки → Приложения → Termux → Батарея → **Без ограничений** (иначе Android душит фоновые процессы).
- Там же разрешите «Автозапуск» / «Работа в фоне» (у ZTE/nubia есть менеджер AutoLaunch).
- `termux-wake-lock` держит CPU/сеть в фоне (используется в `autostart.sh`).

## 3. Структура каталогов

```
/data/data/com.termux/files/home/
├── .hermes/
│   ├── .env                    # секреты (chmod 600): токены, API-ключ, allowed users
│   ├── config.yaml             # конфиг Hermes (не коммитить: dashboard-секреты!)
│   ├── api_server_key.txt      # ключ API-сервера (читается скриптами)
│   ├── scripts/                # npu-helper.py, vision-proxy.py, autostart.sh, ...
│   ├── skills/model-control/   # скилл управления слотами (model_control.py + SKILL.md)
│   ├── plugins/image_gen/local-sd/  # плагин локальной генерации картинок
│   ├── models/                 # GGUF-модели LLM (8 файлов)
│   ├── vision/                 # Qwen3-VL-2B GGUF + mmproj
│   ├── sd/                     # sd-cli-vkhex, safetensors, RealESRGAN, vk/
│   ├── images/                 # сгенерированные картинки (img_*.png)
│   ├── logs/                   # gateway.log, npu-helper.log, vision-proxy.log, ...
│   └── cron/                   # jobs.json, executions.db, output/
└── sd.cpp/build/bin/           # (историческое место; актуальный бинарник ~/.hermes/sd/sd-cli-vkhex)
/data/local/tmp/
├── llama-b13721/               # main llama.cpp b13721 (1.2.0-dev, Snapdragon Android); llama-b12977/ kept for VLM/fallback
├── npu-active.conf             # активная модель (MODEL, CTX, ALIAS, NAME, EXTRA_ARGS)
├── npu-active-hermes.conf      # резервный конфиг
├── hex-server-generic.sh       # лаунчер llama-server на NPU (читает npu-active.conf)
├── start-vlm-npu.sh / stop-vlm-npu.sh  # VLM на NPU (порт 8084)
└── sd-hex/                     # экспериментальный SD-движок на NPU (опционально)
```

## 4. Автозапуск после перезагрузки

Используются два уровня:

1. **Magisk `service.d`**: `/data/adb/service.d/99-hermes-autostart.sh` (шаблон — [`scripts/99-hermes-autostart.sh`](../scripts/99-hermes-autostart.sh)).
   - ждёт `sys.boot_completed=1`, затем доступность CE-хранилища Termux (`run-as com.termux ls ~/.hermes`);
   - запускает Termux, если он не запущен (`monkey -p com.termux ... LAUNCHER`);
   - от имени Termux запускает `/data/data/com.termux/files/home/.hermes/boot-runner.sh`;
   - возвращает домашний экран.
2. **`~/.hermes/boot-runner.sh`** (запускается от Termux) поднимает:
   - `termux-wake-lock`;
   - `npu-helper.py` (порт 9120) в фоне;
   - `vision-proxy.py` (порт 8083) в фоне;
   - Hermes gateway (`hermes gateway run` с логом в `~/.hermes/logs/gateway.log`);
   - при необходимости — запуск NPU-сервера по `/data/local/tmp/npu-active.conf` (через `su -c 'sh /data/local/tmp/hex-server-generic.sh'`).
3. **VPN после перезагрузки:** `autostart.sh` проверяет `tun0`; если туннеля нет, запускает `shadow_auto_connect.sh` — открывает Shadow Link, нажимает «Подключить» (если кнопка есть), ждёт `tun0` и ответ `302` от `api.telegram.org`. На ZTE `LinkNetBootReceiver` может блокироваться AutoLaunch, поэтому UI-фолбэк надёжнее. Пакет `io.github.ewenloy.byedpixtg` добавлен в AutoLaunch whitelist (`autoLaunch.db`, `autolaunch_cache`).

Установка `service.d` (root):

```sh
adb push scripts/99-hermes-autostart.sh /data/local/tmp/99-hermes-autostart.sh
adb shell su -c 'cp /data/local/tmp/99-hermes-autostart.sh /data/adb/service.d/99-hermes-autostart.sh && chmod 755 /data/adb/service.d/99-hermes-autostart.sh'
```

Для отладки автозапуска смотрите `/data/local/tmp/hermes-boot-service.log` и `~/.hermes/logs/autostart.log`.

## 5. Закрепление портов на ПК через ADB

При подключении по USB используйте серийный номер из `adb devices` (часто удобнее `export ADB_SERIAL=...` в окружении скриптов):

```sh
adb -s <SERIAL> forward tcp:19120 tcp:9120   # helper
adb -s <SERIAL> forward tcp:18080 tcp:8080   # LLM NPU
adb -s <SERIAL> forward tcp:18642 tcp:8642   # Hermes API
adb -s <SERIAL> forward tcp:18083 tcp:8083   # vision-proxy
adb -s <SERIAL> forward tcp:18084 tcp:8084   # VLM NPU (когда запущен)
```

Проверка: `curl -s http://127.0.0.1:19120/status` должен вернуть JSON helper'а.

## 6. Полезные привычки

- После перезагрузки проверьте: `tun0` (Shadow Link), `curl -s http://127.0.0.1:9120/status`, `curl -s http://127.0.0.1:8080/health`, `curl -s http://127.0.0.1:8642/health`.
- Не запускайте две NPU-модели одновременно (Vision своп делает это сам через helper).
- Держите запас свободной RAM; при `MemAvailable < 1 ГБ` возможны OOM/убийства процессов.
