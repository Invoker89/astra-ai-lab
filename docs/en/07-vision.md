# 07. Vision: Qwen3-VL-2B on the NPU + Proxy Swap

Vision in Hermes is the `vision_analyze` tool (image + question → text answer). It calls an OpenAI-compatible endpoint from `auxiliary.vision` in `config.yaml`. In our lab, this is a **local VLM Qwen3-VL-2B** on the Hexagon NPU with a smart proxy that, when needed, frees the NPU from the main LLM and brings it back afterwards.

## Components

| Component | Path / Port |
|---|---|
| VLM GGUF Q4_K_M (~1.1 GB) | `~/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf` |
| mmproj Q8_0 (~0.45 GB) | `~/.hermes/vision/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` |
| VLM launcher on the NPU | `/data/local/tmp/start-vlm-npu.sh` (port **8084**, ctx 8192, `--no-mmproj-offload`) |
| Stop VLM | `/data/local/tmp/stop-vlm-npu.sh` |
| Proxy for Hermes | `~/.hermes/scripts/vision-proxy.py` (port **8083**) |
| Swap via helper | `POST http://127.0.0.1:9120/vision/acquire` and `/vision/release` |

## Models

Download to `~/.hermes/vision/` (HuggingFace; you can use the helper `/hf/download` with source=hf-mirror):

- `Qwen3-VL-2B-Instruct-Q4_K_M.gguf` (unsloth, ~1.1 GB) — the text-vision model;
- `mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` (ggml-org, ~0.45 GB) — the image projector.

## Scripts on the Device

```sh
adb push scripts/start-vlm-npu.sh /data/local/tmp/start-vlm-npu.sh
adb push scripts/stop-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh
adb shell su -c 'chmod 755 /data/local/tmp/start-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh'
```

`start-vlm-npu.sh` uses the same `/data/local/tmp/llama-b12977` as the main LLM and starts a second `llama-server` on 8084:

```sh
nohup ./bin/llama-server -m "$V/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf" \
  --mmproj "$V/.hermes/vision/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf" --no-mmproj-offload \
  -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 -c 8192 -t 6 --jinja \
  --host 127.0.0.1 --port 8084 -np 1 --load-mode none -ctk q8_0 -ctv q8_0 -fa on
```

Check: `curl -s http://127.0.0.1:8084/health`.

The proxy `vision-proxy.py` is placed in `~/.hermes/scripts/vision-proxy.py` and started in Termux:

```sh
setsid nohup python ~/.hermes/scripts/vision-proxy.py >> ~/.hermes/logs/vision-proxy.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:8083/v1/models
# {"object":"list","data":[{"id":"qwen3-vl-2b-instruct","object":"model"}]}
```

## How the Swap Works

In the helper, `VLM_MIN_AVAIL = 7.0 GB`:

- **Light main model** (Cyber 7B/8B, MemAvailable ≥ 7 GB): the helper keeps the VLM resident on the NPU (8084) → the proxy simply forwards the request; Vision is fast (~12–19 s).
- **Heavy main model** (GPT-OSS-20B / Qwen3-30B, MemAvailable ~3–5 GB): the VLM does not fit as a resident model. On a request, `vision-proxy.py`:
  1. checks `8084/health`; if the VLM is not running — calls `POST helper /vision/acquire` (stops the main LLM on 8080, waits for memory to be freed, starts the VLM on 8084, waits for health);
  2. proxies the chat request to the VLM (can take 10–90+ s depending on the image/load);
  3. calls `POST helper /vision/release` (stops the VLM, brings the main LLM back up from `npu-active.conf`, and waits for 8080 `/health`).

While a Vision request is in progress with a heavy main model, the **main LLM is unavailable** (regular text requests at that moment will get an error/timeout). After `release`, the gateway/bot continue working as usual.

## Hermes Configuration

```yaml
auxiliary:
  vision:
    provider: custom
    base_url: http://127.0.0.1:8083/v1
    model: qwen3-vl-2b-instruct
    api_key: local
    timeout: 900          # распознавание на свопе может быть долгим
```

`base_url` always points to the proxy on **8083**, not directly to 8084: the proxy itself decides whether the VLM is resident or needs a swap. The `vision` toolset must be enabled in `platform_toolsets.api_server` (it is enabled in our configuration).

## Verification

1. Via the Hermes `vision_analyze` tool (Hermes venv, script [`scripts/extra/test_vision_tool.py`](../../scripts/extra/test_vision_tool.py)):

```sh
/data/data/com.termux/files/usr/lib/hermes-agent/venv/bin/python /data/local/tmp/test_vision_tool.py
```

The script uses the test image `~/.hermes/images/vision-test.png` (you can draw one with the `make_vision_img2.py` script or upload your own) and calls `registry.dispatch("vision_analyze", {...})`.

Approximate result with GPT-OSS-20B active (measured 19.12.2026):

- **57.7 s** total: `acquire` ~6.1 s + VLM response ~19.1 s + `release` ~29.6 s;
- the answer is correct: "VISION TEST 42", a red square, a blue circle;
- after the test, the helper shows: GPT-OSS-20B active, gateway 200, NPU healthy, `vision_npu: false`.

2. Directly through the proxy:

```sh
curl -s http://127.0.0.1:8083/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3-vl-2b-instruct","messages":[{"role":"user","content":"Что на картинке? Опиши кратко."}],"max_tokens":64}'
```

(for an image you need a base64 data URL or a path supported by llama-server — see `scripts/extra/test_vision_tool.py`).

## Limitations

- Qwen3-VL-2B is a 2B-class model: it handles simple questions well (text, shapes, colors, objects), but may get confused by fine details and long reasoning.
- With a heavy LLM, every Vision request is a full NPU stop/start cycle (~40–60 s of overhead).
- If the VLM does not start — check `/data/local/tmp/vision-npu.log` and `/data/local/tmp/llama-b12977/lib` (libcdsprpc and others), as well as the helper's `/status` (`vision_npu`).
- On CPU (fallback `~/.hermes/llama-cpu`, port 8084 without the NPU), Vision works but is very slow (3–4+ minutes per image) and uses a lot of RAM; use it only as an emergency option.
