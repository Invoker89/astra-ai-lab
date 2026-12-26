# 03. Модели GGUF, NPU-движок и npu-helper

## 1. llama.cpp для Hexagon NPU

Используется предварительно собранный **Snapdragon-билд llama.cpp b13721** с поддержкой Hexagon HTP (архив ~77 МБ, распакованный ~270 МБ).

Актуальный основной билд (с 26.12.2026) — официальный prebuilt **b13721** (`1.2.0-dev`, commit 9835ebd03, Snapdragon Android arm64, `https://github.com/ggml-org/llama.cpp/releases/download/b13721/llama-b13721-bin-android-arm64-snapdragon.tar.gz`): в архиве `llama-b13721/bin` и `lib` с HTP v73–v85. Старый `llama-b12977` оставлен как запасной и для VLM (`start-vlm-npu.sh`).

```sh
# 1) распаковать в /data/local/tmp/llama-b13721 (bin/llama-server, bin/llama-cli, lib/, ...)
#    (удобнее с ПК: adb push + root cp/chmod, т.к. Termux не пишет в /data/local/tmp)
adb push llama-b13721.tar.gz /data/local/tmp/
adb shell su -c 'cd /data/local/tmp && tar xzf llama-b13721.tar.gz && chmod -R a+rX /data/local/tmp/llama-b13721'

# 2) дополнить lib/ библиотеками Qualcomm (взять из Termux-пакетов/системы):
#    libcdsprpc.so, libOpenCL.so, libOpenCL_adreno.so  -> /data/local/tmp/llama-b13721/lib/
```

Проверка устройств:

```sh
adb shell 'cd /data/local/tmp/llama-b13721 && LD_LIBRARY_PATH=$PWD/lib ./bin/llama-cli --list-devices'
# ожидаем: HTP0: Hexagon (и опционально GPUOpenCL: Adreno 830)
```

### Лаунчер `hex-server-generic.sh`

[`scripts/hex-server-generic.sh`](../scripts/hex-server-generic.sh) читает `/data/local/tmp/npu-active.conf`:

```sh
MODEL='/data/data/com.termux/files/home/.hermes/models/gpt-oss-20b-MXFP4.gguf'
CTX=65536
ALIAS='gpt-oss-20b-mxfp4'
NAME='GPT-OSS-20B MXFP4 (умный универсал)'
SOURCE='gpt-oss-20b-MXFP4.gguf'
EXTRA_ARGS='--spec-type ngram-mod --spec-ngram-mod-n-match 16 --spec-ngram-mod-n-min 24 --spec-ngram-mod-n-max 64'
```

и запускает (от root/shell):

```sh
su -c 'sh /data/local/tmp/hex-server-generic.sh'
# внутри:
# ./bin/llama-server -m "$MODEL" -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 \
#   -c "$CTX" -t 6 --jinja --host 127.0.0.1 --port 8080 -np 1 \
#   --load-mode none -ctk f16 -ctv q8_0 -fa on $EXTRA_ARGS
```

Проверка: `curl -s http://127.0.0.1:8080/health`.

> **Важно:** минимальный контекст для Hermes — **64K** (`CTX=65536`). Меньший контекст ломает агента/инструменты. Для Hermes-4-14B в конфиге предусмотрены `EXTRA_ARGS='--rope-scaling yarn --rope-scale 1.6 --yarn-orig-ctx 40960'` (см. `npu-active-hermes.conf`).

### Ускорение движка (26.12.2026)

