# 08. इमेज जनरेशन: SD-Turbo / SDXL-Turbo + Real-ESRGAN

`stable-diffusion.cpp` (binary `sd-cli-vkhex`) के ज़रिए local text-to-image generation, Adreno GPU पर **Vulkan turnip** के ज़रिए। दो तरीकों से उपलब्ध है:

1. **helper का HTTP API** (`npu-helper.py`, port 9120): `/sd/status`, `POST /sd/generate`, `GET /sd/image?name=...`, `POST /sd/delete`। इसे app/dashboard और Hermes plugin इस्तेमाल करते हैं।
2. **Hermes tool `image_generate`** plugin `image_gen/local-sd` ([`scripts/plugin-local-sd/`](../../scripts/plugin-local-sd/)) के ज़रिए। Plugin helper `/sd/generate` call करता है, नतीजे का इंतज़ार करता है और `~/.hermes/images/` में file का path लौटाता है।

## 1. Models और upscaler

| File | कहाँ से | Size | उपयोग |
|---|---|---|---|
| `sd_turbo.safetensors` | `https://huggingface.co/stabilityai/sd-turbo/resolve/main/sd_turbo.safetensors` | 5 214 561 328 B (~4.85 GiB) | SD-Turbo, 512–768 px, 4 steps |
| `sdxl_turbo_fp16.safetensors` | `https://huggingface.co/stabilityai/sdxl-turbo/resolve/main/sd_xl_turbo_1.0_fp16.safetensors` | 6 938 081 905 B (~6.46 GiB) | SDXL-Turbo, portraits 512×768, images 768×512 |
| `RealESRGAN_x4plus.pth` | `https://huggingface.co/lllyasviel/Annotators/resolve/main/RealESRGAN_x4plus.pth` | 67 040 989 B (~64 MiB) | HQ के लिए ×4 upscale (1024×1024 आदि) |

PC से download कर सकते हैं (`curl -L -C - -o ...`) और tablet पर भेज सकते हैं, या helper `/hf/download` के ज़रिए। Files `~/.hermes/sd/` में रखी जाती हैं।

> `RealESRGAN_x2.pth` / `RealESRGAN_x2plus.pth` इस्तेमाल न करें — उनका weight shape (12 input channels) `sd-cli` में supported नहीं है (error «unsupported image upscaler input channels»)। काम करने वाला विकल्प है **x4plus** (3 input channels), फिर Pillow LANCZOS से target size तक resize।

## 2. Build / binaries

Working binary — `sd-cli-vkhex` (Vulkan+Hexagon के static dependencies, Termux/Android NDK के लिए `stable-diffusion.cpp` + `ggml` से `-DSD_VULKAN=ON -DGGML_VULKAN=ON` के साथ बना)।

Build के मुख्य points (पूरी history मूल project के `PLAN-HERMES.md` में है):

- Termux packages: `clang cmake ninja shaderc glslang spirv-tools spirv-headers vulkan-loader mesa-vulkan-icd-freedreno`.
- Hexagon के लिए: NDK, `libggml-htp-v79.so` (Hexagon backend) की build, Termux packages (या system) से `libcdsprpc.so`.
- GPU-turnip के लिए: Termux से `vk/` bundle बनाया जाता है (`pack-vk.sh`): `libvulkan.so.1.4.371`, `libvulkan_freedreno.so`, dependencies (`libdrm`, `libz*`, `libxcb*`, `libwayland-client`, `libc++_shared`...) और `freedreno_icd.json`। Script का उदाहरण — [`scripts/extra/pack-vk.sh`](../../scripts/extra/pack-vk.sh) (JSON में `library_path` को उस directory के हिसाब से ठीक करें जहाँ `vk/` रखेंगे)।
- तैयार `sd-cli-vkhex` को `~/.hermes/sd/sd-cli-vkhex` में रखा जाता है (chmod 755)।

Tablet पर layout:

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

