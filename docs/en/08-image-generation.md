# 08. Image Generation: SD-Turbo / SDXL-Turbo + Real-ESRGAN

Local text-to-image generation via `stable-diffusion.cpp` (the `sd-cli-vkhex` binary), on the Adreno GPU through **Vulkan turnip**. Available in two ways:

1. **Helper HTTP API** (`npu-helper.py`, port 9120): `/sd/status`, `POST /sd/generate`, `GET /sd/image?name=...`, `POST /sd/delete`. Used by the app/dashboard and the Hermes plugin.
2. **Hermes `image_generate` tool** via the `image_gen/local-sd` plugin ([`scripts/plugin-local-sd/`](../../scripts/plugin-local-sd/)). The plugin calls the helper's `/sd/generate`, waits for the result, and returns the file path in `~/.hermes/images/`.

## 1. Models and Upscaler

| File | Source | Size | Purpose |
|---|---|---|---|
| `sd_turbo.safetensors` | `https://huggingface.co/stabilityai/sd-turbo/resolve/main/sd_turbo.safetensors` | 5 214 561 328 B (~4.85 GiB) | SD-Turbo, 512–768 px, 4 steps |
| `sdxl_turbo_fp16.safetensors` | `https://huggingface.co/stabilityai/sdxl-turbo/resolve/main/sd_xl_turbo_1.0_fp16.safetensors` | 6 938 081 905 B (~6.46 GiB) | SDXL-Turbo, 512×768 portraits, 768×512 images |
| `RealESRGAN_x4plus.pth` | `https://huggingface.co/lllyasviel/Annotators/resolve/main/RealESRGAN_x4plus.pth` | 67 040 989 B (~64 MiB) | ×4 upscale for HQ (1024×1024, etc.) |

You can download them from a PC (`curl -L -C - -o ...`) and push them to the tablet, or use the helper's `/hf/download`. The files go into `~/.hermes/sd/`.

> Do not use `RealESRGAN_x2.pth` / `RealESRGAN_x2plus.pth` — their weight format (12 input channels) is not supported by `sd-cli` (error "unsupported image upscaler input channels"). The working option is **x4plus** (3 input channels), followed by a Pillow LANCZOS resize to the target size.

## 2. Build / Binaries

The working binary is `sd-cli-vkhex` (statically linked Vulkan+Hexagon dependencies, built for Termux/Android NDK from `stable-diffusion.cpp` + `ggml` with `-DSD_VULKAN=ON -DGGML_VULKAN=ON`).

Key build points (the full history is in `PLAN-HERMES.md` of the original project):

- Termux packages: `clang cmake ninja shaderc glslang spirv-tools spirv-headers vulkan-loader mesa-vulkan-icd-freedreno`.
- For Hexagon: the NDK, a build of `libggml-htp-v79.so` (Hexagon backend), `libcdsprpc.so` from Termux packages (or the system).
- For GPU turnip: a `vk/` bundle is assembled from Termux (`pack-vk.sh`): `libvulkan.so.1.4.371`, `libvulkan_freedreno.so`, dependencies (`libdrm`, `libz*`, `libxcb*`, `libwayland-client`, `libc++_shared`...) and `freedreno_icd.json`. An example script is [`scripts/extra/pack-vk.sh`](../../scripts/extra/pack-vk.sh) (adjust the `library_path` in the JSON to the directory where you put `vk/`).
- The ready `sd-cli-vkhex` is placed in `~/.hermes/sd/sd-cli-vkhex` (chmod 755).

Layout on the tablet:

```
~/.hermes/sd/
├── sd-cli-vkhex                     # исполняемый (Vulkan+Hexagon)
├── sd_turbo.safetensors
├── sdxl_turbo_fp16.safetensors
├── RealESRGAN_x4plus.pth
└── vk/                              # turnip-бандл
    ├── freedreno_icd.json           # "library_path": "<HOME>/.hermes/sd/vk/libvulkan_freedreno.so"
    └── libvulkan*.so, libdrm.so, ...
```

Checking the Vulkan device from Termux:

```sh
export LD_LIBRARY_PATH="$HOME/.hermes/sd/vk:$PREFIX/lib"
export VK_ICD_FILENAMES="$HOME/.hermes/sd/vk/freedreno_icd.json"
export VK_DRIVER_FILES="$HOME/.hermes/sd/vk/freedreno_icd.json"
"$HOME/.hermes/sd/sd-cli-vkhex" --list-devices
# ожидаем: Vulkan0  Adreno (TM) 830 (turnip Mesa driver) ...
```

