# 03. GGUF Models, NPU Engine, and npu-helper

## 1. llama.cpp for Hexagon NPU

This uses a prebuilt **Snapdragon build of llama.cpp b13721** with Hexagon HTP support (archive ~77 MB, unpacked ~270 MB).

Current main build (since 2026-12-26) is the official prebuilt **b13721** (`1.2.0-dev`, commit 9835ebd03, Snapdragon Android arm64, `https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-android-arm64-snapdragon.tar.gz`): the archive contains `llama-b13721/bin` and `lib` with HTP v73–v85. The old `llama-b12977` is kept as fallback and for VLM (`start-vlm-npu.sh`).

```sh
# 1) распаковать в /data/local/tmp/llama-b13721 (bin/llama-server, bin/llama-cli, lib/, ...)
#    (удобнее с ПК: adb push + root cp/chmod, т.к. Termux не пишет в /data/local/tmp)
adb push llama-b13721.tar.gz /data/local/tmp/
adb shell su -c 'cd /data/local/tmp && tar xzf llama-b13721.tar.gz && chmod -R a+rX /data/local/tmp/llama-b13721'

# 2) дополнить lib/ библиотеками Qualcomm (взять из Termux-пакетов/системы):
#    libcdsprpc.so, libOpenCL.so, libOpenCL_adreno.so  -> /data/local/tmp/llama-b13721/lib/
```

Checking devices:

```sh
adb shell 'cd /data/local/tmp/llama-b13721 && LD_LIBRARY_PATH=$PWD/lib ./bin/llama-cli --list-devices'
# ожидаем: HTP0: Hexagon (и опционально GPUOpenCL: Adreno 830)
```

### Launcher `hex-server-generic.sh`

[`scripts/hex-server-generic.sh`](../../scripts/hex-server-generic.sh) reads `/data/local/tmp/npu-active.conf`:

```sh
MODEL='/data/data/com.termux/files/home/.hermes/models/gpt-oss-20b-MXFP4.gguf'
CTX=65536
ALIAS='gpt-oss-20b-mxfp4'
NAME='GPT-OSS-20B MXFP4 (умный универсал)'
SOURCE='gpt-oss-20b-MXFP4.gguf'
EXTRA_ARGS='--spec-type ngram-mod --spec-ngram-mod-n-match 16 --spec-ngram-mod-n-min 24 --spec-ngram-mod-n-max 64'
```

and launches (as root/shell):

```sh
su -c 'sh /data/local/tmp/hex-server-generic.sh'
# внутри:
# ./bin/llama-server -m "$MODEL" -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 \
#   -c "$CTX" -t 6 --jinja --host 127.0.0.1 --port 8080 -np 1 \
#   --load-mode none -ctk f16 -ctv q8_0 -fa on $EXTRA_ARGS
```

Check: `curl -s http://127.0.0.1:8080/health`.

> **Important:** the minimum context for Hermes is **64K** (`CTX=65536`). A smaller context breaks the agent/tools. For Hermes-4-14B, the config provides `EXTRA_ARGS='--rope-scaling yarn --rope-scale 1.6 --yarn-orig-ctx 40960'` (see `npu-active-hermes.conf`).

### Engine acceleration (2026-12-26)

