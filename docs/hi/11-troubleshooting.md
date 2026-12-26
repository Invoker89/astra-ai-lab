# 11. Troubleshooting / आम समस्याएँ

## Model और agent

**«нарисуй …» कहने पर bot image के बजाय ASCII art भेजता है।**
- `~/.hermes/SOUL.md` में `image_generate` इस्तेमाल करने का नियम होना चाहिए (उदाहरण — [`configs/SOUL.example.md`](../../configs/SOUL.example.md))। `SOUL.md` बदलने के बाद **मौजूदा Telegram बातचीत पुराना system prompt cache कर लेती है** — bot को `/new` (या `/reset`) भेजें और request दोहराएँ; नई session नियम उठा लेती है (19.12.2026 को जाँचा: `/new` के बाद agent ने `tool_search`/`tool_describe` से `image_generate` ढूँढ़ा, HQ 1024×768 बनाया और Telegram में photo भेजी)। यह भी देखें कि `local-sd` plugin enabled है और `/sd/status` → `ready: true`।

**Bot अजीब जवाब देता है: `[OUT-OF-BAND USER MESSAGE …]` दोहराता है, tool call की जगह कच्चा JSON `{"tool":"web_search",...}` print करता है.**
- `huihui-ai Qwen3-14B abliterated` («Универсал 14B») active है। इसका tool-calling कमज़ोर है। «Умный универсал» (GPT-OSS-20B MXFP4) पर switch करें:
  ```sh
  python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"
  ```
- 14B को agent/Telegram tasks के लिए इस्तेमाल न करें; सिर्फ़ साधारण chat के लिए।

**Bot/agent के जवाब बहुत धीमे (1.5–4 मिनट)।**
- यह GPT-OSS-20B agent की खासियत है: ज़्यादातर समय छिपे reasoning tokens और generation में जाता है (NPU prefill 150–400 tok/s, decode 6–11 tok/s)। `gateway.log` में `response ready: ... time=... api_calls=...` और `/data/local/tmp/hexserver.log` में `prompt eval time`/`eval time` जाँचें।
- **तेज़ी (20.12.2026 को मापी गई):**
  - `~/.hermes/config.yaml` में `agent.reasoning_effort: low` (`hermes config set agent.reasoning_effort low`, फिर gateway restart): «Ответь одним словом: ок» पर model 336 के बजाय 17–38 tokens बनाता है; tool-call test 75.7 से 41.0 s (balanced) हो गया, tool-calling correctness बनी रही। medium पर वापस: `hermes config unset agent.reasoning_effort` + gateway restart। अगर जटिल tool-call quality गिरे तो `medium` करें या `low` सिर्फ़ साधारण chat के लिए रखें।
  - `/data/local/tmp/hex-server-generic.sh` में `GGML_HEXAGON_POWER_MODE=burst` (`balanced` के बजाय) + NPU server restart: decode 10.9 tok/s बनाम 6–8, prefill 409 बनाम 357 tok/s, warm API reply 2 s (restart के बाद पहला request ठंडे 8853-token prefill के लिए ~20–25 s), warm tool-call test 5.7 s। test के बाद battery 31.3 °C, thermal zone ~42.8 °C — गर्मी पर नज़र रखें; battery बचाने के लिए `balanced`/`power_saver` पर लौटें।
  - gateway/llama-server restart के बाद पहला request हमेशा धीमा होता है (ठंडा KV cache); उसी/मिलते-जुलते context में अगले requests तेज़ होते हैं।
- विकल्प: «Быстрый универсал» (Qwen3-30B-A3B Q2_K) slot, पर tests में «बुद्धि» कम और RAM भी कम; GPT-OSS मुख्य रखा गया है।
- एक साथ भारी tasks (SDXL, कई agent cron) न चलाएँ — NPU एक ही है।

**`switch` के बाद gateway अस्थायी रूप से unavailable / Telegram 1–2 मिनट जवाब नहीं देता।**
- Normal है: switch 45 s में होता है, फिर helper NPU server और gateway restart करता है (~1–2 मिनट)। `helper /status` में `job.stage=done`, `gateway=200` का इंतज़ार करें। बार-बार switch न करें।

**Model deploy के बाद tablet hang हो गया/reboot हो गया।**
- risky deploys पर `bootloop_guard.py` पास रखें; safe config — GPT-OSS-20B या Qwen3-30B-A3B। ctx जाँचें: **कम से कम 64K**, RAM कम हो तो बहुत बड़े KV-cache वाले models न रखें।
- Reboot के बाद `/data/local/tmp/npu-active.conf` जाँचें (`su -c cat ...`)।

