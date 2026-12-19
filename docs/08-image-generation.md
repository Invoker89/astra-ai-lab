# 08. Генерация изображений: SD-Turbo / SDXL-Turbo + Real-ESRGAN

Локальная текст-в-картинку генерация через `stable-diffusion.cpp` (бинарник `sd-cli-vkhex`), на Adreno GPU через **Vulkan turnip**. Доступна двумя путями:

1. **HTTP API helper'а** (`npu-helper.py`, порт 9120): `/sd/status`, `POST /sd/generate`, `GET /sd/image?name=...`, `POST /sd/delete`. Его использует приложение/дашборд и плагин Hermes.
2. **Инструмент Hermes `image_generate`** через плагин `image_gen/local-sd` ([`scripts/plugin-local-sd/`](../scripts/plugin-local-sd/)). Плагин вызывает helper `/sd/generate`, ждёт результат и возвращает путь к файлу в `~/.hermes/images/`.

## 1. Модели и апскейлер

| Файл | Откуда | Размер | Назначение |
|---|---|---|---|
| `sd_turbo.safetensors` | `https://huggingface.co/stabilityai/sd-turbo/resolve/main/sd_turbo.safetensors` | 5 214 561 328 Б (~4.85 ГиБ) | SD-Turbo, 512–768 px, 4 шага |
| `sdxl_turbo_fp16.safetensors` | `https://huggingface.co/stabilityai/sdxl-turbo/resolve/main/sd_xl_turbo_1.0_fp16.safetensors` | 6 938 081 905 Б (~6.46 ГиБ) | SDXL-Turbo, портреты 512×768, картинки 768×512 |
| `RealESRGAN_x4plus.pth` | `https://huggingface.co/lllyasviel/Annotators/resolve/main/RealESRGAN_x4plus.pth` | 67 040 989 Б (~64 МиБ) | апскейл ×4 для HQ (1024×1024 и т.п.) |

Скачать можно с ПК (`curl -L -C - -o ...`) и залить на планшет, либо через helper `/hf/download`. Файлы кладутся в `~/.hermes/sd/`.

> Не используйте `RealESRGAN_x2.pth` / `RealESRGAN_x2plus.pth` — их форма весов (12 входных каналов) не поддерживается `sd-cli` (ошибка «unsupported image upscaler input channels»). Рабочий вариант — **x4plus** (3 входных канала), затем ресайз Pillow LANCZOS до целевого размера.

## 2. Сборка / бинарники

Рабочий бинарник — `sd-cli-vkhex` (статические зависимости Vulkan+Hexagon, собран под Termux/Android NDK из `stable-diffusion.cpp` + `ggml` с `-DSD_VULKAN=ON -DGGML_VULKAN=ON`).

Ключевые моменты сборки (полная история — в `PLAN-HERMES.md` исходного проекта):

- Termux-пакеты: `clang cmake ninja shaderc glslang spirv-tools spirv-headers vulkan-loader mesa-vulkan-icd-freedreno`.
- Для Hexagon: NDK, сборка `libggml-htp-v79.so` (Hexagon backend), `libcdsprpc.so` из Termux-пакетов (или системы).
- Для GPU-turnip: из Termux собирается бандл `vk/` (`pack-vk.sh`): `libvulkan.so.1.4.371`, `libvulkan_freedreno.so`, зависимости (`libdrm`, `libz*`, `libxcb*`, `libwayland-client`, `libc++_shared`...) и `freedreno_icd.json`. Пример скрипта — [`scripts/extra/pack-vk.sh`](../scripts/extra/pack-vk.sh) (поправьте путь `library_path` в JSON под каталог, куда положите `vk/`).
- Готовый `sd-cli-vkhex` кладётся в `~/.hermes/sd/sd-cli-vkhex` (chmod 755).

Раскладка на планшете:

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

Проверка Vulkan-устройства из Termux:

```sh
export LD_LIBRARY_PATH="$HOME/.hermes/sd/vk:$PREFIX/lib"
export VK_ICD_FILENAMES="$HOME/.hermes/sd/vk/freedreno_icd.json"
export VK_DRIVER_FILES="$HOME/.hermes/sd/vk/freedreno_icd.json"
"$HOME/.hermes/sd/sd-cli-vkhex" --list-devices
# ожидаем: Vulkan0  Adreno (TM) 830 (turnip Mesa driver) ...
```