(For `--list-devices`, a message about `libcdsprpc.so` may appear — if you are not using Hexagon mode, it is harmless.)

### Optional: Experimental NPU Image Engine

In `/data/local/tmp/sd-hex/` you can deploy `sd-cli-vkhex`, `lib/libggml-htp-v79.so`, `lib/libcdsprpc.so`, `vk/` (the JSON points to `/data/local/tmp/sd-hex/vk/libvulkan_freedreno.so`), `run-job.sh` ([`scripts/extra/run-job.sh`](../../scripts/extra/run-job.sh)), and `models/` with safetensors. In this mode, the UNet is computed on `HTP0:0`, while TE/VAE run on Vulkan (`--backend "te=vulkan0,vae=vulkan0,diffusion=HTP0:0"`). Speed-wise it is **not faster than the GPU** (SD-Turbo ~78 s, SDXL ~138 s) and requires root/`/data/local/tmp`; in the helper these are the models `npu-turbo` and `npu-sdxl`. For normal operation, the GPU mode via `~/.hermes/sd/` is sufficient.

## 3. Helper Patch (Already in `scripts/npu-helper.py`)

In `npu-helper.py`:

```python
SD_BIN = HOME + "/.hermes/sd/sd-cli-vkhex"
SD_VK_DIR = HOME + "/.hermes/sd/vk"
SD_ICD = SD_VK_DIR + "/freedreno_icd.json"
```

In `run_image_job`, the environment for the `sd-cli-vkhex` process is set as follows:

```python
sd_env = dict(ENV)
sd_env["LD_LIBRARY_PATH"] = SD_VK_DIR + os.pathsep + PREFIX + "/lib"
sd_env["VK_ICD_FILENAMES"] = SD_ICD
sd_env["VK_DRIVER_FILES"] = SD_ICD
```

and the arguments: `--vae-tiling --backend te=vulkan0,vae=vulkan0,diffusion=vulkan0`. Upscaling: `sd-cli -M upscale --upscale-model RealESRGAN_x4plus.pth --upscale-tile-size 128 -i base -o x4` → `Pillow` LANCZOS to the target size.

Starting/restarting the helper:

```sh
pkill -f npu-helper.py
setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:9120/sd/status
# ready:true, models[].ready = true для установленных моделей
```

## 4. Helper API

`POST http://127.0.0.1:9120/sd/generate`:

```json
{
  "prompt": "a cozy wooden cabin in a snowy pine forest at sunset, photorealistic",
  "width": 512,
  "height": 512,
  "steps": 4,
  "seed": -1,
  "model": "sd-turbo"
}
```

- `model`: `sd-turbo` (default, 256–768 direct size) or `sdxl` (512–768); experimental `npu-turbo`/`npu-sdxl`.
- `width`/`height`: 256..2048, multiples of 64, clamped to the model's bounds. If the size is > 768 → **HQ mode** is enabled: the base = half the size (within the model's min..max), then Real-ESRGAN ×4 and a resize to the target size (for example, 1024×1024 = base 512×512 + ESRGAN).
- `steps`: 1..12 (usually 4 for turbo), `seed=-1` — random.
- One generation at a time: a second POST while one is running → error "Generation already in progress".
- For `sdxl`, the helper **stops the NPU `llama-server`** (port 8080) during generation and brings it back up afterwards (`npu_restarted` in the status). During SDXL generation, the text agent/bot is unavailable.

Response: `202 {"ok": true, "job": {...}}`; status — `GET /sd/status` (`job.stage`: `generating` → `done`/`error`, `job.percent`, `job.message`, `job.file`, `job.seconds`, `job.npu_restarted`); image — `GET /sd/image?name=img_...png`; deletion — `POST /sd/delete {"name": "..."}`.

Quick test from a PC (after `adb forward tcp:19120 tcp:9120`):

```sh
python scripts/extra/t_sd_api.py 512 512 "a cozy wooden cabin in a snowy pine forest"
# или напрямую:
curl -s -X POST http://127.0.0.1:19120/sd/generate -H 'Content-Type: application/json' \
  -d '{"prompt":"red apple on wooden table, studio light","width":512,"height":512,"steps":4,"model":"sd-turbo"}'
curl -s http://127.0.0.1:19120/sd/status
```

