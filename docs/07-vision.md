# 07. Vision: Qwen3-VL-2B на NPU + прокси-своп

Vision в Hermes — инструмент `vision_analyze` (изображение + вопрос → текстовый ответ). Он вызывает OpenAI-совместимый endpoint из `auxiliary.vision` в `config.yaml`. В нашей лаборатории это **локальный VLM Qwen3-VL-2B** на Hexagon NPU с умным прокси, который при необходимости освобождает NPU от основной LLM и возвращает её обратно.

## Компоненты

| Компонент | Путь / порт |
|---|---|
| VLM GGUF Q4_K_M (~1.1 ГБ) | `~/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf` |
| mmproj Q8_0 (~0.45 ГБ) | `~/.hermes/vision/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` |
| Лаунчер VLM на NPU | `/data/local/tmp/start-vlm-npu.sh` (порт **8084**, ctx 8192, `--no-mmproj-offload`) |
| Остановка VLM | `/data/local/tmp/stop-vlm-npu.sh` |
| Прокси для Hermes | `~/.hermes/scripts/vision-proxy.py` (порт **8083**) |
| Своп через helper | `POST http://127.0.0.1:9120/vision/acquire` и `/vision/release` |

## Модели

Скачайте в `~/.hermes/vision/` (HuggingFace; можно через helper `/hf/download` с source=hf-mirror):

- `Qwen3-VL-2B-Instruct-Q4_K_M.gguf` (unsloth, ~1.1 ГБ) — текстово-визуальная модель;
- `mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` (ggml-org, ~0.45 ГБ) — проектор изображений.

## Скрипты на устройстве

```sh
adb push scripts/start-vlm-npu.sh /data/local/tmp/start-vlm-npu.sh
adb push scripts/stop-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh
adb shell su -c 'chmod 755 /data/local/tmp/start-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh'
```

`start-vlm-npu.sh` использует тот же `/data/local/tmp/llama-b12977`, что и основная LLM, и запускает второй `llama-server` на 8084:

```sh
nohup ./bin/llama-server -m "$V/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf" \
  --mmproj "$V/.hermes/vision/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf" --no-mmproj-offload \
  -dev HTP0:0,HTP0:1,HTP0:2,HTP0:3 -ngl 99 -c 8192 -t 6 --jinja \
  --host 127.0.0.1 --port 8084 -np 1 --load-mode none -ctk q8_0 -ctv q8_0 -fa on
```

Проверка: `curl -s http://127.0.0.1:8084/health`.

Прокси `vision-proxy.py` кладётся в `~/.hermes/scripts/vision-proxy.py` и запускается в Termux:

```sh
setsid nohup python ~/.hermes/scripts/vision-proxy.py >> ~/.hermes/logs/vision-proxy.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:8083/v1/models
# {"object":"list","data":[{"id":"qwen3-vl-2b-instruct","object":"model"}]}
```

## Как работает своп

В helper'е `VLM_MIN_AVAIL = 7.0 ГБ`:

- **Лёгкая основная модель** (Cyber 7B/8B, MemAvailable ≥ 7 ГБ): helper держит VLM на NPU резидентно (8084) → прокси просто пересылает запрос, Vision быстрый (~12–19 с).
- **Тяжёлая основная модель** (GPT-OSS-20B / Qwen3-30B, MemAvailable ~3–5 ГБ): резидентно VLM не помещается. `vision-proxy.py` на запрос:
  1. проверяет `8084/health`; если VLM не запущен — вызывает `POST helper /vision/acquire` (останавливает основную LLM на 8080, ждёт освобождения памяти, запускает VLM на 8084, ждёт health);
  2. проксирует чат-запрос в VLM (может занять 10–90+ с в зависимости от картинки/нагрузки);
  3. вызывает `POST helper /vision/release` (останавливает VLM, поднимает основную LLM из `npu-active.conf` и ждёт 8080 `/health`).

Пока идёт Vision-запрос с тяжёлой основной моделью, **основная LLM недоступна** (обычные текстовые запросы в этот момент получат ошибку/таймаут). После `release` gateway/бот продолжают работу как обычно.

## Конфигурация Hermes

```yaml
auxiliary:
  vision:
    provider: custom
    base_url: http://127.0.0.1:8083/v1
    model: qwen3-vl-2b-instruct
    api_key: local
    timeout: 900          # распознавание на свопе может быть долгим
```

`base_url` всегда указывает на прокси **8083**, а не напрямую на 8084: прокси сам решает, резидентный VLM или своп. Тулсет `vision` должен быть включён в `platform_toolsets.api_server` (в нашей конфигурации включён).

## Проверка

1. Через инструмент Hermes `vision_analyze` (Hermes venv, скрипт [`scripts/extra/test_vision_tool.py`](../scripts/extra/test_vision_tool.py)):

```sh
/data/data/com.termux/files/usr/lib/hermes-agent/venv/bin/python /data/local/tmp/test_vision_tool.py
```

Скрипт берёт тестовую картинку `~/.hermes/images/vision-test.png` (нарисовать можно скриптом `make_vision_img2.py` или загрузить свою) и вызывает `registry.dispatch("vision_analyze", {...})`.

Примерный результат при активной GPT-OSS-20B (замер 19.12.2026):

- всего **57.7 с**: `acquire` ~6.1 с + ответ VLM ~19.1 с + `release` ~29.6 с;
- ответ верный: «VISION TEST 42», красный квадрат, синий круг;
- после теста helper: активна GPT-OSS-20B, gateway 200, NPU healthy, `vision_npu: false`.

2. Напрямую через прокси:

```sh
curl -s http://127.0.0.1:8083/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3-vl-2b-instruct","messages":[{"role":"user","content":"Что на картинке? Опиши кратко."}],"max_tokens":64}'
```

(для картинки нужен base64 data URL или путь, поддерживаемый llama-server — см. `scripts/extra/test_vision_tool.py`).

## Ограничения

- Qwen3-VL-2B — модель 2B класса: хорошо справляется с простыми вопросами (текст, фигуры, цвета, объекты), но может путаться в мелких деталях и длинных рассуждениях.
- При тяжёлой LLM каждый Vision-запрос — это полный цикл остановки/запуска NPU (~40–60 с накладных расходов).
- Если VLM не запускается — проверьте `/data/local/tmp/vision-npu.log` и `/data/local/tmp/llama-b12977/lib` (libcdsprpc и др.), а также `/status` helper'а (`vision_npu`).
- На CPU (fallback `~/.hermes/llama-cpu`, порт 8084 без NPU) Vision работает, но очень медленно (3–4+ минуты на картинку) и ест много RAM; используйте только как аварийный вариант.