| Change | Result (GPT-OSS-20B, ~500-token prompt, temp=0) |
|---|---|
| Official prebuilt **b13721** instead of b12977 | continue: prefill **552→744 tok/s**, decode **16.5→17.6**; code 17.0→18.1; copy ×2 |
| KV `-ctk f16 -ctv q8_0` (K f16 / V q8_0) | prefill **+25%** (550→690 tok/s), same decode. `f16/f16` gives the same prefill but **breaks copying** (Hexagon FA bug); `q4_0/q4_0` crashes at startup |
| `--spec-type ngram-mod --spec-ngram-mod-n-match 16 --spec-ngram-mod-n-min 24 --spec-ngram-mod-n-max 64` | copy400: **131→166 tok/s** (3.8→3.1 s); normal generation unchanged; better than default 24/48/64 and long 24/48/128 |
| `GGML_HEXAGON_POWER_MODE=burst` (explicit; `performance` is unknown to the build and falls back to burst) | best; `high_performance`/`sustained_high_performance` −7%, `balanced` −17% |
| Long prompt 845 / 2457 / 4849 / 9659 tokens | 764 / 912 / 878 / 801 tok/s (4.8k tokens ≈ 5.5 s) |
| Adreno 830 OpenCL / CPU-only (llama-bench) | OpenCL pp512/tg64 111.5 / 3.3 tok/s; CPU-only pp256/tg32 30.8 / 10.4 tok/s; NPU is faster |
| **Tested and rejected:** EAGLE-3 draft (2–4× slower), `--n-cpu-moe` (much worse prefill), `-ub 256`, `-b`, `-tb`, `-np 2` (single request), `--cache-reuse`, `MM_SELECT=2`, `OPPOLL=1`, `NHVX`, `-t 4/8`, CPU affinity, `prio` | — |

Updating: official Snapdragon Android prebuilts are published in `ggml-org/llama.cpp` releases (`https://github.com/ggml-org/llama.cpp/releases`); unpack a new `llama-b####-bin-android-arm64-snapdragon.tar.gz` into `/data/local/tmp/llama-b####`, change `D=` in the launcher and restart the server. Keep the old directory as a fallback.

## 2. Models and slots

The files live in `~/.hermes/models/`. Current set (8 `.gguf` files):

| File | Slot / label | Purpose |
|---|---|---|
| `gpt-oss-20b-MXFP4.gguf` | **Smart Universal** (active) | main agent/Telegram model, 9/10 "smartness", RAM reserve ~5 GB |
| `Qwen3-30B-A3B-Instruct-2507-Q2_K.gguf` | Fast Universal (backup) | alternative universal model; slower/weaker than GPT-OSS in the agent, RAM ~2.9 GB |
| `Huihui-Qwen3-Coder-30B-A3B-Instruct-abliterated.i1-Q2_K.gguf` | Mega Coder / fast coder | code/terminal/web, reduced tool profile |
| `Qwen3.5-9B-CyberSecurity-Abliterated.i1-Q4_K_M.gguf` | Cybersecurity | profile: terminal, file, web, code_execution, memory, skills |
| `huihui-ai_Qwen3-14B-abliterated-Q4_K_M.gguf` | Universal 14B | **simple chat only** (poor at calling tools!) |
| `NousResearch_Hermes-4-14B-Q4_K_M.gguf` | Agent Reserve / Hermes | native Hermes agent, full tool profile |
| `DeepSeek-Coder-V2-Lite-Instruct-Q2_K.gguf` | Fast Reserve | code/terminal, reduced profile |
| `qwen2.5-0.5b-instruct-q4_k_m.gguf` | Test 0.5B (smoke) | fast smoke test |

Labels are stored in `~/.hermes/model_labels.json` (17 entries, including old/deleted files — the helper shows only existing ones). To download models, you can use the helper (`POST /hf/download`) or `curl -C -` in `~/.hermes/models/`.

## 3. npu-helper.py (port 9120)

[`scripts/npu-helper.py`](../../scripts/npu-helper.py) is a Python process in Termux (not root). It:

- manages the active model: writes `SOURCE` to `~/.hermes/npu-active.conf` → copies it via `su` to `/data/local/tmp/npu-active.conf`, restarts the NPU server, checks `/health` on 8080, and waits for gateway 8642 to become ready;
- keeps a switch log at `~/.hermes/logs/model-switch.log`;
- applies **tool profiles** via `hermes tools enable/disable --platform api_server` and restarts the gateway;
- configures Vision: `auxiliary.vision.base_url` is always `http://127.0.0.1:8083/v1`; a resident VLM on 8084 is kept only if `MemAvailable >= 7 GB` (light main model); otherwise it uses an on-demand swap via `/vision/acquire` and `/vision/release`;
- handles downloads from HF/HF-mirror/ModelScope/Ollama and direct URLs (`/hf/*`);
- handles image generation (`/sd/*`, see [08](08-image-generation.md)); by default `SD_BIN=~/.hermes/sd/sd-cli-vkhex`, turnip environment `~/.hermes/sd/vk`.