## 5. Hermes `local-sd` Plugin (the `image_generate` Tool)

Installation:

```sh
mkdir -p ~/.hermes/plugins/image_gen/local-sd
cp scripts/plugin-local-sd/plugin.yaml scripts/plugin-local-sd/__init__.py ~/.hermes/plugins/image_gen/local-sd/
# в config.yaml:
# image_gen:
#   provider: local-sd
# plugins:
#   enabled:
#   - image_gen/local-sd
hermes config set image_gen.provider local-sd
# при необходимости добавьте "image_gen/local-sd" в plugins.enabled (см. ниже)
python /data/local/tmp/restart_gateway.py
```

Verification:

```sh
hermes plugins list | grep -A1 local-sd    # должен быть enabled, user
hermes plugins validate ~/.hermes/plugins/image_gen/local-sd
```

> **Gotcha:** `hermes plugins enable local-sd` failed in our environment on `uv sync` (`psutil` from git → "Git executable not found"). We enabled the plugin by adding `image_gen/local-sd` to `plugins.enabled` in `config.yaml` manually (via ruamel.yaml or `hermes config set`), after which `hermes plugins list` showed `enabled`.

How the plugin works:

- `provider_id = local-sd`, catalog models: `sd-turbo` (default) and `sdxl`; the choice is made via `image_gen.model` in `config.yaml` (or the `model` argument, if the tool passes it).
- `is_available()` queries `http://127.0.0.1:9120/sd/status` and returns `True` only if at least one model is ready. While no models are available, the `image_generate` tool is hidden from the agent's schema; after installing the models, restart the gateway.
- `generate(prompt, aspect_ratio, *, model=..., upscale=...)`: base sizes are `landscape` 768×512, `square` 512×512, `portrait` 512×768. Portraits are generated in **HQ by default** (768×1024 unless `upscale=False` is passed). With `upscale=True` (the `image_generate` tool receives an `upscale` parameter because `capabilities()` declares `supports_upscale: True`): `sd-turbo` — 1024×768 / 1024×1024 / 768×1024, `sdxl` — 1536×1024 / 1024×1024 / 1024×1536 (the helper generates a base ≤768 and runs Real-ESRGAN ×4 + LANCZOS; plugin timeout 900 s). POST `/sd/generate`; polls `/sd/status` every 1.5 s; on completion returns `{"success": true, "image": "/data/data/com.termux/files/home/.hermes/images/img_....png", "model": ..., "prompt": ..., "aspect_ratio": ..., "provider": "local-sd", "seconds": ..., "width": ..., "height": ..., "upscaled": ..., ...}`.
- Images with a reference (`image_url`/`reference_image_urls`) and editing are **not supported** — the plugin will return `modality_unsupported`. Text-to-image only.
- The plugin uses a private import, `plugins.image_gen._common.StaticImageGenProvider` (the Hermes validator flags this with a warning, but the plugin passes validation and works on v0.23.6).

Testing the Hermes tool without Telegram:

```sh
export HERMES_HOME=/data/data/com.termux/files/home/.hermes
/data/data/com.termux/files/usr/lib/hermes-agent/venv/bin/python /data/local/tmp/test_image_tool.py \
  "a red apple on a wooden table, studio light" square
```

The script calls `registry.dispatch("image_generate", ...)`; the result should be JSON with `success: true` and a path to a file in `~/.hermes/images/`.

## 6. Time and Memory Benchmarks

Verified after restoring the SD stack on **2026-12-19** (Adreno 830, turnip; SDXL — with NPU stop/restore):