| Что | Результат (GPT-OSS-20B, промпт ~500 ток., temp=0) |
|---|---|
| Официальный prebuilt **b13721** вместо b12977 | continue: prefill **552→744 tok/s**, decode **16.5→17.6**; code 17.0→18.1; copy ×2 |
| KV `-ctk f16 -ctv q8_0` (K f16 / V q8_0) | prefill **+25%** (550→690 tok/s), decode без изменений. `f16/f16` даёт тот же prefill, но **ломает копирование** (баг FA-ядра Hexagon); `q4_0/q4_0` падает на старте |
| `--spec-type ngram-mod --spec-ngram-mod-n-match 16 --spec-ngram-mod-n-min 24 --spec-ngram-mod-n-max 64` | copy400: **131→166 tok/s** (3.8→3.1 с); обычная генерация без изменений; лучше дефолтных 24/48/64 и длинных 24/48/128 |
| `GGML_HEXAGON_POWER_MODE=burst` (явно; `performance` в билде неизвестен и падал в burst) | лучший; `high_performance`/`sustained_high_performance` −7%, `balanced` −17% |
| Длинный промпт 845 / 2457 / 4849 / 9659 ток. | 764 / 912 / 878 / 801 tok/s (4.8k токенов ≈ 5.5 с) |
| Adreno 830 OpenCL / CPU-only (llama-bench) | OpenCL pp512/tg64 111.5 / 3.3 tok/s; CPU-only pp256/tg32 30.8 / 10.4 tok/s; NPU быстрее |
| **Проверено и отклонено:** EAGLE-3-драфт (2–4× медленнее), `--n-cpu-moe` (prefill в разы хуже), `-ub 256`, `-b`, `-tb`, `-np 2` (одиночный), `--cache-reuse`, `MM_SELECT=2`, `OPPOLL=1`, `NHVX`, `-t 4/8`, CPU-affinity, `prio` | — |

Обновление: официальные prebuilt Snapdragon Android лежат в релизах `ggml-org/llama.cpp` (`https://github.com/ggml-org/llama.cpp/releases`); новый `llama-b####-bin-android-arm64-snapdragon.tar.gz` распаковывается в `/data/local/tmp/llama-b####`, после подмены `D=` в лаунчере — перезапуск сервера. Старый каталог оставляйте как fallback.

## 2. Модели и слоты

Файлы лежат в `~/.hermes/models/`. Текущий набор (8 `.gguf`):

| Файл | Слот / метка | Назначение |
|---|---|---|
| `gpt-oss-20b-MXFP4.gguf` | **Умный универсал** (активна) | основная агентная/Telegram-модель, 9/10 «ум», запас RAM ~5 ГБ |
| `Qwen3-30B-A3B-Instruct-2507-Q2_K.gguf` | Быстрый универсал (дублёр) | альтернативный универсал; медленнее/слабее GPT-OSS на агенте, RAM ~2.9 ГБ |
| `Huihui-Qwen3-Coder-30B-A3B-Instruct-abliterated.i1-Q2_K.gguf` | Мега кодер / быстрый кодер | код/терминал/веб, урезанный профиль инструментов |
| `Qwen3.5-9B-CyberSecurity-Abliterated.i1-Q4_K_M.gguf` | Кибербез | профиль: terminal, file, web, code_execution, memory, skills |
| `huihui-ai_Qwen3-14B-abliterated-Q4_K_M.gguf` | Универсал 14B | **только простой чат** (слабо вызывает инструменты!) |
| `NousResearch_Hermes-4-14B-Q4_K_M.gguf` | Агент-резерв / Hermes | нативный Hermes-агент, полный профиль инструментов |
| `DeepSeek-Coder-V2-Lite-Instruct-Q2_K.gguf` | Быстрый резерв | код/терминал, урезанный профиль |
| `qwen2.5-0.5b-instruct-q4_k_m.gguf` | Тест 0.5B (smoke) | быстрый smoke-тест |

Метки хранятся в `~/.hermes/model_labels.json` (17 записей, включая старые/удалённые файлы — helper показывает только существующие). Для скачивания моделей можно использовать helper (`POST /hf/download`) или `curl -C -` в `~/.hermes/models/`.

## 3. npu-helper.py (порт 9120)

[`scripts/npu-helper.py`](../scripts/npu-helper.py) — Python-процесс в Termux (не root). Он:

- управляет активной моделью: пишет `SOURCE` в `~/.hermes/npu-active.conf` → копирует через `su` в `/data/local/tmp/npu-active.conf`, перезапускает NPU-сервер, проверяет `/health` на 8080 и ждёт готовности gateway 8642;
- ведёт журнал переключений `~/.hermes/logs/model-switch.log`;
- применяет **профили инструментов** через `hermes tools enable/disable --platform api_server` и перезапускает gateway;
- настраивает Vision: `auxiliary.vision.base_url` всегда `http://127.0.0.1:8083/v1`, резидентный VLM на 8084 держит только если `MemAvailable >= 7 ГБ` (лёгкая основная модель); иначе — on-demand своп через `/vision/acquire` и `/vision/release`;
- обслуживает загрузки с HF/HF-mirror/ModelScope/Ollama и прямых URL (`/hf/*`);
- обслуживает генерацию картинок (`/sd/*`, см. [08](08-image-generation.md)); по умолчанию `SD_BIN=~/.hermes/sd/sd-cli-vkhex`, turnip-окружение `~/.hermes/sd/vk`.