**`gateway.log` में error `No module named 'nemo_relay'`।**
- Relay runtime की warning, हमारी build में harmless; Telegram/tools पर असर नहीं।

## Telegram

**`ConnectError('All connection attempts failed')`, `ReadError`, `RECORD_LAYER_FAILURE`, `All connection attempts failed`.**
- `api.telegram.org` तक पहुँच नहीं: Shadow Link (LinkNET/WARP), `tun0`, `curl ... https://api.telegram.org/` → `302` होना चाहिए — जाँचें। देखें [09](09-shadow-link-and-network.md)। Network लौटने पर gateway खुद polling ठीक कर लेगा।

**Bot चुप है, पर polling «healthy»।**
- `TELEGRAM_ALLOWED_USERS` (आपकी numeric id), कि आप इसी bot को लिख रहे हैं, और `gateway.log` — `response ready` आ रहा है या नहीं — जाँचें। Model व्यस्त हो सकती है (Vision/SDXL/दूसरी request)।

**Bot बनाई गई files नहीं भेजता — उनका content text में paste कर देता है, नाम बना लेता है या सिर्फ़ path लिखता है।**
- Telegram transport कोई भी file भेज सकता है (`MEDIA:/absolute/path` reply में या `hermes send -t telegram "MEDIA:/..."`), पर GPT-OSS-20B और Qwen3-Coder अक्सर text नियम नहीं मानते: नाम बना लेते हैं (`first.txt`), content paste करते हैं, या «отправлено» लिखते हैं पर कुछ attach नहीं होता। इसलिए deterministic tool **`telegram_send_file`** लगाया गया है — plugin [`scripts/plugin-telegram-send/`](../../scripts/plugin-telegram-send/) (`~/.hermes/plugins/telegram-send/`, `plugins.enabled` में `telegram-send`): agent असली absolute paths के साथ इसे call करता है, tool खुद `hermes send` से documents भेजता है और असली `{"ok": true/false}` लौटाता है; secrets (`.env`, keys, keystore) refuse होते हैं।
- `SOUL.md` (उदाहरण: [`configs/SOUL.example.md`](../../configs/SOUL.example.md)) में नियम: «files भेजो» पर पहले exact paths ढूँढें (`ls`), फिर `telegram_send_file` call करें (tool list में न दिखे तो `tool_search`/`tool_describe` से ढूँढें) `paths` array के साथ, और success सिर्फ़ `ok: true` पर बताएँ। SOUL/plugin बदलने के बाद मौजूदा session पुराना prompt cache करता है — bot को **`/new`** भेजें और request दोहराएँ।
- जाँचें: `hermes plugins list | grep telegram-send` → enabled; `hermes tools list --platform telegram | grep telegram_send` → enabled. हाथ से: `hermes send -t telegram "MEDIA:/data/data/com.termux/files/home/.hermes/tmp/test.txt"` (`Sent to telegram home channel` आना चाहिए, file document के रूप में आती है)।
- Tool ने `ok: false` लौटाया तो reply में असली कारण होगा (file नहीं मिली, खाली है, >50 MB — Telegram Bot API document limit, network/VPN error)। Secrets (`.env`, keys, keystore) tool या MEDIA से न भेजें। API server (8642) non-image `MEDIA:` tags inline नहीं करता — files के लिए Telegram/tool इस्तेमाल करें।

**शुरू होते समय `ModuleNotFoundError: telegram` / `apscheduler` / `aiolimiter`।**
- Hermes venv में Telegram dependencies install नहीं हैं। देखें [05](05-telegram-bot.md)।

**`hermes plugins enable ...` / `hermes` `uv sync` और `psutil @ git+https://github.com/...` पर fail: Git executable not found.**
- Environment में git नहीं है, जो `uv` को psutil build करने के लिए चाहिए। `git` install करें (`pkg install git`) या user plugins हाथ से enable करें: `~/.hermes/config.yaml` में `plugins.enabled` में key जोड़ें (जैसे `image_gen/local-sd`) और gateway restart करें। ऐसा करने पर plugin `hermes plugins validate` पास करता है और load होता है।

## Vision

**Vision धीमा (50–90 s) या request के दौरान main bot unavailable।**
- भारी main LLM के साथ normal है: proxy उसे रोकता है, NPU पर VLM उठाता है, फिर main model वापस लाता है (~30 s)। अगर main हल्की (7–8B) है और `MemAvailable >= 7 GB`, तो VLM resident हो सकता है और तेज़ जवाब देता है।

**Vision timeout / 8083 पर connection refused।**
- जाँचें कि `vision-proxy.py` चल रहा है (`ps`, `curl http://127.0.0.1:8083/v1/models`), helper 9120 ज़िंदा है, logs `~/.hermes/logs/vision-proxy.log`, `/data/local/tmp/vision-npu.log`। पक्का करें कि `auxiliary.vision.base_url = http://127.0.0.1:8083/v1` और `timeout: 900`।