- **SD-Turbo 512×512, 4 steps: 61.7 s**, PNG 635,241 bytes — visually correct image (cabin in a winter forest).
- **SD-Turbo HQ 1024×1024** (512×512 base + Real-ESRGAN ×4 + LANCZOS): **229.1 s**, PNG 1,611,416 bytes — visually verified.
- **SDXL-Turbo 512×768, 4 steps: 136.4 s**, PNG 852,136 bytes, `npu_restarted: true`; after generation the helper reports GPT-OSS-20B active, gateway 200, NPU healthy, MemAvailable ~5.5 GB.
- **`local-sd` plugin (Hermes `image_generate`)**: `tool_available: true`, `provider: local-sd avail: true`; dispatched via `registry.dispatch("image_generate", ...)` — `success: true`, 768×512 in 80.6 s, file in `~/.hermes/images/`.
- **Agent end-to-end (via Hermes API 8642)**: on request, GPT-OSS-20B called `image_generate` and produced `img_20261219_152037_bc7d.png` (512×512, 554,191 bytes) in 52.9 s; the full agent response took 168.1 s (including reasoning/tool call).
- **HQ via the plugin (`upscale=True`)**: `image_generate` (local-sd, sd-turbo, square) → 1024×1024 in **227.5 s**, `img_20261219_153114_996b.png` 1,599,270 bytes, `upscaled: true`; visually verified (fox in autumn leaves).
- **Experimental NPU modes (after restore)**: `npu-turbo` 512×512 — **113.7 s** (`img_20261219_153512_eddf.png` 625,824 bytes), `npu-sdxl` 512×768 — **166.4 s** (`img_20261219_153712_3225.png` 881,749 bytes), both `npu_restarted: true`; they work but are slower than the GPU mode (61.7 s / 136.4 s).
- SHA-256 of both models verified against the HuggingFace API (LFS): match.

Historical benchmarks (before the reset): SD-Turbo 512×512 ~37–42 s; SDXL 512×768 ~107–137 s; SD-Turbo HQ 1024×1024 ~240 s.
- NPU recovery after SDXL: 8080 `/health` comes back; gateway 8642 keeps running.

After reinstalling/restarting on the tablet, check `/sd/status`: `ready` and `models[].ready`. If a model is missing, the helper will honestly return the error "Model ... not found on the tablet".

## 7. Limitations and Known Issues

- **Direct 1024×1024** on SD-Turbo/SDXL via Vulkan turnip is unstable (`device lost` at step 2/VAE) — use HQ mode (base ≤768 + ESRGAN).
- **`--vae-tiling` is mandatory** — without it, VAE decode crashes with `ErrorDeviceLost` while the NPU is running.
- **Real-ESRGAN tile = 128**: tiles 256/512 cause `device lost`.
- **Qwen-Image 2.1 / Turbo** is too heavy for Adreno 830/turnip (7B DiT, 8 steps ~5 min and risk of device lost) — we do not use it.
- During SDXL generation, the NPU LLM is stopped; the Telegram bot only responds after the model returns.
- During the HQ upscale of SD-Turbo, the NPU is not touched, but generation uses the GPU/memory and may slow the system down.
- The helper deletes all temporary files (`.base_*.png`, `.x4_*.png`) after resizing.
- SDXL needs ~7 GB of free RAM/swap for GPU memory: if there is not enough, stop other heavy processes.
- HQ resize requires `python-pillow` in Termux (`pkg install python-pillow`). Without it, the helper used to report `done` with no file; now (since 2026-12-19) a resize error correctly marks the job as `error`, and a missing final file is checked separately.

## 8. Photo Editing (`photo-edit`)

- **Models (SD1.5, ~2–4 GB):** `instruct_pix2pix_fp16.safetensors` (InstructPix2Pix — text-instruction editing) and `sd15_inpainting.safetensors` (SD1.5 Inpainting — masked object removal/replacement) in `~/.hermes/sd/`.
- **Helper:** `POST /sd/edit` (`image`, `prompt`, `model`: `instruct`/`inpaint`, `mask`: `{color, tolerance, rects, path}`, `upscale`, `steps`, `strength`, ...); `/sd/status` exposes `edit_models[].ready`. The result is `~/.hermes/images/edit_*.png`; the working size follows the photo aspect (multiple of 64, area ~512×576), then Real-ESRGAN HQ-upscales to the original size (up to 2048 px).
- **Hermes skill `photo-edit`** (`~/.hermes/skills/photo-edit/`): `sd_edit.py` takes the photo from `~/.hermes/cache/images/` (or the path from `[User sent an image: ...]`), checks for a magenta mark and calls the helper.
  - `--mode instruct --prompt "make the person smile, happy facial expression"` — facial expression/small edits without a mask (~3–4.5 min).
  - `--mode inpaint --mask-color magenta --prompt "clean asphalt street, no shovel" --negative "shovel, tool"` — remove/replace an object painted over with a bright magenta marker in the Telegram photo editor (~3–4 min).
  - `--mode restyle --strength 0.55 --prompt "watercolor painting of the same scene, soft colors"` — restyle/regenerate the photo in another style/scene with SDXL-Turbo img2img (`--mode restyle-fast` — SD-Turbo, faster; `--mode regenerate` — strength 0.72; ~2–4.5 min). Higher strength changes the face/details more.