### Запуск helper'а

```sh
export HOME=/data/data/com.termux/files/home PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:$PREFIX/bin/applets:$PATH"
mkdir -p "$HOME/.hermes/scripts" "$HOME/.hermes/logs"
cp scripts/npu-helper.py "$HOME/.hermes/scripts/npu-helper.py"
chmod 700 "$HOME/.hermes/scripts/npu-helper.py"
setsid nohup python "$HOME/.hermes/scripts/npu-helper.py" >> "$HOME/.hermes/logs/npu-helper.log" 2>&1 < /dev/null &
curl -s http://127.0.0.1:9120/status
```

С ПК: `adb forward tcp:19120 tcp:9120` → `curl -s http://127.0.0.1:19120/status`.

Основные эндпоинты helper'а:

| Метод/путь | Назначение |
|---|---|
| `GET /status` | активная модель, job, gateway, NPU health, память, root, профиль инструментов |
| `GET /models`, `GET /labels`, `POST /labels` | список моделей и меток |
| `POST /deploy` `{file}` | развернуть модель (с проверкой ctx/памяти; используйте `model_control.py`) |
| `POST /switch` / `model_control.py` | сценарий переключения с задержкой |
| `GET /hf/models`, `/hf/files`, `POST /hf/download`, `GET /hf/download` | поиск/скачивание моделей (HF, hf-mirror, ModelScope, Ollama, URL) |
| `POST /vision/acquire`, `/vision/release` | своп основной LLM ↔ VLM на NPU |
| `/sd/status`, `POST /sd/generate`, `GET /sd/image?name=`, `POST /sd/delete` | генерация картинок (см. [08](08-image-generation.md)) |

### Профили инструментов (при смене модели)

Профиль по умолчанию — все 16 API-тулсетов. Исключения (константа `TOOL_PROFILES` в helper'е):

- `huihui-qwen3-coder-30b-a3b-instruct-abliterated-q2-k` — terminal, file, code_execution, web, memory, todo, skills;
- `whiterabbitneo-2-5-qwen-2-5-coder-7b-obliterated-i1-q4-k-m` — terminal, file, web, code_execution, memory, skills;
- `huihui-ai-qwen3-14b-abliterated-q4-k-m` — memory, todo, session_search, web;
- `deepseek-coder-v2-lite-instruct-q2-k` — terminal, file, code_execution, web, memory, todo, skills;
- `qwen3-30b-a3b-instruct-2507-q2-k`, `hermes-4-14b` — все 16.

## 4. Скилл model-control

Скопируйте [`scripts/model-control/`](../scripts/model-control/) в `~/.hermes/skills/model-control/` (файлы принадлежат пользователю Termux).

Использование из Termux:

```sh
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py slots
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py status
$PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"
```

Что важно знать:

- `switch` **планирует** переключение через **45 секунд** (даёт агенту/боту успеть ответить до перезапуска gateway). `--now` — немедленно, только по явной просьбе.
- Gateway перезапускается ~1 минуту; Telegram polling восстанавливается автоматически (~20–60 с).
- Не запускайте два переключения подряд.
- **Не переключайте Telegram-бота/агентные задачи на «Универсал 14B»** без явной просьбы — см. [11-troubleshooting.md](11-troubleshooting.md).

## 5. Защита от boot-loop (`bootloop_guard.py`)

Перед экспериментальной/рискованной моделью (незнакомый слот, большой контекст):

1. Подготовьте безопасный `npu-active.conf` (например, с GPT-OSS-20B или Qwen3-30B) и скопируйте в локальный файл `safe_npu_active.conf`.
2. На ПК запустите [`scripts/bootloop_guard.py`](../scripts/bootloop_guard.py):

```sh
python bootloop_guard.py --safe-conf safe_npu_active.conf --safe-mark Qwen3-30B-A3B-Instruct-2507
```

Если планшет пропадёт из ADB (зависание/перезагрузка) и вернётся в течение 4 минут — скрипт вернёт `/data/local/tmp/npu-active.conf` из безопасного файла. После успешного деплоя guard можно остановить.