(Для `--list-devices` может появиться сообщение про `libcdsprpc.so` — если не используете Hexagon-режим, оно не мешает.)

### Опционально: экспериментальный NPU-движок картинок

В `/data/local/tmp/sd-hex/` можно развернуть `sd-cli-vkhex`, `lib/libggml-htp-v79.so`, `lib/libcdsprpc.so`, `vk/` (JSON указывает на `/data/local/tmp/sd-hex/vk/libvulkan_freedreno.so`), `run-job.sh` ([`scripts/extra/run-job.sh`](../scripts/extra/run-job.sh)) и `models/` с safetensors. В этом режиме UNet считается на `HTP0:0`, а TE/VAE — на Vulkan (`--backend "te=vulkan0,vae=vulkan0,diffusion=HTP0:0"`). По скорости он **не быстрее GPU** (SD-Turbo ~78 с, SDXL ~138 с) и требует root/`/data/local/tmp`; в helper'е это модели `npu-turbo` и `npu-sdxl`. Для обычной работы достаточно GPU-режима через `~/.hermes/sd/`.

## 3. Патч helper'а (уже в `scripts/npu-helper.py`)

В `npu-helper.py`:

```python
SD_BIN = HOME + "/.hermes/sd/sd-cli-vkhex"
SD_VK_DIR = HOME + "/.hermes/sd/vk"
SD_ICD = SD_VK_DIR + "/freedreno_icd.json"
```

В `run_image_job` для процесса `sd-cli-vkhex` задаётся окружение:

```python
sd_env = dict(ENV)
sd_env["LD_LIBRARY_PATH"] = SD_VK_DIR + os.pathsep + PREFIX + "/lib"
sd_env["VK_ICD_FILENAMES"] = SD_ICD
sd_env["VK_DRIVER_FILES"] = SD_ICD
```

и аргументы: `--vae-tiling --backend te=vulkan0,vae=vulkan0,diffusion=vulkan0`. Апскейл: `sd-cli -M upscale --upscale-model RealESRGAN_x4plus.pth --upscale-tile-size 128 -i base -o x4` → `Pillow` LANCZOS до целевого размера.

Запуск/перезапуск helper'а:

```sh
pkill -f npu-helper.py
setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:9120/sd/status
# ready:true, models[].ready = true для установленных моделей
```

## 4. API helper'а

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

- `model`: `sd-turbo` (по умолчанию, 256–768 прямой размер) или `sdxl` (512–768); экспериментальные `npu-turbo`/`npu-sdxl`.
- `width`/`height`: 256..2048, кратны 64, зажимаются по границам модели. Если размер > 768 → включается **HQ-режим**: база = половина размера (в пределах min..max модели), затем Real-ESRGAN ×4 и ресайз к целевому размеру (например, 1024×1024 = база 512×512 + ESRGAN).
- `steps`: 1..12 (обычно 4 для turbo), `seed=-1` — случайный.
- Генерация одна за раз: повторный POST во время работы → ошибка «Уже идёт генерация».
- Для `sdxl` helper на время генерации **останавливает NPU `llama-server`** (порт 8080) и после генерации поднимает его обратно (`npu_restarted` в статусе). Во время SDXL-генерации текстовый агент/бот недоступен.

Ответ: `202 {"ok": true, "job": {...}}`; статус — `GET /sd/status` (`job.stage`: `generating` → `done`/`error`, `job.percent`, `job.message`, `job.file`, `job.seconds`, `job.npu_restarted`); картинка — `GET /sd/image?name=img_...png`; удаление — `POST /sd/delete {"name": "..."}`.

Быстрый тест с ПК (после `adb forward tcp:19120 tcp:9120`):

```sh
python scripts/extra/t_sd_api.py 512 512 "a cozy wooden cabin in a snowy pine forest"
# или напрямую:
curl -s -X POST http://127.0.0.1:19120/sd/generate -H 'Content-Type: application/json' \
  -d '{"prompt":"red apple on wooden table, studio light","width":512,"height":512,"steps":4,"model":"sd-turbo"}'
curl -s http://127.0.0.1:19120/sd/status
```

## 5. Плагин Hermes `local-sd` (инструмент `image_generate`)

Установка:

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

Проверка:

```sh
hermes plugins list | grep -A1 local-sd    # должен быть enabled, user
hermes plugins validate ~/.hermes/plugins/image_gen/local-sd
```