Termux से Vulkan device की जाँच:

```sh
export LD_LIBRARY_PATH="$HOME/.hermes/sd/vk:$PREFIX/lib"
export VK_ICD_FILENAMES="$HOME/.hermes/sd/vk/freedreno_icd.json"
export VK_DRIVER_FILES="$HOME/.hermes/sd/vk/freedreno_icd.json"
"$HOME/.hermes/sd/sd-cli-vkhex" --list-devices
# ожидаем: Vulkan0  Adreno (TM) 830 (turnip Mesa driver) ...
```

(`--list-devices` के लिए `libcdsprpc.so` के बारे में message आ सकता है — अगर Hexagon mode इस्तेमाल नहीं कर रहे, तो इससे कोई फ़र्क नहीं पड़ता।)

### Optional: experimental NPU engine for images

`/data/local/tmp/sd-hex/` में `sd-cli-vkhex`, `lib/libggml-htp-v79.so`, `lib/libcdsprpc.so`, `vk/` (JSON `/data/local/tmp/sd-hex/vk/libvulkan_freedreno.so` की ओर इंगित करता है), `run-job.sh` ([`scripts/extra/run-job.sh`](../../scripts/extra/run-job.sh)) और safetensors वाली `models/` deploy कर सकते हैं। इस mode में UNet `HTP0:0` पर गिना जाता है, और TE/VAE Vulkan पर (`--backend "te=vulkan0,vae=vulkan0,diffusion=HTP0:0"`)। Speed में यह **GPU से तेज़ नहीं** है (SD-Turbo ~78 s, SDXL ~138 s) और root/`/data/local/tmp` चाहिए; helper में ये models `npu-turbo` और `npu-sdxl` हैं। सामान्य काम के लिए `~/.hermes/sd/` वाला GPU mode काफ़ी है।

## 3. Helper patch (पहले से `scripts/npu-helper.py` में)

`npu-helper.py` में:

```python
SD_BIN = HOME + "/.hermes/sd/sd-cli-vkhex"
SD_VK_DIR = HOME + "/.hermes/sd/vk"
SD_ICD = SD_VK_DIR + "/freedreno_icd.json"
```

`run_image_job` में process `sd-cli-vkhex` के लिए environment set होता है:

```python
sd_env = dict(ENV)
sd_env["LD_LIBRARY_PATH"] = SD_VK_DIR + os.pathsep + PREFIX + "/lib"
sd_env["VK_ICD_FILENAMES"] = SD_ICD
sd_env["VK_DRIVER_FILES"] = SD_ICD
```

और arguments: `--vae-tiling --backend te=vulkan0,vae=vulkan0,diffusion=vulkan0`। Upscale: `sd-cli -M upscale --upscale-model RealESRGAN_x4plus.pth --upscale-tile-size 128 -i base -o x4` → target size तक `Pillow` LANCZOS।

Helper शुरू/restart करना:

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

- `model`: `sd-turbo` (default, 256–768 direct size) या `sdxl` (512–768); experimental `npu-turbo`/`npu-sdxl`.
- `width`/`height`: 256..2048, 64 के multiples, model की boundaries में clamp होते हैं। अगर size > 768 → **HQ mode** चालू होता है: base = size का आधा (model के min..max में), फिर Real-ESRGAN ×4 और target size तक resize (जैसे 1024×1024 = base 512×512 + ESRGAN)।
- `steps`: 1..12 (turbo के लिए आमतौर पर 4), `seed=-1` — random.
- एक बार में एक ही generation: काम चलते समय दोबारा POST → error «Уже идёт генерация».
- `sdxl` के लिए helper generation के दौरान **NPU `llama-server`** (port 8080) रोक देता है और generation के बाद उसे वापस उठाता है (status में `npu_restarted`)। SDXL generation के दौरान text agent/bot उपलब्ध नहीं रहता।

