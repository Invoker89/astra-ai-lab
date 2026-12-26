# 03. GGUF मॉडल, NPU-इंजन और npu-helper

## 1. Hexagon NPU के लिए llama.cpp

पहले से बना **Snapdragon-बिल्ड llama.cpp b13721** इस्तेमाल होता है, जिसमें Hexagon HTP का सपोर्ट है (आर्काइव ~77 MB, अनपैक करने पर ~270 MB)।

मौजूदा मुख्य बिल्ड (26.12.2026 से) — आधिकारिक prebuilt **b13721** (`1.2.0-dev`, commit 9835ebd03, Snapdragon Android arm64, `https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-android-arm64-snapdragon.tar.gz`): आर्काइव में `llama-b13721/bin` और HTP v73–v85 वाला `lib` है। पुराना `llama-b12977` fallback और VLM (`start-vlm-npu.sh`) के लिए रखा है।

```sh
# 1) распаковать в /data/local/tmp/llama-b13721 (bin/llama-server, bin/llama-cli, lib/, ...)
#    (удобнее с ПК: adb push + root cp/chmod, т.к. Termux не пишет в /data/local/tmp)
adb push llama-b13721.tar.gz /data/local/tmp/
adb shell su -c 'cd /data/local/tmp && tar xzf llama-b13721.tar.gz && chmod -R a+rX /data/local/tmp/llama-b13721'

# 2) дополнить lib/ библиотеками Qualcomm (взять из Termux-пакетов/системы):
#    libcdsprpc.so, libOpenCL.so, libOpenCL_adreno.so  -> /data/local/tmp/llama-b13721/lib/
```

डिवाइस की जाँच:

```sh
adb shell 'cd /data/local/tmp/llama-b13721 && LD_LIBRARY_PATH=$PWD/lib ./bin/llama-cli --list-devices'
# ожидаем: HTP0: Hexagon (и опционально GPUOpenCL: Adreno 830)
```

### लॉन्चर `hex-server-generic.sh`

[`scripts/hex-server-generic.sh`](../../scripts/hex-server-generic.sh) `/data/local/tmp/npu-active.conf` पढ़ता है:

```sh
MODEL='/data/data/com.termux/files/home/.hermes/models/gpt-oss-20b-MXFP4.gguf'
CTX=65536
ALIAS='gpt-oss-20b-mxfp4'
NAME='GPT-OSS-20B MXFP4 (умный универсал)'
SOURCE='gpt-oss-20b-MXFP4.gguf'
EXTRA_ARGS='--spec-type ngram-mod --spec-ngram-mod-n-match 16 --spec-ngram-mod-n-min 24 --spec-ngram-mod-n-max 64'
```

और (root/shell से) चलाता है:

```sh
su -c 'sh /data/local/tmp/hex-server-generic.sh'
# внутри:
# ./bin/llama-server -m "$MODEL" -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 \
#   -c "$CTX" -t 6 --jinja --host 127.0.0.1 --port 8080 -np 1 \
#   --load-mode none -ctk f16 -ctv q8_0 -fa on $EXTRA_ARGS
```

जाँच: `curl -s http://127.0.0.1:8080/health`।

> **ज़रूरी:** Hermes के लिए न्यूनतम कॉन्टेक्स्ट — **64K** (`CTX=65536`)। इससे छोटा कॉन्टेक्स्ट एजेंट/टूल्स को तोड़ देता है। Hermes-4-14B के लिए कॉन्फ़िग में `EXTRA_ARGS='--rope-scaling yarn --rope-scale 1.6 --yarn-orig-ctx 40960'` रखा गया है (देखें `npu-active-hermes.conf`)।

### इंजन की रफ़्तार (26.12.2026)

| बदलाव | नतीजा (GPT-OSS-20B, ~500 टोकन प्रॉम्प्ट, temp=0) |
|---|---|
| b12977 की जगह आधिकारिक prebuilt **b13721** | continue: prefill **552→744 tok/s**, decode **16.5→17.6**; code 17.0→18.1; copy ×2 |
| KV `-ctk f16 -ctv q8_0` (K f16 / V q8_0) | prefill **+25%** (550→690 tok/s), decode वही। `f16/f16` भी तेज़ है पर **copy तोड़ देता है** (Hexagon FA बग); `q4_0/q4_0` शुरू में ही क्रैश |
| `--spec-type ngram-mod --spec-ngram-mod-n-match 16 --spec-ngram-mod-n-min 24 --spec-ngram-mod-n-max 64` | copy400: **131→166 tok/s** (3.8→3.1 सेकंड); सामान्य जनरेशन वही; default 24/48/64 और long 24/48/128 से बेहतर |
| `GGML_HEXAGON_POWER_MODE=burst` (साफ़ तौर पर; `performance` इस बिल्ड में नहीं है और burst पर गिर जाता है) | सबसे अच्छा; `high_performance`/`sustained_high_performance` −7%, `balanced` −17% |
| लंबा प्रॉम्प्ट 845 / 2457 / 4849 / 9659 टोकन | 764 / 912 / 878 / 801 tok/s (4.8k टोकन ≈ 5.5 सेकंड) |
| Adreno 830 OpenCL / CPU-only (llama-bench) | OpenCL pp512/tg64 111.5 / 3.3 tok/s; CPU-only pp256/tg32 30.8 / 10.4 tok/s; NPU तेज़ |
| **जाँचा और छोड़ा गया:** EAGLE-3 ड्राफ्ट (2–4× धीमा), `--n-cpu-moe` (prefill बहुत धीमा), `-ub 256`, `-b`, `-tb`, `-np 2` (अकेला), `--cache-reuse`, `MM_SELECT=2`, `OPPOLL=1`, `NHVX`, `-t 4/8`, CPU-affinity, `prio` | — |