> **Грабли:** `hermes plugins enable local-sd` в нашем окружении падал на `uv sync` (`psutil` из git → «Git executable not found»). Мы включили плагин, добавив `image_gen/local-sd` в `plugins.enabled` в `config.yaml` вручную (через ruamel.yaml или `hermes config set`), после чего `hermes plugins list` показал `enabled`.

Как работает плагин:

- `provider_id = local-sd`, модели каталога: `sd-turbo` (по умолчанию) и `sdxl`; выбор — через `image_gen.model` в `config.yaml` (или аргумент `model`, если его передаст инструмент).
- `is_available()` опрашивает `http://127.0.0.1:9120/sd/status` и возвращает `True`, только если есть хотя бы одна готовая модель. Пока моделей нет, инструмент `image_generate` скрыт из схемы агента; после установки моделей перезапустите gateway.
- `generate(prompt, aspect_ratio, *, model=..., upscale=...)`: базовые размеры — `landscape` 768×512, `square` 512×512, `portrait` 512×768. Портреты **по умолчанию генерируются в HQ** (768×1024, если не передан `upscale=False`). При `upscale=True` (инструмент `image_generate` получает параметр `upscale`, т.к. `capabilities()` заявляет `supports_upscale: True`): `sd-turbo` — 1024×768 / 1024×1024 / 768×1024, `sdxl` — 1536×1024 / 1024×1024 / 1024×1536 (helper генерирует базу ≤768 и делает Real-ESRGAN ×4 + LANCZOS; таймаут плагина 900 с). POST `/sd/generate`; опрос `/sd/status` каждые 1.5 с; по завершении возвращает `{"success": true, "image": "/data/data/com.termux/files/home/.hermes/images/img_....png", "model": ..., "prompt": ..., "aspect_ratio": ..., "provider": "local-sd", "seconds": ..., "width": ..., "height": ..., "upscaled": ..., ...}`.
- Изображения с референсом (`image_url`/`reference_image_urls`) и редактирование **не поддерживаются** — плагин вернёт `modality_unsupported`. Только текст-в-картинку.
- Плагин использует приватный импорт `plugins.image_gen._common.StaticImageGenProvider` (валидатор Hermes помечает это предупреждением, но плагин проходит проверку и работает на v0.23.6).

Проверка инструмента Hermes без Telegram:

```sh
export HERMES_HOME=/data/data/com.termux/files/home/.hermes
/data/data/com.termux/files/usr/lib/hermes-agent/venv/bin/python /data/local/tmp/test_image_tool.py \
  "a red apple on a wooden table, studio light" square
```

Скрипт вызывает `registry.dispatch("image_generate", ...)`; в результате должен появиться JSON с `success: true` и путём к файлу в `~/.hermes/images/`.

## 6. Ориентиры по времени и памяти

Проверено после восстановления SD-стека **19.12.2026** (Adreno 830, turnip; SDXL — с остановкой/возвратом NPU):

- **SD-Turbo 512×512, 4 шага: 61.7 с**, PNG 635 241 Б — визуально корректная картинка (избушка в зимнем лесу).
- **SD-Turbo HQ 1024×1024** (база 512×512 + Real-ESRGAN ×4 + LANCZOS): **229.1 с**, PNG 1 611 416 Б — визуально проверено.
- **SDXL-Turbo 512×768, 4 шага: 136.4 с**, PNG 852 136 Б, `npu_restarted: true`; после генерации helper: активна GPT-OSS-20B, gateway 200, NPU healthy, MemAvailable ~5.5 ГБ.
- **Плагин `local-sd` (Hermes `image_generate`)**: `tool_available: true`, `provider: local-sd avail: true`; вызов через `registry.dispatch("image_generate", ...)` — `success: true`, 768×512 за 80.6 с, файл в `~/.hermes/images/`.
- **Агент end-to-end (через Hermes API 8642)**: GPT-OSS-20B по запросу вызвал `image_generate`, сгенерировал `img_20261219_152037_bc7d.png` (512×512, 554 191 Б) за 52.9 с; полный ответ агента — 168.1 с (включая размышления/вызов инструмента).
- **HQ через плагин (`upscale=True`)**: `image_generate` (local-sd, sd-turbo, square) → 1024×1024 за **227.5 с**, `img_20261219_153114_996b.png` 1 599 270 Б, `upscaled: true`; визуально проверено (лиса в осенних листьях).
- **Экспериментальные NPU-режимы (после восстановления)**: `npu-turbo` 512×512 — **113.7 с** (`img_20261219_153512_eddf.png` 625 824 Б), `npu-sdxl` 512×768 — **166.4 с** (`img_20261219_153712_3225.png` 881 749 Б), оба `npu_restarted: true`; работают, но медленнее GPU-режима (61.7 с / 136.4 с).
- SHA-256 обеих моделей сверены с HuggingFace API (LFS): совпадают.