जवाब: `202 {"ok": true, "job": {...}}`; status — `GET /sd/status` (`job.stage`: `generating` → `done`/`error`, `job.percent`, `job.message`, `job.file`, `job.seconds`, `job.npu_restarted`); image — `GET /sd/image?name=img_...png`; delete — `POST /sd/delete {"name": "..."}`।

PC से quick test (`adb forward tcp:19120 tcp:9120` के बाद):

```sh
python scripts/extra/t_sd_api.py 512 512 "a cozy wooden cabin in a snowy pine forest"
# или напрямую:
curl -s -X POST http://127.0.0.1:19120/sd/generate -H 'Content-Type: application/json' \
  -d '{"prompt":"red apple on wooden table, studio light","width":512,"height":512,"steps":4,"model":"sd-turbo"}'
curl -s http://127.0.0.1:19120/sd/status
```

## 5. Hermes plugin `local-sd` (tool `image_generate`)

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

जाँच:

```sh
hermes plugins list | grep -A1 local-sd    # должен быть enabled, user
hermes plugins validate ~/.hermes/plugins/image_gen/local-sd
```

> **गड़बड़:** `hermes plugins enable local-sd` हमारे environment में `uv sync` पर fail हुआ (`psutil` git से → «Git executable not found»)। हमने `config.yaml` में `plugins.enabled` में `image_gen/local-sd` हाथ से जोड़कर plugin enable किया (ruamel.yaml या `hermes config set` के ज़रिए), फिर `hermes plugins list` ने `enabled` दिखाया।

Plugin कैसे काम करता है:

- `provider_id = local-sd`, catalog के models: `sd-turbo` (default) और `sdxl`; चुनाव `config.yaml` में `image_gen.model` से (या `model` argument, अगर tool उसे pass करे)।
- `is_available()` `http://127.0.0.1:9120/sd/status` को poll करता है और `True` सिर्फ़ तब लौटाता है जब कम से कम एक model ready हो। जब तक models नहीं हैं, `image_generate` tool agent के schema से छिपा रहता है; models install करने के बाद gateway restart करें।
- `generate(prompt, aspect_ratio, *, model=..., upscale=...)`: base sizes — `landscape` 768×512, `square` 512×512, `portrait` 512×768। Portraits **डिफ़ॉल्ट रूप से HQ** में बनते हैं (768×1024, जब तक `upscale=False` न दिया जाए)। `upscale=True` के साथ (`image_generate` tool को `upscale` parameter मिलता है क्योंकि `capabilities()` में `supports_upscale: True` है): `sd-turbo` — 1024×768 / 1024×1024 / 768×1024, `sdxl` — 1536×1024 / 1024×1024 / 1024×1536 (helper ≤768 base बनाता है और Real-ESRGAN ×4 + LANCZOS करता है; plugin timeout 900 s)। POST `/sd/generate`; हर 1.5 s में `/sd/status` poll; पूरा होने पर लौटाता है `{"success": true, "image": "/data/data/com.termux/files/home/.hermes/images/img_....png", "model": ..., "prompt": ..., "aspect_ratio": ..., "provider": "local-sd", "seconds": ..., "width": ..., "height": ..., "upscaled": ..., ...}`।
- Reference वाली images (`image_url`/`reference_image_urls`) और editing **supported नहीं** हैं — plugin `modality_unsupported` लौटाएगा। सिर्फ़ text-to-image।
- Plugin private import `plugins.image_gen._common.StaticImageGenProvider` इस्तेमाल करता है (Hermes validator इसे warning के रूप में mark करता है, पर plugin validation पास करता है और v0.23.6 पर काम करता है)।

Telegram के बिना Hermes tool की जाँच:

```sh
export HERMES_HOME=/data/data/com.termux/files/home/.hermes
/data/data/com.termux/files/usr/lib/hermes-agent/venv/bin/python /data/local/tmp/test_image_tool.py \
  "a red apple on a wooden table, studio light" square
```