अपडेट: आधिकारिक Snapdragon Android prebuilt `ggml-org/llama.cpp` releases (`https://github.com/ggml-org/llama.cpp/releases`) में मिलते हैं; नया `llama-b####-bin-android-arm64-snapdragon.tar.gz` `/data/local/tmp/llama-b####` में खोलें, लॉन्चर में `D=` बदलें और सर्वर रीस्टार्ट करें। पुराना फ़ोल्डर fallback के लिए रखें।

## 2. मॉडल और स्लॉट

फ़ाइलें `~/.hermes/models/` में रहती हैं। मौजूदा सेट (8 `.gguf`):

| फ़ाइल | स्लॉट / लेबल | मक़सद |
|---|---|---|
| `gpt-oss-20b-MXFP4.gguf` | **Умный универсал** (सक्रिय) | मुख्य एजेंट/Telegram मॉडल, 9/10 «अक्ल», RAM मार्जिन ~5 GB |
| `Qwen3-30B-A3B-Instruct-2507-Q2_K.gguf` | Быстрый универсал (दूसरा विकल्प) | वैकल्पिक यूनिवर्सल; एजेंट पर GPT-OSS से धीमा/कमज़ोर, RAM ~2.9 GB |
| `Huihui-Qwen3-Coder-30B-A3B-Instruct-abliterated.i1-Q2_K.gguf` | Мега кодер / तेज़ कोडर | कोड/टर्मिनल/वेब, सीमित टूल प्रोफ़ाइल |
| `Qwen3.5-9B-CyberSecurity-Abliterated.i1-Q4_K_M.gguf` | Кибербез | प्रोफ़ाइल: terminal, file, web, code_execution, memory, skills |
| `huihui-ai_Qwen3-14B-abliterated-Q4_K_M.gguf` | Универсал 14B | **सिर्फ़ साधारण चैट** (टूल्स ठीक से कॉल नहीं करता!) |
| `NousResearch_Hermes-4-14B-Q4_K_M.gguf` | Агент-резерв / Hermes | नेटिव Hermes-एजेंट, पूरी टूल प्रोफ़ाइल |
| `DeepSeek-Coder-V2-Lite-Instruct-Q2_K.gguf` | Быстрый резерв | कोड/टर्मिनल, सीमित प्रोफ़ाइल |
| `qwen2.5-0.5b-instruct-q4_k_m.gguf` | Тест 0.5B (smoke) | तेज़ smoke टेस्ट |

लेबल `~/.hermes/model_labels.json` में रहते हैं (17 एंट्री, पुरानी/हटाई गई फ़ाइलें भी शामिल — helper सिर्फ़ मौजूदा फ़ाइलें दिखाता है)। मॉडल डाउनलोड करने के लिए helper (`POST /hf/download`) या `~/.hermes/models/` में `curl -C -` इस्तेमाल कर सकते हैं।

## 3. npu-helper.py (पोर्ट 9120)

[`scripts/npu-helper.py`](../../scripts/npu-helper.py) — Termux में चलने वाला Python प्रोसेस (root नहीं)। यह:

- सक्रिय मॉडल संभालता है: `~/.hermes/npu-active.conf` में `SOURCE` लिखता है → `su` के ज़रिए `/data/local/tmp/npu-active.conf` में कॉपी करता है, NPU-सर्वर रीस्टार्ट करता है, 8080 पर `/health` जाँचता है और gateway 8642 के तैयार होने का इंतज़ार करता है;
- स्विचिंग का लॉग `~/.hermes/logs/model-switch.log` रखता है;
- `hermes tools enable/disable --platform api_server` के ज़रिए **टूल प्रोफ़ाइल** लागू करता है और gateway रीस्टार्ट करता है;
- Vision सेट करता है: `auxiliary.vision.base_url` हमेशा `http://127.0.0.1:8083/v1`, रेज़िडेंट VLM 8084 पर सिर्फ़ तब रखता है जब `MemAvailable >= 7 GB` हो (हल्का मुख्य मॉडल); वरना `/vision/acquire` और `/vision/release` के ज़रिए on-demand स्वैप;
- HF/HF-mirror/ModelScope/Ollama और सीधे URLs से डाउनलोड संभालता है (`/hf/*`);
- इमेज जनरेशन संभालता है (`/sd/*`, देखें [08](08-image-generation.md)); डिफ़ॉल्ट `SD_BIN=~/.hermes/sd/sd-cli-vkhex`, turnip एनवायरनमेंट `~/.hermes/sd/vk`।