### Starting the helper

```sh
export HOME=/data/data/com.termux/files/home PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:$PREFIX/bin/applets:$PATH"
mkdir -p "$HOME/.hermes/scripts" "$HOME/.hermes/logs"
cp scripts/npu-helper.py "$HOME/.hermes/scripts/npu-helper.py"
chmod 700 "$HOME/.hermes/scripts/npu-helper.py"
setsid nohup python "$HOME/.hermes/scripts/npu-helper.py" >> "$HOME/.hermes/logs/npu-helper.log" 2>&1 < /dev/null &
curl -s http://127.0.0.1:9120/status
```

From the PC: `adb forward tcp:19120 tcp:9120` → `curl -s http://127.0.0.1:19120/status`.

Main helper endpoints:

| Method/path | Purpose |
|---|---|
| `GET /status` | active model, job, gateway, NPU health, memory, root, tool profile |
| `GET /models`, `GET /labels`, `POST /labels` | list of models and labels |
| `POST /deploy` `{file}` | deploy a model (with ctx/memory checks; use `model_control.py`) |
| `POST /switch` / `model_control.py` | delayed switching scenario |
| `GET /hf/models`, `/hf/files`, `POST /hf/download`, `GET /hf/download` | search/download models (HF, hf-mirror, ModelScope, Ollama, URL) |
| `POST /vision/acquire`, `/vision/release` | swap the main LLM ↔ VLM on NPU |
| `/sd/status`, `POST /sd/generate`, `GET /sd/image?name=`, `POST /sd/delete` | image generation (see [08](08-image-generation.md)) |

### Tool profiles (when switching models)

The default profile includes all 16 API toolsets. Exceptions (the `TOOL_PROFILES` constant in the helper):

- `huihui-qwen3-coder-30b-a3b-instruct-abliterated-q2-k` — terminal, file, code_execution, web, memory, todo, skills;
- `whiterabbitneo-2-5-qwen-2-5-coder-7b-obliterated-i1-q4-k-m` — terminal, file, web, code_execution, memory, skills;
- `huihui-ai-qwen3-14b-abliterated-q4-k-m` — memory, todo, session_search, web;
- `deepseek-coder-v2-lite-instruct-q2-k` — terminal, file, code_execution, web, memory, todo, skills;
- `qwen3-30b-a3b-instruct-2507-q2-k`, `hermes-4-14b` — all 16.

## 4. The model-control skill

Copy [`scripts/model-control/`](../../scripts/model-control/) to `~/.hermes/skills/model-control/` (the files must belong to the Termux user).

Usage from Termux:

```sh
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py slots
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py status
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"
```

Important things to know:

- `switch` **schedules** the switch after **45 seconds** (giving the agent/bot time to finish responding before the gateway restarts). `--now` switches immediately, only on an explicit request.
- The gateway restarts in ~1 minute; Telegram polling recovers automatically (~20–60 s).
- Do not run two switches in a row.
- **Do not switch the Telegram bot/agent tasks to "Universal 14B"** without an explicit request — see [11-troubleshooting.md](11-troubleshooting.md).

## 5. Boot-loop protection (`bootloop_guard.py`)

Before trying an experimental/risky model (an unfamiliar slot, a large context):

1. Prepare a safe `npu-active.conf` (for example, with GPT-OSS-20B or Qwen3-30B) and copy it to the local file `safe_npu_active.conf`.
2. On the PC, run [`scripts/bootloop_guard.py`](../../scripts/bootloop_guard.py):

```sh
python bootloop_guard.py --safe-conf safe_npu_active.conf --safe-mark Qwen3-30B-A3B-Instruct-2507
```

If the tablet disappears from ADB (hang/reboot) and comes back within 4 minutes, the script will restore `/data/local/tmp/npu-active.conf` from the safe file. After a successful deploy, the guard can be stopped.
