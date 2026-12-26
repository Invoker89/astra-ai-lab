# 04. Hermes Agent की इंस्टॉलेशन और सेटअप

## 1. Termux में इंस्टॉलेशन

हमारी कॉन्फ़िगरेशन में Hermes Agent **NousResearch की APT-रिपॉज़िटरी (canary)** से इंस्टॉल है:

```sh
bash scripts/hermes-install.sh
```

स्क्रिप्ट [`scripts/hermes-install.sh`](../../scripts/hermes-install.sh):

- GPG की और APT सोर्स `https://hermes-assets.nousresearch.com/releases/termux/canary` जोड़ती है;
- पैकेज `hermes-agent` इंस्टॉल करती है (हमारे बिल्ड में — **v0.23.6+canary.20261204T064749Z**, venv Python 3.14.6, `$PREFIX/lib/hermes-agent/`);
- अगर रिपॉज़िटरी उपलब्ध न हो, तो Termux के लिए Hermes Agent के आधिकारिक निर्देश इस्तेमाल करें।

जाँच:

```sh
hermes --version
hermes --help | head -30
```

> लॉग में `ModuleNotFoundError: No module named 'nemo_relay'` (Relay runtime) चेतावनी दिख सकती है — हमारे बिल्ड में यह हानिरहित है और gateway/टूल्स पर असर नहीं डालती।

## 2. Hermes का पहली बार सेटअप

`hermes setup` चलाएँ (या [`configs/config.example.yaml`](../../configs/config.example.yaml) के आधार पर `~/.hermes/config.yaml` हाथ से बनाएँ):

```sh
hermes setup
```

**custom (OpenAI-संगत) endpoint** चुनें:

- Base URL: `http://127.0.0.1:8080/v1` (NPU पर लोकल `llama-server`);
- Model: `gpt-oss-20b-mxfp4` (सक्रिय मॉडल का अलियास, देखें `npu-active.conf`);
- API key: कोई भी खाली नहीं होने वाली वैल्यू (जैसे `local`), लोकल सर्वर उसे जाँचता नहीं।

कम से कम काम करने वाला `~/.hermes/config.yaml` (बिना dashboard सीक्रेट के!):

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

> **अपना असली `config.yaml` कभी पब्लिश न करें:** पहली बार `hermes dashboard` चलाने पर Hermes `dashboard.basic_auth` सेक्शन जोड़ता है जिसमें `password_hash` और `secret` होते हैं। रिपॉज़िटरी में यह जानबूझकर नहीं है।

एनवायरनमेंट वेरिएबल (`~/.hermes/.env`, `chmod 600`) — देखें [`configs/env.example`](../../configs/env.example):

```sh
API_SERVER_KEY=<длинная случайная строка>
TELEGRAM_BOT_TOKEN=<токен из @BotFather>
TELEGRAM_ALLOWED_USERS=<ваш numeric user id>
TELEGRAM_HOME_CHANNEL=<ваш numeric chat id / user id для ЛС>
```

API-सर्वर की की `~/.hermes/api_server_key.txt` में रखना भी सुविधाजनक है (सहायक स्क्रिप्ट `chat_api.py`, `restart_gateway.py` इसे इस्तेमाल करती हैं; फ़ॉर्मैट — बस की वाली एक लाइन; अगर लाइन `KEY=` से शुरू होती है तो स्क्रिप्ट्स उसका ध्यान रखती हैं)।

## 3. Gateway और सेवाएँ शुरू करना

टैबलेट पर शुरू करने का क्रम (आम तौर पर यह सब `boot-runner.sh` करता है, [02](02-tablet-and-termux.md) देखें):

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

जाँच:

```sh
curl -s http://127.0.0.1:9120/status | python -m json.tool | head -40
curl -s -H "Authorization: Bearer $API_SERVER_KEY" http://127.0.0.1:8642/v1/models
tail -n 20 ~/.hermes/logs/gateway.log
```

### PC से gateway रीस्टार्ट करना

[`scripts/restart_gateway.py`](../../scripts/restart_gateway.py) पुराने `hermes gateway run` को साफ़-सुथरा रोकता है, पोर्ट 8642 खाली होने का इंतज़ार करता है, नया शुरू करता है और health=200 का इंतज़ार करता है (~20–60 सेकंड)। Termux से चलाएँ:

```sh
python /data/local/tmp/restart_gateway.py
```

(स्क्रिप्ट टैबलेट पर कॉपी करें: `adb push scripts/restart_gateway.py /data/local/tmp/`; Termux `/data/local/tmp` पढ़ सकता है।)

## 4. एजेंट के टूल्स

API-सर्वर के टूलसेट देखें/चालू/बंद करें (इसे Telegram और `chat_api.py` इस्तेमाल करते हैं):

```sh
hermes tools list --platform api_server
hermes tools enable --platform api_server browser web
hermes tools disable --platform api_server some_toolset
```