Script `registry.dispatch("image_generate", ...)` call करता है; नतीजे में `success: true` और `~/.hermes/images/` में file path वाला JSON आना चाहिए।

## 6. समय और memory के अनुमान

SD stack बहाल करने के बाद **19.12.2026** को जाँचा गया (Adreno 830, turnip; SDXL — NPU stop/return के साथ):

- **SD-Turbo 512×512, 4 steps: 61.7 s**, PNG 635,241 bytes — देखने में सही image (सर्दियों के जंगल में cabin)।
- **SD-Turbo HQ 1024×1024** (512×512 base + Real-ESRGAN ×4 + LANCZOS): **229.1 s**, PNG 1,611,416 bytes — आँखों से जाँचा गया।
- **SDXL-Turbo 512×768, 4 steps: 136.4 s**, PNG 852,136 bytes, `npu_restarted: true`; generation के बाद helper: GPT-OSS-20B active, gateway 200, NPU healthy, MemAvailable ~5.5 GB।
- **`local-sd` plugin (Hermes `image_generate`)**: `tool_available: true`, `provider: local-sd avail: true`; `registry.dispatch("image_generate", ...)` से call — `success: true`, 768×512, 80.6 s, file `~/.hermes/images/` में।
- **Agent end-to-end (Hermes API 8642 के ज़रिए)**: request पर GPT-OSS-20B ने `image_generate` call किया और `img_20261219_152037_bc7d.png` (512×512, 554,191 bytes) 52.9 s में बनाया; पूरा agent जवाब 168.1 s लिया (reasoning/tool call सहित)।
- **Plugin के ज़रिए HQ (`upscale=True`)**: `image_generate` (local-sd, sd-turbo, square) → 1024×1024, **227.5 s**, `img_20261219_153114_996b.png` 1,599,270 bytes, `upscaled: true`; आँखों से जाँचा (पतझड़ की पत्तियों में लोमड़ी)।
- **Experimental NPU modes (restore के बाद)**: `npu-turbo` 512×512 — **113.7 s** (`img_20261219_153512_eddf.png` 625,824 bytes), `npu-sdxl` 512×768 — **166.4 s** (`img_20261219_153712_3225.png` 881,749 bytes), दोनों `npu_restarted: true`; काम करते हैं पर GPU mode (61.7 s / 136.4 s) से धीमे हैं।
- दोनों models का SHA-256 HuggingFace API (LFS) से मिलान किया: match।

पुराने अनुमान (reset से पहले): SD-Turbo 512×512 ~37–42 s; SDXL 512×768 ~107–137 s; SD-Turbo HQ 1024×1024 ~240 s।
- SDXL के बाद NPU recovery: 8080 `/health` लौटता है; gateway 8642 काम करता रहता है।

Tablet पर reinstall/restart के बाद `/sd/status` जाँचें: `ready` और `models[].ready`। अगर model मौजूद नहीं है — helper ईमानदारी से error «Модель ... не найдена на планшете» लौटाएगा।

## 7. सीमाएँ और ज्ञात समस्याएँ

- **सीधा 1024×1024** SD-Turbo/SDXL पर Vulkan turnip के ज़रिए अस्थिर है (2nd step/VAE पर `device lost`) — HQ mode इस्तेमाल करें (base ≤768 + ESRGAN)।
- **`--vae-tiling` ज़रूरी है** — इसके बिना NPU चालू रहने पर VAE decode `ErrorDeviceLost` से गिरता है।
- **Real-ESRGAN tile = 128**: tiles 256/512 `device lost` देते हैं।
- **Qwen-Image 2.1 / Turbo** Adreno 830/turnip के लिए बहुत भारी है (7B DiT, 8 steps ~5 min और device lost का जोखिम) — इस्तेमाल नहीं करते।
- SDXL generation के दौरान NPU-LLM बंद रहती है; Telegram bot model लौटने के बाद ही जवाब देता है।
- SD-Turbo के HQ upscale के दौरान NPU नहीं छुआ जाता, पर generation GPU/memory लेती है और system को धीमा कर सकती है।
- सभी temporary files (`.base_*.png`, `.x4_*.png`) helper resize के बाद delete कर देता है।
- SDXL के लिए GPU memory हेतु ~7 GB खाली RAM/swap चाहिए: कम पड़े तो — दूसरे भारी processes रोकें।
- HQ resize के लिए Termux में `python-pillow` चाहिए (`pkg install python-pillow`)। इसके बिना helper पहले बिना file के `done` दिखा देता था; अब (19.12.2026 से) resize error सही तरह job को `error` करता है और final file का अलग से check होता है।

