# 02. Tablet, Root, Termux, and Autostart

## 1. Firmware, root, and OTA

Working configuration:

- Firmware **11.0.8MR1**, Android 16 (SDK 36), arm64-v8a; OTA updates are **intentionally disabled** (do not update above 11.0.8MR1 — the NPU/root configuration was verified on exactly this version).
- Root: **Magisk 31.1** (patched `init_boot`, permanent root).

Disabling OTA packages (root/shell):

```sh
pm disable-user --user 0 com.zte.zdm
pm disable-user --user 0 com.zte.zdmdaemon
pm disable-user --user 0 com.zte.zdmdaemon.install
```

> Do not disable the OTA packages unless you are sure: this is merely a recommendation from our configuration so that an update does not break root/NPU.

Root is needed for:
- launching `llama-server`/`sd-cli` from `/data/local/tmp` and accessing the Hexagon DSP (`libcdsprpc.so`, `ADSP_LIBRARY_PATH`);
- reading GGUF files from the Termux home folder (`/data/data/com.termux/files/home/.hermes/models/...`) by a process from `/data/local/tmp` (via `su`);
- autostarting Termux after a reboot (`/data/adb/service.d/99-hermes-autostart.sh`).

## 2. Termux and base packages

Install Termux **not from the Play Store** (the version there is outdated):
- GitHub releases: `termux-app_v0.119.0-beta.3+apt-android-7-github-debug_arm64-v8a.apk` (or newer);
- or F-Droid.

First launch:

```sh
termux-setup-storage          # разрешить доступ к файлам (для APK/моделей при желании)
pkg update -y && pkg upgrade -y
pkg install -y python clang cmake ninja git curl wget openssl-tool termux-api
```

For the browser (`browser_exec` in Hermes):

```sh
pkg install x11-repo -y
pkg install -y chromium
# проверить:
chromium-browser --version
```

For building/running images (Vulkan turnip, shaders):

```sh
pkg install -y shaderc glslang spirv-tools spirv-headers vulkan-loader mesa-vulkan-icd-freedreno python-pillow
```

> Restoring the turnip bundle for `sd-cli` is described in [08-image-generation.md](08-image-generation.md). This is not required for Vision/LLM NPU.

Android permissions:
- Settings → Apps → Termux → Battery → **Unrestricted** (otherwise Android throttles background processes).
- In the same place, allow "Autostart" / "Run in background" (ZTE/nubia has an AutoLaunch manager).
- `termux-wake-lock` keeps the CPU/network alive in the background (used in `autostart.sh`).

## 3. Directory structure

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

## 4. Autostart after reboot

Two levels are used:

1. **Magisk `service.d`**: `/data/adb/service.d/99-hermes-autostart.sh` (template — [`scripts/99-hermes-autostart.sh`](../../scripts/99-hermes-autostart.sh)).
   - waits for `sys.boot_completed=1`, then for the availability of Termux CE storage (`run-as com.termux ls ~/.hermes`);
   - launches Termux if it is not running (`monkey -p com.termux ... LAUNCHER`);
   - as the Termux user, runs `/data/data/com.termux/files/home/.hermes/boot-runner.sh`;
   - returns to the home screen.
2. **`~/.hermes/boot-runner.sh`** (run by Termux) starts:
   - `termux-wake-lock`;
   - `npu-helper.py` (port 9120) in the background;
   - `vision-proxy.py` (port 8083) in the background;
   - the Hermes gateway (`hermes gateway run` with logging to `~/.hermes/logs/gateway.log`);
   - if needed, the NPU server based on `/data/local/tmp/npu-active.conf` (via `su -c 'sh /data/local/tmp/hex-server-generic.sh'`).
3. **VPN after reboot:** `autostart.sh` checks `tun0`; if the tunnel is down, it runs `shadow_auto_connect.sh` — opens Shadow Link, taps "Connect" (if the button is present), and waits for `tun0` plus a `302` from `api.telegram.org`. On ZTE, `LinkNetBootReceiver` may be blocked by AutoLaunch, so the UI fallback is more reliable. The package `io.github.ewenloy.byedpixtg` is added to the AutoLaunch whitelist (`autoLaunch.db`, `autolaunch_cache`).

Installing `service.d` (root):

```sh
adb push scripts/99-hermes-autostart.sh /data/local/tmp/99-hermes-autostart.sh
adb shell su -c 'cp /data/local/tmp/99-hermes-autostart.sh /data/adb/service.d/99-hermes-autostart.sh && chmod 755 /data/adb/service.d/99-hermes-autostart.sh'
```

To debug autostart, check `/data/local/tmp/hermes-boot-service.log` and `~/.hermes/logs/autostart.log`.

## 5. Forwarding ports to the PC via ADB

When connected over USB, use the serial number from `adb devices` (it is often more convenient to `export ADB_SERIAL=...` in the scripts' environment):

```sh
adb -s <SERIAL> forward tcp:19120 tcp:9120   # helper
adb -s <SERIAL> forward tcp:18080 tcp:8080   # LLM NPU
adb -s <SERIAL> forward tcp:18642 tcp:8642   # Hermes API
adb -s <SERIAL> forward tcp:18083 tcp:8083   # vision-proxy
adb -s <SERIAL> forward tcp:18084 tcp:8084   # VLM NPU (когда запущен)
```

Check: `curl -s http://127.0.0.1:19120/status` should return the helper's JSON.

## 6. Useful habits

- After a reboot, check: `tun0` (Shadow Link), `curl -s http://127.0.0.1:9120/status`, `curl -s http://127.0.0.1:8080/health`, `curl -s http://127.0.0.1:8642/health`.
- Do not run two NPU models at the same time (the Vision swap does this itself via the helper).
- Keep a reserve of free RAM; if `MemAvailable < 1 GB`, OOM/process kills are possible.