**VLM 8084 पर start नहीं होता।**
- `~/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf` और `mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` मौजूद हैं या नहीं जाँचें, और हाथ से `su -c 'sh /data/local/tmp/start-vlm-npu.sh'` चलाकर log `/data/local/tmp/vision-npu.log` देखें। `llama-b12977/lib` की Hexagon libraries चाहिए।

## Image generation

**`/sd/status` में `ready: false`, `image_generate` unavailable।**
- `~/.hermes/sd/` में files जाँचें (`sd-cli-vkhex`, `sd_turbo.safetensors`, `sdxl_turbo_fp16.safetensors`, `RealESRGAN_x4plus.pth`, `vk/`)। Permissions: `sd-cli-vkhex` 755, बाकी 644, owner — Termux user।
- बदलाव के बाद helper restart करें; `curl http://127.0.0.1:9120/sd/status` और `~/.hermes/logs/npu-helper.log` जाँचें।

**`vk::Queue::submit: ErrorDeviceLost` / `[E] ... VAE decode`.**
- हमेशा `--vae-tiling` इस्तेमाल करें (helper पहले से pass करता है)। सीधा 1024×1024 generate न करें — HQ इस्तेमाल करें (base ≤768 + Real-ESRGAN)। Real-ESRGAN tile = 128।

**`sd-cli` को Vulkan0 नहीं दिखता / libvulkan load होने पर crash।**
- `LD_LIBRARY_PATH=~/.hermes/sd/vk:$PREFIX/lib`, `VK_ICD_FILENAMES`/`VK_DRIVER_FILES` `~/.hermes/sd/vk/freedreno_icd.json` पर हैं या नहीं, और JSON में `library_path` असली path `.../vk/libvulkan_freedreno.so` की ओर इंगित करता है या नहीं — जाँचें। `vk/*.so` पर permissions 755 (Android partition पर x-bit की ज़रूरत हो सकती है)।

**SDXL hang हो गया/model generation के बाद वापस नहीं आ रहा।**
- Helper `adb shell pkill -f 'bin/llama-server'` के ज़रिए 8080 पर `llama-server` रोकता है और `/data/local/tmp/hex-server-generic.sh` उठाता है। पक्का करें कि device locally ADB से उपलब्ध है (`127.0.0.1:5555` या helper का root तरीका), `hex-server-generic.sh` file मौजूद है, `/status` में `npu_health: true` है। NPU को हाथ से restart: `su -c 'sh /data/local/tmp/hex-server-generic.sh'`।

**Error «Апскейлер Real-ESRGAN (x4plus) не найден».**
- `RealESRGAN_x4plus.pth` को `~/.hermes/sd/` में रखें (x2/x2plus नहीं — वे supported नहीं हैं)।

## Browser, terminal, agent

**`browser_exec` पर Chromium crash (`platform_shared_memory_region_posix.cc`, exit -5)।**
- `TMPDIR` नहीं है। Gateway/helper के environment में `TMPDIR=$PREFIX/tmp` set करें (हमारी build में helper और `restart_gateway.py`/autostart इसे set करते हैं)। `config.yaml` में `browser.executable_path` जाँचें।

**Tool log में `process_manage: command not found` या ऐसा ही कुछ।**
- Agent कोई ऐसी wrapper call करने की कोशिश कर रहा है जो मौजूद नहीं है/`terminal` में command में गलती हुई है; आमतौर पर यह अकेली घटना होती है। अंतिम जवाब और `session` logs देखें।

**`image_generate` tool agent के schema में नहीं दिखता।**
- `local-sd` plugin `plugins.enabled` में नहीं है या कोई भी SD model ready नहीं है (`/sd/status` → `ready: false`)। Models install करने के बाद gateway restart करें। जाँच: `hermes plugins list | grep local-sd`, `hermes tools list --platform api_server`।

## Cron

**Task trigger नहीं होती।**
- Gateway चल रहा होना चाहिए (`hermes cron status` → `Gateway is running`, ताज़ा heartbeat)। `hermes cron list` जाँचें (पूरी हुई one-time tasks active list से गायब हो जाती हैं) और `hermes cron runs <id>`/`executions.db`। ~1 मिनट के tick का ध्यान रखें।

**Agent वाली cron task hang है/फ़ालतू काम कर रही है।**
- Agent पर GPT-OSS धीमा है; जटिल वाक्यों से दर्जनों calls हो सकती हैं। Reminders और notifications के लिए no-agent cron (`--script ... --no-agent`) या `hermes send -t telegram` इस्तेमाल करें।