## 8. फ़ोटो एडिटिंग (`photo-edit`)

- **Models (SD1.5, ~2–4 GB):** `instruct_pix2pix_fp16.safetensors` (InstructPix2Pix — text instruction से editing) और `sd15_inpainting.safetensors` (SD1.5 Inpainting — mask से object हटाना/बदलना) `~/.hermes/sd/` में।
- **Helper:** `POST /sd/edit` (`image`, `prompt`, `model`: `instruct`/`inpaint`, `mask`: `{color, tolerance, rects, path}`, `upscale`, `steps`, `strength`, ...); `/sd/status` में `edit_models[].ready` दिखता है। Result — `~/.hermes/images/edit_*.png`; working size photo के aspect के हिसाब से (64 का multiple, area ~512×576), फिर Real-ESRGAN HQ upscale से original size (2048 px तक)।
- **Hermes skill `photo-edit`** (`~/.hermes/skills/photo-edit/`): `sd_edit.py` फ़ोटो `~/.hermes/cache/images/` से (या `[User sent an image: ...]` के path से) लेता है, magenta निशान जाँचता है और helper बुलाता है।
  - `--mode instruct --prompt "make the person smile, happy facial expression"` — चेहरे का expression/छोटे बदलाव बिना mask (~3–4.5 मिनट)।
  - `--mode inpaint --mask-color magenta --prompt "clean asphalt street, no shovel" --negative "shovel, tool"` — object हटाना/बदलना; पहले Telegram photo editor में object को चमकीले magenta marker से रंगें (~3–4 मिनट)।
  - `--mode restyle --strength 0.55 --prompt "watercolor painting of the same scene, soft colors"` — फ़ोटो को दूसरे style/scene में बदलना/regenerate करना, SDXL-Turbo img2img (`--mode restyle-fast` — SD-Turbo, तेज़; `--mode regenerate` — strength 0.72; ~2–4.5 मिनट)। strength ज़्यादा हो तो चेहरा/details ज़्यादा बदलते हैं।
- **19.12.2026 को verified** (test photo: फावड़े वाला आदमी): InstructPix2Pix ने 166–258 s में मुस्कान बनाई; Inpainting ने 205.9 s में फावड़ा हटाकर सड़क/जीन्स भरे (जब हाथ भी object के साथ mask हुआ तो model ने वहाँ coffee cup और बैग बना दिया — सिर्फ़ object को mark करें)। Restyle (SDXL-Turbo img2img, strength 0.55, "watercolor painting of the same scene") में 263.2 s लगे: composition बना रहा, पर चेहरा/कपड़े/details काफ़ी बदल गए (NPU रोका गया और वापस आया, `npu_restarted: true`)।
- **सीमाएँ:** SD1.5 चेहरे की पहचान बदल सकता है और अतिरिक्त details जोड़ सकता है; mask रंगीन निशान (या `rects`/`path`) से बनता है; निशान न हो तो agent उपयोगकर्ता से object को magenta से रंगकर फ़ोटो दोबारा भेजने को कहेगा।

- **Terminal timeout:** script 3–5 मिनट लेता है; `~/.hermes/.env` में `TERMINAL_TIMEOUT=600` जोड़ा गया है, और SOUL/skill agent को terminal `timeout: 600` के साथ बुलाने को कहते हैं (default 180 s call को जल्दी काट देता है जबकि script background में चलता रहता है)।

