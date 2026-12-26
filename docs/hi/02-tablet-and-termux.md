# 02. टैबलेट, root, Termux और ऑटोस्टार्ट

## 1. फ़र्मवेयर, root और OTA

काम करती कॉन्फ़िगरेशन:

- फ़र्मवेयर **11.0.8MR1**, Android 16 (SDK 36), arm64-v8a; OTA अपडेट **जानबूझकर बंद** हैं (11.0.8MR1 से ऊपर अपडेट न करें — NPU/root कॉन्फ़िगरेशन इसी पर जाँची गई है)।
- Root: **Magisk 31.1** (पैच किया गया `init_boot`, स्थायी root)।

OTA पैकेज बंद करना (root/shell):

```sh
pm disable-user --user 0 com.zte.zdm
pm disable-user --user 0 com.zte.zdmdaemon
pm disable-user --user 0 com.zte.zdmdaemon.install
```

> अगर पक्का नहीं है तो OTA पैकेज बंद न करें: यह हमारी कॉन्फ़िगरेशन की सिर्फ़ एक सलाह है, ताकि अपडेट से root/NPU न टूटें।

Root की ज़रूरत इनके लिए है:
- `/data/local/tmp` से `llama-server`/`sd-cli` चलाने और Hexagon DSP तक पहुँचने के लिए (`libcdsprpc.so`, `ADSP_LIBRARY_PATH`);
- Termux के होम फ़ोल्डर (`/data/data/com.termux/files/home/.hermes/models/...`) से GGUF पढ़ने के लिए, `/data/local/tmp` वाले प्रोसेस द्वारा (`su` के ज़रिए);
- रीबूट के बाद Termux के ऑटोस्टार्ट के लिए (`/data/adb/service.d/99-hermes-autostart.sh`)।

## 2. Termux और बेसिक पैकेज

Termux **Play Store से नहीं** इंस्टॉल करें (वहाँ का वर्ज़न पुराना है):
- GitHub releases: `termux-app_v0.119.0-beta.3+apt-android-7-github-debug_arm64-v8a.apk` (या नया);
- या F-Droid।

पहली बार चलाने पर:

```sh
termux-setup-storage          # разрешить доступ к файлам (для APK/моделей при желании)
pkg update -y && pkg upgrade -y
pkg install -y python clang cmake ninja git curl wget openssl-tool termux-api
```

ब्राउज़र के लिए (`browser_exec` in Hermes):

```sh
pkg install x11-repo -y
pkg install -y chromium
# проверить:
chromium-browser --version
```

इमेज बनाने/चलाने के लिए (Vulkan turnip, शेडर):

```sh
pkg install -y shaderc glslang spirv-tools spirv-headers vulkan-loader mesa-vulkan-icd-freedreno python-pillow
```

> `sd-cli` के लिए turnip बंडल की बहाली [08-image-generation.md](08-image-generation.md) में बताई गई है। Vision/LLM NPU के लिए इसकी ज़रूरत नहीं।

Android अनुमतियाँ:
- Settings → Apps → Termux → Battery → **Unrestricted** (वरना Android बैकग्राउंड प्रोसेस को दबा देता है)।
- वहीं «Autostart» / «Background activity» चालू करें (ZTE/nubia में AutoLaunch मैनेजर होता है)।
- `termux-wake-lock` CPU/नेटवर्क को बैकग्राउंड में बनाए रखता है (`autostart.sh` में इस्तेमाल होता है)।

## 3. डायरेक्टरी स्ट्रक्चर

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

## 4. रीबूट के बाद ऑटोस्टार्ट

दो स्तर इस्तेमाल होते हैं:

1. **Magisk `service.d`**: `/data/adb/service.d/99-hermes-autostart.sh` (टेम्पलेट — [`scripts/99-hermes-autostart.sh`](../../scripts/99-hermes-autostart.sh))।
   - `sys.boot_completed=1` का इंतज़ार करता है, फिर Termux के CE स्टोरेज की उपलब्धता (`run-as com.termux ls ~/.hermes`);
   - Termux न चल रहा हो तो उसे शुरू करता है (`monkey -p com.termux ... LAUNCHER`);
   - Termux की ओर से `/data/data/com.termux/files/home/.hermes/boot-runner.sh` चलाता है;
   - होम स्क्रीन पर लौट आता है।
2. **`~/.hermes/boot-runner.sh`** (Termux से चलता है) ये शुरू करता है:
   - `termux-wake-lock`;
   - बैकग्राउंड में `npu-helper.py` (पोर्ट 9120);
   - बैकग्राउंड में `vision-proxy.py` (पोर्ट 8083);
   - Hermes gateway (`hermes gateway run`, लॉग `~/.hermes/logs/gateway.log` में);
   - ज़रूरत हो तो `/data/local/tmp/npu-active.conf` के आधार पर NPU-सर्वर (`su -c 'sh /data/local/tmp/hex-server-generic.sh'` के ज़रिए)।
3. **Reboot के बाद VPN:** `autostart.sh` `tun0` जाँचता है; tunnel न हो तो `shadow_auto_connect.sh` चलाता है — Shadow Link खोलता है, «Подключить» दबाता है (अगर button दिखे), और `tun0` + `api.telegram.org` से `302` का इंतज़ार करता है। ZTE पर `LinkNetBootReceiver` को AutoLaunch block कर सकता है, इसलिए UI fallback ज़्यादा भरोसेमंद है। पैकेज `io.github.ewenloy.byedpixtg` AutoLaunch whitelist (`autoLaunch.db`, `autolaunch_cache`) में जोड़ा गया है।

`service.d` की इंस्टॉलेशन (root):

```sh
adb push scripts/99-hermes-autostart.sh /data/local/tmp/99-hermes-autostart.sh
adb shell su -c 'cp /data/local/tmp/99-hermes-autostart.sh /data/adb/service.d/99-hermes-autostart.sh && chmod 755 /data/adb/service.d/99-hermes-autostart.sh'
```

ऑटोस्टार्ट डीबग करने के लिए `/data/local/tmp/hermes-boot-service.log` और `~/.hermes/logs/autostart.log` देखें।

## 5. ADB से PC पर पोर्ट फ़ॉरवर्ड करना

USB से जुड़े होने पर `adb devices` का सीरियल नंबर इस्तेमाल करें (स्क्रिप्ट्स के एनवायरनमेंट में `export ADB_SERIAL=...` अक्सर ज़्यादा सुविधाजनक होता है):

```sh
adb -s <SERIAL> forward tcp:19120 tcp:9120   # helper
adb -s <SERIAL> forward tcp:18080 tcp:8080   # LLM NPU
adb -s <SERIAL> forward tcp:18642 tcp:8642   # Hermes API
adb -s <SERIAL> forward tcp:18083 tcp:8083   # vision-proxy
adb -s <SERIAL> forward tcp:18084 tcp:8084   # VLM NPU (когда запущен)
```

जाँच: `curl -s http://127.0.0.1:19120/status` से helper का JSON आना चाहिए।

## 6. काम की आदतें

- रीबूट के बाद जाँचें: `tun0` (Shadow Link), `curl -s http://127.0.0.1:9120/status`, `curl -s http://127.0.0.1:8080/health`, `curl -s http://127.0.0.1:8642/health`।
- दो NPU मॉडल एक साथ न चलाएँ (Vision स्वैप helper के ज़रिए खुद करता है)।
- खाली RAM का मार्जिन रखें; `MemAvailable < 1 GB` होने पर OOM/प्रोसेस का मारा जाना हो सकता है।