हमारी कॉन्फ़िगरेशन में चालू हैं: `browser` (Chromium), `clarify`, `code_execution`, `connections`, `cronjob`, `delegation`, `file`, `image_gen`, `memory`, `session_search`, `skills`, `terminal`, `todo`, `tts`, `vision`, `web`। MCP-सर्वर बंद हैं (RAM बचाने के लिए)।

खास बातें:

- **Browser:** `TMPDIR=$PREFIX/tmp` चाहिए (Hermes/helper इसे खुद सेट करते हैं)। इसके बिना Chromium `platform_shared_memory_region_posix.cc` / exit -5 के साथ क्रैश होता है।
- **`approvals.mode: "off"`** — एजेंट टूल्स बिना पुष्टि के चलाता है; Telegram में सिर्फ़ आपका user id अनुमत है (`TELEGRAM_ALLOWED_USERS`)।
- **`delegate_task`/`execute_code`/`tts`/`image_gen`** तभी उपलब्ध हैं जब मौजूदा मॉडल की प्रोफ़ाइल में चालू हों (स्लॉट बदलते समय helper खुद प्रोफ़ाइल लागू करता है, देखें [03](03-models-and-npu-helper.md))।
- **Dynamic tool schema** `image_generate` के लिए सिर्फ़ तब दिखता है जब `local-sd` प्लगइन चालू हो और helper कम से कम एक तैयार SD मॉडल बताए (`/sd/status` → `ready: true`)। मॉडल इंस्टॉल करने के बाद gateway रीस्टार्ट करें।

## 5. API के ज़रिए लोकल चैट

[`scripts/extra/chat_api.py`](../../scripts/extra/chat_api.py) `~/.hermes/api_server_key.txt` की की के साथ Hermes API (8642) पर रिक्वेस्ट भेजता है:

```sh
python /data/local/tmp/chat_api.py "Привет! Кто ты?"
# или передать путь к файлу с промптом:
python /data/local/tmp/chat_api.py /data/local/tmp/prompt.txt
```

स्क्रिप्ट में टाइमआउट 420 सेकंड है; एजेंट पर GPT-OSS-20B 1.5–4 मिनट में जवाब देता है।

## 6. Dashboard

`127.0.0.1:9119` पर dashboard:

```sh
hermes dashboard --no-open --host 127.0.0.1 --port 9119
```

PC से: `adb forward tcp:19119 tcp:9119` और `http://127.0.0.1:19119` खोलें। एक्सेस basic-auth से सुरक्षित है, लॉगिन/पासवर्ड Hermes जनरेट करता है और `config.yaml` (`dashboard.basic_auth`) में रखता है — **इन्हें पब्लिश न करें**।

## 7. एजेंट की रफ़्तार और बर्ताव (26.12.2026)

- `auxiliary.title_generation.enabled: false` + `model_upgrade_enabled: false`: सेशन-टाइटल के लिए पीछे से LLM कॉल बंद (पहले 30 सेकंड टाइमआउट होते थे और अकेला NPU स्लॉट घेरते थे)।
- `platform_toolsets.telegram`: 8 टूलसेट — `terminal`, `file`, `skills`, `web`, `vision`, `image_gen`, `telegram_send`, `cronjob` (14 टूल, स्कीमा 18.9 KB बनाम 19 टूल / 33 KB)।
- `tools.tool_search.enabled: "off"`: bridge टूल `tool_search`/`tool_describe`/`tool_call` हट गए; सभी 14 टूल (जिनमें `telegram_send_file`) मॉडल को सीधे दिखते हैं।
- `streaming.enabled: true`: Telegram में जवाब स्ट्रीम होकर आते हैं (draft/edit)।
- `kanban.dispatch_in_gateway: false`, `notify_in_gateway: false`: हर मिनट kanban डिस्पैचर नहीं चलता, लॉग में memory-pressure warning नहीं।
- `TERMINAL_MAX_FOREGROUND_TIMEOUT=2400` (env: `scripts/extra/autostart.sh`, `scripts/npu-helper.py`, `scripts/restart_gateway.py`): मॉडल का `timeout: 2000` अब कमांड को background प्रोसेस (`process_manage poll`) नहीं बनाता; `SOUL.md` में भी नियम है — `timeout` न दें (default 180 सेकंड) या ≤120।
- `SOUL.md` में और नियम: `/sdcard`/`/storage/emulated/0` सिर्फ़ `su -c '...'` से; फ़ाइल के सटीक नाम ही (फ़ाइल न मिलने पर `telegram_send_file` `similar_files` लौटाता है); `[IMPORTANT: ...]`/`[INTERNAL NOTIFICATION ...]` का जवाब न दें; योजना सुनाने के बजाय काम करें।
- `/new` के बाद माप (26.12.2026 15:36): प्रॉम्प्ट 9103 टोकन, ठंडा जवाब 15.7 सेकंड, `terminal ls -1` 0.2 सेकंड (background नहीं), दूसरा जवाब 8.7 सेकंड (98% कैश, 99 टोकन)। `SOUL.md`/प्लगइन बदलने के बाद पुराना सेशन पुराना प्रॉम्प्ट कैश रखता है — `/new` भेजें।