- **टेक्स्ट क्यों बिगड़ता है:** diffusion models (SDXL-Turbo/SD1.5) अक्षर पढ़/लिख नहीं सकते। स्क्रीनशॉट पर रूसी शब्द «ИСКАЛИ АЛЬТЕРНАТИВУ ДРУГИМ», «leni.ru», साइन «ЭКТО/Ликварт» model के लिए सिर्फ़ strokes वाला texture हैं; img2img (ख़ासकर anime style में) उन्हें चीनी अक्षरों जैसे pseudo-glyphs में बदल देता है। यह OCR bug नहीं है। अगर lettering ज़रूरी है: बिना screenshot text/UI की साफ़ फ़ोटो भेजें, या मूल text को restyled background पर composite करें; अच्छे से text लिख/सहेज पाने वाली भारी edit models (Qwen-Image-Edit, Flux Kontext) हमारे tablet के लिए बहुत भारी हैं।

- **Anime restyle quality (19.12.2026 को सुधारा):** `RealESRGAN_x4plus_anime_6B.pth` (17.9 MB) जोड़ा गया; 384×832→1536×3328 upscale में 74.7 s लगे जबकि `x4plus` को 253.7 s (test), और `RealESRGAN_x2plus.pth` इस `sd-cli` में समर्थित नहीं है (`unsupported image upscaler weights`)। `--upscaler auto` restyle के लिए anime 6B और instruct/inpaint के लिए `x4plus` इस्तेमाल करता है; `anime|real|none` भी दे सकते हैं। `img2img` base ~448×960 तक बढ़ाया गया (target area 448×960; 582×1280 के लिए 448×960 चुना गया)। SOUL/skill में अब ज़रूरी है कि restyle prompt में व्यक्ति की शक्ल (बाल, चेहरा, भौंहें, कपड़े) + scene + style + `detailed anime face, expressive eyes, clean line art` लिखें; सिर्फ़ style वाला prompt (“Miyazaki, pastel, dreamy”) random चेहरा देता है। 582×1280 फ़ोटो पर test: 253.5 s (generation 111.8 s, anime upscale 108.4 s, NPU वापस), एक character, 381 s वाले run से काफ़ी साफ़ चेहरा, पर SDXL-Turbo की वजह से समानता सीमित; रूसी टेक्स्ट अब भी बिगड़ता है।

- **Animagine XL 4.0 Opt — quality anime (19.12.2026):** 6.94 GB model (`~/.hermes/sd/animagine-xl-4.0-opt.safetensors`), `--mode animagine` (25 steps, CFG 5, Euler a, Karras, 582×1280 के लिए 448×960 base, built-in Animagine negative prompt, ESRGAN नहीं, final original size पर resize)। 582×1280 फ़ोटो पर test: **406.6 s** (14 steps), `edit_20261219_215641_5fee.png` — साफ़ anime चेहरा बिना विकृति (SDXL-Turbo से साफ़ बेहतर), पर समानता अभी भी सामान्य anime-type जैसी और टेक्स्ट बिगड़ा हुआ। Prompt में Danbooru tags + `masterpiece, high score, great score, absurdres`। Lightning 8-step LoRA ने धुंधले artifacts दिए (हटाया गया, इस्तेमाल नहीं); 640×1408 CFG 5 पहले step पर `device lost` (52 s/step), 448×960 स्थिर है। `--mode restyle` (SDXL-Turbo, ~3–4.5 मिनट) तेज़ fallback बना रहता है। Qwen-Image-Edit-2509 Q2 Adreno/turnip पर नहीं चला (VAE Vulkan `device lost`; `--backend vae=cpu` के साथ `qwen_image graph submission failed`), Qwen files हटा दिए गए और mode हटाया गया।