### helper चलाना

```sh
export HOME=/data/data/com.termux/files/home PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:$PREFIX/bin/applets:$PATH"
mkdir -p "$HOME/.hermes/scripts" "$HOME/.hermes/logs"
cp scripts/npu-helper.py "$HOME/.hermes/scripts/npu-helper.py"
chmod 700 "$HOME/.hermes/scripts/npu-helper.py"
setsid nohup python "$HOME/.hermes/scripts/npu-helper.py" >> "$HOME/.hermes/logs/npu-helper.log" 2>&1 < /dev/null &
curl -s http://127.0.0.1:9120/status
```

PC से: `adb forward tcp:19120 tcp:9120` → `curl -s http://127.0.0.1:19120/status`।

helper के मुख्य एंडपॉइंट:

| मेथड/पाथ | मक़सद |
|---|---|
| `GET /status` | सक्रिय मॉडल, job, gateway, NPU health, मेमोरी, root, टूल प्रोफ़ाइल |
| `GET /models`, `GET /labels`, `POST /labels` | मॉडल और लेबल की सूची |
| `POST /deploy` `{file}` | मॉडल डिप्लॉय करें (ctx/मेमोरी की जाँच के साथ; `model_control.py` इस्तेमाल करें) |
| `POST /switch` / `model_control.py` | देरी के साथ स्विचिंग का सिनारियो |
| `GET /hf/models`, `/hf/files`, `POST /hf/download`, `GET /hf/download` | मॉडल खोजना/डाउनलोड करना (HF, hf-mirror, ModelScope, Ollama, URL) |
| `POST /vision/acquire`, `/vision/release` | NPU पर मुख्य LLM ↔ VLM का स्वैप |
| `/sd/status`, `POST /sd/generate`, `GET /sd/image?name=`, `POST /sd/delete` | इमेज जनरेशन (देखें [08](08-image-generation.md)) |

### टूल प्रोफ़ाइल (मॉडल बदलते समय)

डिफ़ॉल्ट प्रोफ़ाइल — सभी 16 API टूलसेट। अपवाद (helper में `TOOL_PROFILES` कॉन्स्टेंट):

- `huihui-qwen3-coder-30b-a3b-instruct-abliterated-q2-k` — terminal, file, code_execution, web, memory, todo, skills;
- `whiterabbitneo-2-5-qwen-2-5-coder-7b-obliterated-i1-q4-k-m` — terminal, file, web, code_execution, memory, skills;
- `huihui-ai-qwen3-14b-abliterated-q4-k-m` — memory, todo, session_search, web;
- `deepseek-coder-v2-lite-instruct-q2-k` — terminal, file, code_execution, web, memory, todo, skills;
- `qwen3-30b-a3b-instruct-2507-q2-k`, `hermes-4-14b` — सभी 16।

## 4. स्किल model-control

[`scripts/model-control/`](../../scripts/model-control/) को `~/.hermes/skills/model-control/` में कॉपी करें (फ़ाइलें Termux यूज़र की होनी चाहिए)।

Termux से इस्तेमाल:

```sh
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py slots
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py status
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"
```

क्या ध्यान रखें:

- `switch` स्विचिंग को **45 सेकंड बाद** के लिए शेड्यूल करता है (ताकि gateway रीस्टार्ट होने से पहले एजेंट/बॉट जवाब दे सके)। `--now` — तुरंत, सिर्फ़ साफ़ अनुरोध पर।
- Gateway लगभग 1 मिनट में रीस्टार्ट होता है; Telegram polling अपने-आप वापस आ जाता है (~20–60 सेकंड)।
- लगातार दो स्विच न चलाएँ।
- **बिना साफ़ अनुरोध के Telegram-बॉट/एजेंट कार्यों को «Универсал 14B» पर स्विच न करें** — देखें [11-troubleshooting.md](11-troubleshooting.md)।

## 5. Boot-loop से सुरक्षा (`bootloop_guard.py`)

प्रयोगात्मक/जोखिम भरे मॉडल से पहले (अनजान स्लॉट, बड़ा कॉन्टेक्स्ट):

1. सुरक्षित `npu-active.conf` तैयार करें (जैसे GPT-OSS-20B या Qwen3-30B के साथ) और उसे लोकल फ़ाइल `safe_npu_active.conf` में कॉपी करें।
2. PC पर [`scripts/bootloop_guard.py`](../../scripts/bootloop_guard.py) चलाएँ:

```sh
python bootloop_guard.py --safe-conf safe_npu_active.conf --safe-mark Qwen3-30B-A3B-Instruct-2507
```

अगर टैबलेट ADB से गायब हो जाए (हैंग/रीबूट) और 4 मिनट के अंदर लौट आए — तो स्क्रिप्ट `/data/local/tmp/npu-active.conf` को सुरक्षित फ़ाइल से वापस लौटा देती है। सफल डिप्लॉय के बाद guard बंद कर सकते हैं।