Исторические ориентиры (до сброса): SD-Turbo 512×512 ~37–42 с; SDXL 512×768 ~107–137 с; SD-Turbo HQ 1024×1024 ~240 с.
- Восстановление NPU после SDXL: 8080 `/health` возвращается; gateway 8642 продолжает работать.

После переустановки/перезапуска на планшете проверяйте `/sd/status`: `ready` и `models[].ready`. Если модель отсутствует — helper честно вернёт ошибку «Модель ... не найдена на планшете».

## 7. Ограничения и известные проблемы

- **Прямой 1024×1024** на SD-Turbo/SDXL через Vulkan turnip нестабилен (`device lost` на 2-м шаге/VAE) — используйте HQ-режим (база ≤768 + ESRGAN).
- **Обязательно `--vae-tiling`** — без него VAE decode падает с `ErrorDeviceLost` при работающем NPU.
- **Real-ESRGAN tile = 128**: тайлы 256/512 дают `device lost`.
- **Qwen-Image 2.1 / Turbo** слишком тяжёлая для Adreno 830/turnip (7B DiT, 8 шагов ~5 мин и риск device lost) — не используем.
- Во время SDXL-генерации NPU-LLM остановлена; Telegram-бот отвечает только после возврата модели.
- Во время HQ-апскейла SD-Turbo NPU не трогается, но генерация занимает GPU/память и может замедлить систему.
- Все временные файлы (`.base_*.png`, `.x4_*.png`) helper удаляет после ресайза.
- Для SDXL нужно ~7 ГБ свободной RAM/swap на GPU-память: при нехватке — остановите другие тяжёлые процессы.
- Для HQ-ресайза нужен `python-pillow` в Termux (`pkg install python-pillow`). Без него helper раньше ошибочно показывал `done` без файла; теперь (с 19.12.2026) ошибка ресайза корректно переводит задачу в `error`, а отсутствие итогового файла проверяется отдельно.

## 8. Редактирование фото (`photo-edit`)

- **Модели (SD1.5, ~2–4 ГБ):** `instruct_pix2pix_fp16.safetensors` (InstructPix2Pix — правка по текстовой инструкции) и `sd15_inpainting.safetensors` (SD1.5 Inpainting — удаление/замена объекта по маске) в `~/.hermes/sd/`.
- **Helper:** `POST /sd/edit` (`image`, `prompt`, `model`: `instruct`/`inpaint`, `mask`: `{color, tolerance, rects, path}`, `upscale`, `steps`, `strength`, ...); `/sd/status` показывает `edit_models[].ready`. Результат — `~/.hermes/images/edit_*.png`; рабочее разрешение подбирается под пропорции (кратно 64, площадь ~512×576), HQ-апскейл Real-ESRGAN до исходного размера (до 2048 px).
- **Скилл Hermes `photo-edit`** (`~/.hermes/skills/photo-edit/`): скрипт `sd_edit.py` берёт фото из `~/.hermes/cache/images/` (или по пути из `[User sent an image: ...]`), проверяет magenta-пометку и вызывает helper.
  - `--mode instruct --prompt "make the person smile, happy facial expression"` — выражение лица/мелкие правки без маски (~3–4.5 мин).
  - `--mode inpaint --mask-color magenta --prompt "clean asphalt street, no shovel" --negative "shovel, tool"` — удаление/замена объекта, предварительно закрашенного ярко-розовым/пурпурным маркером в редакторе Telegram (~3–4 мин).
  - `--mode restyle --strength 0.55 --prompt "watercolor painting of the same scene, soft colors"` — перерисовка/перегенерация фото в другом стиле/сцене на SDXL-Turbo img2img (`--mode restyle-fast` — SD-Turbo, быстрее; `--mode regenerate` — strength 0.72; ~2–4.5 мин). Чем больше strength, тем сильнее меняются лицо и детали.