## अन्य

**Reboot के बाद कुछ शुरू नहीं हुआ।**
- `/data/local/tmp/hermes-boot-service.log`, `~/.hermes/logs/autostart.log` जाँचें; Termux permissions (battery/autostart), `/data/adb/service.d/99-hermes-autostart.sh`, `boot-runner.sh` मौजूद हैं या नहीं।

**Bot कहता है कि battery level नहीं पढ़ सकता (`/sys/class/power_supply` पर Permission denied)।**
- Termux से बिना root `/sys/class/power_supply` पढ़ना वाकई denied है, पर tablet में root है: सही command है `su -c 'dumpsys battery'` (fields `level`, `status` 2=charging/3=discharging/4=not charging/5=full, `temperature` दसवें °C में); cooling mode — `su -c 'settings get system fan_state_of_mode'` (0 fast, 1 balanced)। यह अब `SOUL.md` के "Device status" नियम (जिसके लिए `/new` चाहिए) और morning digest `morning_digest.sh` (21.12.2026 से) में है: line "Батарея: …% (charging), 31.2 °C; зарядка: да/нет" और "Охлаждение: …"।

**Memory कम पड़ रही है (OOM)।**
- `/status` में `MemAvailable` देखें; SDXL+Vision+भारी agent tasks एक साथ न चलाएँ; ज़रूरत हो तो हल्के model पर switch करें (Qwen3-30B — कम RAM, 7–8B — और हल्का)। 12 GB swap मदद करता है, पर धीमा है।

**Model/slot rollback करना है।**
- `python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"` (या दूसरा slot)। आख़िरी रास्ते के तौर पर `~/.hermes/npu-active.conf` में `SOURCE` हाथ से ठीक करें और helper/NPU server restart करें।

## बॉट के बर्ताव की ठीक-ठाक (26.12.2026)

**बॉट «नहीं समझता», `process_manage poll` भेजता है और सिस्टम नोटिफ़िकेशन पर «Understood.» लिखता है।**
- वजह: मॉडल `terminal.timeout=2000` देता था; Hermes (600 सेकंड की सीमा) कमांड को background प्रोसेस बना देता था, फिर मॉडल उसे poll करता और `[IMPORTANT: Background process ...]` / `[INTERNAL NOTIFICATION ...]` संदेशों का जवाब देता था। ठीक किया: `TERMINAL_MAX_FOREGROUND_TIMEOUT=2400` (`autostart.sh`/`npu-helper.py`/`restart_gateway.py`) और `SOUL.md` में नियम (timeout न दें; सिस्टम नोटिफ़िकेशन का जवाब न दें; `ls -alh` की जगह `ls -1`)। `/new` के बाद जाँचा: `terminal ls -1` बिना timeout, 25.9 सेकंड में जवाब (2 API कॉल), कोई background या फ़ालतू संदेश नहीं। SOUL बदलने पर `/new` भेजें।
- नोट: b13721 में `GGML_HEXAGON_POWER_MODE=performance` अब मान्य नहीं (burst पर गिरता है); लॉन्चर में अब साफ़ `burst`, KV `-ctk f16 -ctv q8_0`, `ngram-mod` 16/24/64 और आधिकारिक prebuilt b13721 — देखें [03](03-models-and-npu-helper.md#engine-acceleration-2026-12-26)।

**बॉट कहता है «फ़ाइल नहीं मिली» / ग़लत फ़ाइल भेजता है (जैसे `install.log`)।**
- `telegram_send_file` अब फ़ाइल न मिलने पर `similar_files` (उसी फ़ोल्डर की 6 तक मिलती-जुलती फ़ाइलें) और `hint` लौटाता है; `SOUL.md` कहता है कि नज़दीकी असली फ़ाइलें भेजें और सटीक नाम बताएं। उदाहरण: `~/` में `install.log` नहीं है, पर `hermes-install.log`, `chromium-install.log`, `hermes-install2.log` हैं।
- `/storage/emulated/0` की फ़ाइलें पहले Termux home में कॉपी करें (`su -c 'cat /storage/emulated/0/...' > ~/file`), फिर `telegram_send_file` से भेजें। सीक्रेट फ़ाइलें अब भी मना हैं।

**`/sdcard` / `/storage/emulated/0`: बॉट टर्मिनल में Permission denied.**
- Termux यूज़र को storage-permission नहीं है (`~/storage` नहीं)। root से करें: `su -c 'ls -la /storage/emulated/0/'` (आख़िर में स्लैश से डिरेक्टरी का कंटेंट; बिना स्लैश `ls /sdcard` सिर्फ़ सिमलिंक दिखाता है)।
