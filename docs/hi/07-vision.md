# 07. Vision: NPU पर Qwen3-VL-2B + proxy-swap

Hermes में Vision — `vision_analyze` tool (image + question → text answer)। यह `config.yaml` में `auxiliary.vision` से OpenAI-compatible endpoint call करता है। हमारी lab में यह **Hexagon NPU पर local VLM Qwen3-VL-2B** है, एक smart proxy के साथ जो ज़रूरत पड़ने पर NPU को main LLM से खाली करता है और बाद में उसे वापस ले आता है।

## कंपोनेंट्स

| Component | Path / port |
|---|---|
| VLM GGUF Q4_K_M (~1.1 GB) | `~/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf` |
| mmproj Q8_0 (~0.45 GB) | `~/.hermes/vision/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` |
| NPU पर VLM launcher | `/data/local/tmp/start-vlm-npu.sh` (port **8084**, ctx 8192, `--no-mmproj-offload`) |
| VLM रोकना | `/data/local/tmp/stop-vlm-npu.sh` |
| Hermes के लिए proxy | `~/.hermes/scripts/vision-proxy.py` (port **8083**) |
| helper के ज़रिए swap | `POST http://127.0.0.1:9120/vision/acquire` और `/vision/release` |

## Models

`~/.hermes/vision/` में download करें (HuggingFace; helper `/hf/download` से source=hf-mirror के साथ भी कर सकते हैं):

- `Qwen3-VL-2B-Instruct-Q4_K_M.gguf` (unsloth, ~1.1 GB) — text-vision model;
- `mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` (ggml-org, ~0.45 GB) — image projector।

## Device पर scripts

```sh
adb push scripts/start-vlm-npu.sh /data/local/tmp/start-vlm-npu.sh
adb push scripts/stop-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh
adb shell su -c 'chmod 755 /data/local/tmp/start-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh'
```

`start-vlm-npu.sh` वही `/data/local/tmp/llama-b12977` इस्तेमाल करता है जो main LLM करती है, और 8084 पर दूसरा `llama-server` शुरू करता है:

```sh
nohup ./bin/llama-server -m "$V/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf" \
  --mmproj "$V/.hermes/vision/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf" --no-mmproj-offload \
  -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 -c 8192 -t 6 --jinja \
  --host 127.0.0.1 --port 8084 -np 1 --load-mode none -ctk q8_0 -ctv q8_0 -fa on
```

जाँच: `curl -s http://127.0.0.1:8084/health`।

Proxy `vision-proxy.py` को `~/.hermes/scripts/vision-proxy.py` में रखा जाता है और Termux में चलाया जाता है:

```sh
setsid nohup python ~/.hermes/scripts/vision-proxy.py >> ~/.hermes/logs/vision-proxy.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:8083/v1/models
# {"object":"list","data":[{"id":"qwen3-vl-2b-instruct","object":"model"}]}
```

## Swap कैसे काम करता है

Helper में `VLM_MIN_AVAIL = 7.0 GB`:

- **हल्की main model** (Cyber 7B/8B, MemAvailable ≥ 7 GB): helper VLM को NPU पर resident रखता है (8084) → proxy सिर्फ़ request forward करता है, Vision तेज़ (~12–19 s)।
- **भारी main model** (GPT-OSS-20B / Qwen3-30B, MemAvailable ~3–5 GB): resident VLM fit नहीं होता। Request पर `vision-proxy.py`:
  1. `8084/health` check करता है; अगर VLM चालू नहीं है — `POST helper /vision/acquire` call करता है (8080 पर main LLM रोकता है, memory खाली होने का इंतज़ार करता है, 8084 पर VLM शुरू करता है, health का इंतज़ार करता है);
  2. chat request को VLM पर proxy करता है (image/load के हिसाब से 10–90+ s लग सकते हैं);
  3. `POST helper /vision/release` call करता है (VLM रोकता है, `npu-active.conf` से main LLM उठाता है और 8080 `/health` का इंतज़ार करता है)।

जब भारी main model के साथ Vision request चल रही हो, तब **main LLM उपलब्ध नहीं रहती** (उस समय normal text requests को error/timeout मिलेगा)। `release` के बाद gateway/bot सामान्य रूप से काम करते रहते हैं।

## Hermes configuration

```yaml
auxiliary:
  vision:
    provider: custom
    base_url: http://127.0.0.1:8083/v1
    model: qwen3-vl-2b-instruct
    api_key: local
    timeout: 900          # распознавание на свопе может быть долгим
```

`base_url` हमेशा proxy **8083** की ओर इंगित करता है, सीधे 8084 की ओर नहीं: proxy खुद तय करता है कि resident VLM है या swap। `vision` toolset `platform_toolsets.api_server` में enabled होना चाहिए (हमारी configuration में enabled है)।

## जाँच

1. Hermes tool `vision_analyze` के ज़रिए (Hermes venv, script [`scripts/extra/test_vision_tool.py`](../../scripts/extra/test_vision_tool.py)):

```sh
/data/data/com.termux/files/usr/lib/hermes-agent/venv/bin/python /data/local/tmp/test_vision_tool.py
```

Script test image `~/.hermes/images/vision-test.png` लेता है (`make_vision_img2.py` script से बना सकते हैं या अपनी upload करें) और `registry.dispatch("vision_analyze", {...})` call करता है।

GPT-OSS-20B active होने पर लगभग परिणाम (मापन 19.12.2026):

- कुल **57.7 s**: `acquire` ~6.1 s + VLM answer ~19.1 s + `release` ~29.6 s;
- जवाब सही: «VISION TEST 42», लाल square, नीला circle;
- test के बाद helper: active GPT-OSS-20B, gateway 200, NPU healthy, `vision_npu: false`।

2. सीधे proxy के ज़रिए:

```sh
curl -s http://127.0.0.1:8083/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3-vl-2b-instruct","messages":[{"role":"user","content":"Что на картинке? Опиши кратко."}],"max_tokens":64}'
```

(चित्र के लिए base64 data URL या llama-server द्वारा supported path चाहिए — देखें `scripts/extra/test_vision_tool.py`)।

## सीमाएँ

- Qwen3-VL-2B — 2B class का model: आसान सवालों (text, shapes, colors, objects) में अच्छा है, पर बारीक details और लंबी reasoning में उलझ सकता है।
- भारी LLM के साथ हर Vision request NPU के stop/start का पूरा cycle है (~40–60 s overhead)।
- अगर VLM शुरू न हो — `/data/local/tmp/vision-npu.log` और `/data/local/tmp/llama-b12977/lib` (libcdsprpc आदि) जाँचें, और helper का `/status` (`vision_npu`) भी।
- CPU पर (fallback `~/.hermes/llama-cpu`, port 8084 बिना NPU) Vision काम करता है, पर बहुत धीमा (एक image पर 3–4+ मिनट) और बहुत RAM लेता है; सिर्फ़ emergency विकल्प के रूप में इस्तेमाल करें।