- **Проверено 19.12.2026** на тестовом фото (мужчина с лопатой): InstructPix2Pix сделал улыбку за 166–258 с; Inpainting убрал лопату и дорисовал улицу/джинсы за 205.9 с (на закрашенной вместе с объектом руке модель нарисовала стаканчик и сумку — метить надо только объект). Restyle (SDXL-Turbo img2img, strength 0.55, «watercolor painting of the same scene») — 263.2 с, акварельная стилизация с сохранением композиции, но лицо/одежда/детали заметно изменились (NPU останавливался и вернулся, `npu_restarted: true`).
- **Ограничения:** SD1.5 может менять черты лица и добавлять лишние детали; маска — по цветной пометке (или `rects`/`path`); без пометки для удаления объекта агент попросит пометить объект magenta и прислать фото заново.

- **Таймаут terminal:** скрипт идёт 3–5 мин; в `~/.hermes/.env` добавлено `TERMINAL_TIMEOUT=600`, а в SOUL/скилле агенту указано вызывать terminal с `timeout: 600` (дефолтные 180 с обрывают вызов, скрипт при этом продолжает работать в фоне).

- **Почему искажается текст:** диффузионные модели (SDXL-Turbo/SD1.5) не умеют читать и писать буквы. Русские надписи «ИСКАЛИ АЛЬТЕРНАТИВУ ДРУГИМ», «leni.ru», вывески «ЭКТО/Ликварт» на скриншоте для модели — просто текстура из штрихов; при img2img (особенно в anime-стиле) она перерисовывается в псевдоглифы, похожие на китайские иероглифы. Это не OCR-ошибка. Если надписи важны: присылать чистое фото без текста/UI скриншота или накладывать исходный текст поверх стилизованного фона композитингом; полноценно сохранять/писать текст умеют только более тяжёлые edit-модели (Qwen-Image-Edit, Flux Kontext), не для нашего планшета.

- **Качество аниме-перерисовки (улучшено 19.12.2026):** добавлен `RealESRGAN_x4plus_anime_6B.pth` (17.9 МБ); апскейл 384×832→1536×3328 занял 74.7 с против 253.7 с у `x4plus` (тест), а `RealESRGAN_x2plus.pth` этим `sd-cli` не поддерживается (`unsupported image upscaler weights`). Параметр `--upscaler auto` использует anime 6B для `restyle` и `x4plus` для `instruct`/`inpaint`; можно задать `anime|real|none`. База `img2img` поднята до ~448×960 (target area 448×960; для 582×1280 выбрана 448×960). В SOUL/скилле прописано обязательно описывать в restyle-промпте внешность человека (волосы, лицо, брови, одежду) + сцену + стиль + `detailed anime face, expressive eyes, clean line art`; промпт только про стиль («Miyazaki, pastel, dreamy») даёт случайное лицо. Тест на фото 582×1280 с таким промптом: 253.5 с (генерация 111.8 с, anime-апскейл 108.4 с, NPU возвращён), один персонаж, заметно более аккуратное лицо, чем в 381-секундном прогоне, но сходство с оригиналом всё равно ограничено SDXL-Turbo; русский текст всё ещё искажается.

- **Animagine XL 4.0 Opt — quality-аниме (19.12.2026):** модель 6,94 ГБ (`~/.hermes/sd/animagine-xl-4.0-opt.safetensors`), режим `--mode animagine` (25 шагов, CFG 5, Euler a, Karras, база 448×960 для 582×1280, встроенный negative-промпт Animagine, без ESRGAN, финал ресайзится к исходному размеру). Тест на фото 582×1280: **406.6 с** (14 шагов), `edit_20261219_215641_5fee.png` — чистое аниме-лицо без кривизны (заметно лучше SDXL-Turbo), но сходство с оригиналом условное (аниме-типаж), текст по-прежнему искажён. Промпт — Danbooru-теги + `masterpiece, high score, great score, absurdres`. Lightning 8-step LoRA дал мыльные артефакты (удалена, не используем); попытка 640×1408 с CFG 5 упала `device lost` на первом шаге (52 с/шаг), 448×960 стабильно. `--mode restyle` (SDXL-Turbo, ~3–4.5 мин) остаётся быстрым запасным вариантом. Qwen-Image-Edit-2509 Q2 не пошёл на Adreno/turnip (VAE Vulkan `device lost`; с `--backend vae=cpu` — `qwen_image graph submission failed`), файлы Qwen удалены, режим убран.