- **Verified on 2026-12-19** with a test photo (man with a shovel): InstructPix2Pix made him smile in 166–258 s; Inpainting removed the shovel and painted street/jeans in 205.9 s (when the hand was masked together with the object, the model drew a coffee cup and bag there — mark only the object). Restyle (SDXL-Turbo img2img, strength 0.55, "watercolor painting of the same scene") took 263.2 s: a watercolor stylisation that kept the composition, while the face/clothes/details changed noticeably (the NPU was stopped and came back, `npu_restarted: true`).
- **Limitations:** SD1.5 may alter facial identity and add extra details; the mask comes from a colour mark (or `rects`/`path`); without a mark the agent will ask the user to paint the object magenta and resend the photo.

- **Terminal timeout:** the script takes 3–5 min; `TERMINAL_TIMEOUT=600` is added to `~/.hermes/.env`, and SOUL/skill instruct the agent to call terminal with `timeout: 600` (the default 180 s cuts the call early while the script keeps running in the background).

- **Why text gets distorted:** diffusion models (SDXL-Turbo/SD1.5) cannot read or write letters. Russian captions such as «ИСКАЛИ АЛЬТЕРНАТИВУ ДРУГИМ», «leni.ru», and the «ЭКТО/Ликварт» signs in a screenshot are just stroke textures to the model; img2img (especially in anime style) redraws them into pseudo-glyphs resembling Chinese characters. This is not an OCR bug. If the lettering matters: send a clean photo without screenshot text/UI, or composite the original text over the restyled background; only heavier edit models (Qwen-Image-Edit, Flux Kontext) can preserve/write text properly, and they are too heavy for our tablet.

- **Anime restyle quality (improved 2026-12-19):** added `RealESRGAN_x4plus_anime_6B.pth` (17.9 MB); upscaling 384×832→1536×3328 took 74.7 s vs 253.7 s for `x4plus` (test), while `RealESRGAN_x2plus.pth` is not supported by this `sd-cli` (`unsupported image upscaler weights`). `--upscaler auto` uses anime 6B for `restyle` and `x4plus` for `instruct`/`inpaint`; explicit `anime|real|none` is available. The `img2img` base was raised to ~448×960 (target area 448×960; 448×960 chosen for 582×1280). SOUL/skill now require describing the person's appearance (hair, face, eyebrows, clothes) + the scene + style + `detailed anime face, expressive eyes, clean line art` in restyle prompts; a style-only prompt (“Miyazaki, pastel, dreamy”) produced a random face. Test on the 582×1280 photo with such a prompt: 253.5 s (generation 111.8 s, anime upscale 108.4 s, NPU restored), one character, noticeably cleaner face than the 381 s run, though resemblance is still limited by SDXL-Turbo; Russian text is still garbled.

- **Animagine XL 4.0 Opt — quality anime (2026-12-19):** 6.94 GB model (`~/.hermes/sd/animagine-xl-4.0-opt.safetensors`), `--mode animagine` (25 steps, CFG 5, Euler a, Karras, 448×960 base for 582×1280, built-in Animagine negative prompt, no ESRGAN, final resized to original). Test on the 582×1280 photo: **406.6 s** (14 steps), `edit_20261219_215641_5fee.png` — a clean anime face without distortion (clearly better than SDXL-Turbo), though resemblance is still approximate (generic anime type) and text is still garbled. Prompts are Danbooru tags + `masterpiece, high score, great score, absurdres`. The Lightning 8-step LoRA produced blurry artifacts (removed, not used); a 640×1408 CFG 5 attempt hit `device lost` on the first step (52 s/step), while 448×960 is stable. `--mode restyle` (SDXL-Turbo, ~3–4.5 min) remains the fast fallback. Qwen-Image-Edit-2509 Q2 did not work on Adreno/turnip (VAE Vulkan `device lost`; with `--backend vae=cpu` — `qwen_image graph submission failed`), its files were deleted and the mode removed.
