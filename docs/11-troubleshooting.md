# 11. Troubleshooting / частые проблемы

## Модель и агент

**Бот на просьбу «нарисуй …» присылает ASCII-арт вместо картинки.**
- В `~/.hermes/SOUL.md` должно быть правило использовать `image_generate` (пример — [`configs/SOUL.example.md`](../configs/SOUL.example.md)). После правки `SOUL.md` **существующий диалог Telegram кэширует старый системный промпт** — отправьте боту `/new` (или `/reset`) и повторите запрос; новая сессия подхватит правило (проверено 19.12.2026: после `/new` агент нашёл `image_generate` через `tool_search`/`tool_describe`, сгенерировал HQ 1024×768 и прислал фото в Telegram). Также проверьте, что плагин `local-sd` включён и `/sd/status` → `ready: true`.

**Бот отвечает странно: повторяет `[OUT-OF-BAND USER MESSAGE …]`, печатает сырой JSON `{"tool":"web_search",...}` вместо вызова инструмента.**
- Активна `huihui-ai Qwen3-14B abliterated` («Универсал 14B»). У неё слабый tool-calling. Переключите на «Умный универсал» (GPT-OSS-20B MXFP4):
  ```sh
  python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"
  ```
- Не используйте 14B для агентных/Telegram-задач; только для простого чата.

**Ответы бота/агента очень медленные (1.5–4 минуты).**
- Это особенность GPT-OSS-20B на агенте: большая часть времени — скрытые reasoning-токены и генерация (prefill на NPU 150–400 ток/с, генерация 6–11 ток/с). Проверьте в `gateway.log` строки `response ready: ... time=... api_calls=...` и тайминги `prompt eval time`/`eval time` в `/data/local/tmp/hexserver.log`.
- **Ускорение (замерено 20.12.2026):**
  - `agent.reasoning_effort: low` в `~/.hermes/config.yaml` (`hermes config set agent.reasoning_effort low`, затем перезапуск gateway): на «Ответь одним словом: ок» модель генерирует 17–38 токенов вместо 336; tool-call тест ускорился с 75.7 до 41.0 с (balanced), качество вызова инструмента сохранено. Откат к medium: `hermes config unset agent.reasoning_effort` + перезапуск gateway. Если качество сложных tool-call задач просядет — поднимите до `medium` или используйте `low` только для простых чатов.
  - `GGML_HEXAGON_POWER_MODE=burst` в `/data/local/tmp/hex-server-generic.sh` (вместо `balanced`) + перезапуск NPU-сервера: decode 10.9 ток/с против 6–8, prefill 409 против 357 ток/с, тёплый ответ API 2 с (первый запрос после рестарта — ~20–25 с на холодный prefill 8853 токенов), tool-call тест 5.7 с на тёплом кэше. Батарея после теста 31.3 °C, thermal zone ~42.8 °C — следите за нагревом; для экономии верните `balanced`/`power_saver`.
  - Первый запрос после перезапуска gateway/llama-server всегда дольше (холодный KV-кэш); последующие в том же/похожем контексте быстрее.
- Запасной вариант — слот «Быстрый универсал» (Qwen3-30B-A3B Q2_K), но по тестам «ум» ниже и RAM меньше; GPT-OSS оставлен основным.
- Не запускайте одновременно тяжёлые задачи (SDXL, несколько агентских cron) — NPU один.

**После `switch` gateway временно недоступен / Telegram не отвечает 1–2 минуты.**
- Нормально: переключение идёт через 45 с, затем helper перезапускает NPU-сервер и gateway (~1–2 минуты). Дождитесь `helper /status`: `job.stage=done`, `gateway=200`. Повторно не переключайте.

**Планшет завис/ушёл в перезагрузку после деплоя модели.**
- Держите `bootloop_guard.py` при risky-деплоях; безопасный конфиг — GPT-OSS-20B или Qwen3-30B-A3B. Проверяйте ctx: **минимум 64K**, не ставьте модели с огромным KV-кэшем при нехватке RAM.
- После перезагрузки проверьте `/data/local/tmp/npu-active.conf` (`su -c cat ...`).

**Ошибка `No module named 'nemo_relay'` в gateway.log.**
- Предупреждение Relay runtime, в нашей сборке безвредно; не влияет на Telegram/инструменты.

## Telegram

**`ConnectError('All connection attempts failed')`, `ReadError`, `RECORD_LAYER_FAILURE`, `All connection attempts failed`.**
- Нет доступа к `api.telegram.org`: проверьте Shadow Link (LinkNET/WARP), `tun0`, `curl ... https://api.telegram.org/` → должен быть `302`. См. [09](09-shadow-link-and-network.md). Gateway сам восстановит polling, когда сеть вернётся.

**Бот молчит, но polling «healthy».**
- Проверьте `TELEGRAM_ALLOWED_USERS` (ваш numeric id), что пишете именно этому боту, и `gateway.log` — идёт ли `response ready`. Модель может быть занята (Vision/SDXL/другой запрос).

**Бот не присылает созданные файлы — вставляет их содержимое текстом, выдумывает имена или пишет только путь.**
- Транспорт Telegram умеет присылать любые файлы (`MEDIA:/абсолютный/путь` в ответе или `hermes send -t telegram "MEDIA:/..."`), но GPT-OSS-20B и Qwen3-Coder на агенте часто игнорируют текстовое правило: выдумывают имена (`first.txt`), вставляют содержимое, пишут «отправлено», ничего не прикрепив. Поэтому установлен детерминированный инструмент **`telegram_send_file`** — плагин [`scripts/plugin-telegram-send/`](../scripts/plugin-telegram-send/) (`~/.hermes/plugins/telegram-send/`, включён в `plugins.enabled` как `telegram-send`): агент вызывает его с реальными абсолютными путями, инструмент сам отправляет документы через `hermes send` и возвращает фактический `{"ok": true/false}`; секреты (`.env`, ключи, keystore) отклоняются.
- В `SOUL.md` (пример — [`configs/SOUL.example.md`](../configs/SOUL.example.md)) прописано: на просьбу «пришли файлы» сначала найти точные пути (`ls`), затем вызвать `telegram_send_file` (если инструмента нет в списке — найти через `tool_search`/`tool_describe`) с массивом `paths` и сообщать об успехе только при `ok: true`. После правки SOUL/плагина существующая сессия кэширует старый промпт — отправьте боту **`/new`** и повторите просьбу.
- Проверка: `hermes plugins list | grep telegram-send` → enabled; `hermes tools list --platform telegram | grep telegram_send` → enabled. Вручную: `hermes send -t telegram "MEDIA:/data/data/com.termux/files/home/.hermes/tmp/test.txt"` (ожидается `Sent to telegram home channel`, файл приходит документом).
- Если инструмент вернул `ok: false` — в ответе будет реальная причина (файл не найден, пустой, >50 МБ — лимит Telegram Bot API на документ, ошибка сети/VPN). Секреты (`.env`, ключи, keystore) через инструмент и MEDIA отправлять нельзя. API-сервер (8642) не встраивает не-картиночные `MEDIA:` — для файлов используйте Telegram/инструмент.

**Бот пишет «файл не найден» / присылает не тот файл (например, `install.log`).**
- С 26.12.2026 `telegram_send_file` при отсутствии файла возвращает `similar_files` (до 6 похожих имён в той же папке) и `hint`; в `SOUL.md` правило — отправить ближайшие реальные совпадения и указать точные имена. Пример: в `~/` нет `install.log`, но есть `hermes-install.log`, `chromium-install.log`, `hermes-install2.log`.
- Файлы из `/storage/emulated/0` (shared storage) сначала копируются в Termux home (`su -c 'cat /storage/emulated/0/...' > ~/file`), затем отправляются. `telegram_send_file` по-прежнему отклоняет секреты (`.env`, ключи, keystore).
- Проверено: запрос `…/install.log` вернул 5 `similar_files`; 3 реальных лога доставлены с `ok: true`.

**`ModuleNotFoundError: telegram` / `apscheduler` / `aiolimiter` при старте.**
- В venv Hermes не установлены зависимости Telegram. См. [05](05-telegram-bot.md#шаг-4-зависимости-telegram-в-venv-hermes).

**`hermes plugins enable ...` / `hermes` падает с `uv sync` и `psutil @ git+https://github.com/...`: Git executable not found.**
- В окружении нет git, который нужен `uv` для сборки psutil. Установите `git` (`pkg install git`) или включайте пользовательские плагины вручную: добавьте ключ в `plugins.enabled` в `~/.hermes/config.yaml` (например, `image_gen/local-sd`) и перезапустите gateway. Плагин при этом проходит `hermes plugins validate` и загружается.

## Vision

**Vision долго (50–90 с) или основной бот недоступен во время запроса.**
- Нормально при тяжёлой основной LLM: прокси останавливает её, поднимает VLM на NPU, затем возвращает основную модель (~30 с). Если основная лёгкая (7–8B) и `MemAvailable >= 7 ГБ`, VLM может быть резидентным и отвечает быстрее.

**Vision timeout / connection refused на 8083.**
- Проверьте, запущен ли `vision-proxy.py` (`ps`, `curl http://127.0.0.1:8083/v1/models`), жив ли helper 9120, логи `~/.hermes/logs/vision-proxy.log`, `/data/local/tmp/vision-npu.log`. Убедитесь, что `auxiliary.vision.base_url = http://127.0.0.1:8083/v1` и `timeout: 900`.

**VLM не стартует на 8084.**
- Проверьте наличие `~/.hermes/vision/Qwen3-VL-2B-Instruct-Q4_K_M.gguf` и `mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf`, а также `su -c 'sh /data/local/tmp/start-vlm-npu.sh'` вручную и лог `/data/local/tmp/vision-npu.log`. Нужны Hexagon-библиотеки из `llama-b12977/lib`.

## Генерация изображений

**`ready: false` в `/sd/status`, `image_generate` недоступен.**
- Проверьте наличие файлов в `~/.hermes/sd/` (`sd-cli-vkhex`, `sd_turbo.safetensors`, `sdxl_turbo_fp16.safetensors`, `RealESRGAN_x4plus.pth`, `vk/`). Права: `sd-cli-vkhex` 755, остальное 644, владелец — пользователь Termux.
- Перезапустите helper после правок; проверьте `curl http://127.0.0.1:9120/sd/status` и `~/.hermes/logs/npu-helper.log`.

**`vk::Queue::submit: ErrorDeviceLost` / `[E] ... VAE decode`.**
- Всегда используйте `--vae-tiling` (helper уже передаёт). Не генерируйте напрямую 1024×1024 — используйте HQ (база ≤768 + Real-ESRGAN). Тайл Real-ESRGAN = 128.

**`sd-cli` не видит Vulkan0 / падает с загрузкой libvulkan.**
- Проверьте `LD_LIBRARY_PATH=~/.hermes/sd/vk:$PREFIX/lib`, `VK_ICD_FILENAMES`/`VK_DRIVER_FILES` на `~/.hermes/sd/vk/freedreno_icd.json` и что в JSON `library_path` указывает на реальный путь `.../vk/libvulkan_freedreno.so`. Права на `vk/*.so` — 755 (на Android-разделе может требоваться x-бит).

**SDXL завис/не возвращается модель после генерации.**
- Helper останавливает `llama-server` на 8080 через `adb shell pkill -f 'bin/llama-server'` и поднимает `/data/local/tmp/hex-server-generic.sh`. Убедитесь, что устройство доступно по ADB локально (`127.0.0.1:5555` или root-метод helper'а), файл `hex-server-generic.sh` на месте, `/status` показывает `npu_health: true`. Перезапуск NPU вручную: `su -c 'sh /data/local/tmp/hex-server-generic.sh'`.

**Ошибка «Апскейлер Real-ESRGAN (x4plus) не найден».**
- Положите `RealESRGAN_x4plus.pth` в `~/.hermes/sd/` (не x2/x2plus — они не поддерживаются).

## Браузер, терминал, агент

**Chromium падает (`platform_shared_memory_region_posix.cc`, exit -5) при `browser_exec`.**
- Нет `TMPDIR`. Задайте `TMPDIR=$PREFIX/tmp` в окружении gateway/helper (в нашей сборке helper и `restart_gateway.py`/autostart выставляют его). Проверьте `browser.executable_path` в `config.yaml`.

**`process_manage: command not found` или类似的 в логе инструмента.**
- Агент пытается вызвать несуществующую обёртку/ошибся с командой в `terminal`; обычно единичный случай. Смотрите итоговый ответ и `session` логи.

**Инструмент `image_generate` не виден в схеме агента.**
- Плагин `local-sd` не включён в `plugins.enabled` или нет ни одной готовой SD-модели (`/sd/status` → `ready: false`). После установки моделей перезапустите gateway. Проверка: `hermes plugins list | grep local-sd`, `hermes tools list --platform api_server`.

**Бот «не понимает», шлёт `process_manage poll` и отвечает «Understood.» на системные уведомления.**
- Причина: модель передавала `terminal.timeout=2000`, Hermes (кап 600 с) превращал команду в background-процесс с `notify_on_complete`, затем модель поллила и отвечала на `[IMPORTANT: Background process …]` / `[INTERNAL NOTIFICATION …]`. Исправлено (26.12.2026): `TERMINAL_MAX_FOREGROUND_TIMEOUT=2400` в `autostart.sh`/`npu-helper.py`/`restart_gateway.py` + правила в `SOUL.md` (не указывать timeout; не отвечать на системные уведомления; `ls -1` вместо `ls -alh`). Проверено после `/new`: `terminal ls -1` без timeout, ответ за 25.9 с (2 API-вызова), без background и лишних сообщений. После правки SOUL — `/new`.

**`/sdcard` / `/storage/emulated/0`: Permission denied из терминала бота.**
- Termux-пользователь без storage-permission (нет `~/storage`). Работает через root: `su -c 'ls -la /storage/emulated/0/'` (слэш в конце для содержимого каталога; `ls /sdcard` без слэша показывает только симлинк). Отправка файла: `su -c 'cat /storage/emulated/0/Download/file.pdf' > ~/file.pdf`, затем `telegram_send_file` с путём в Termux home.

## Cron

**Задача не срабатывает.**
- Gateway должен быть запущен (`hermes cron status` → `Gateway is running`, свежий heartbeat). Проверьте `hermes cron list` (выполненные одноразовые задачи исчезают из активных) и `hermes cron runs <id>`/`executions.db`. Помните про ~1 минуту тика.

**Агентская cron-задача висит/делает лишнее.**
- GPT-OSS на агенте медленный; сложные формулировки могут привести к десяткам вызовов. Для напоминаний и уведомлений используйте no-agent cron (`--script ... --no-agent`) или `hermes send -t telegram`.

## Прочее

**После перезагрузки ничего не поднялось.**
- Проверьте `/data/local/tmp/hermes-boot-service.log`, `~/.hermes/logs/autostart.log`; разрешения Termux (батарея/автозапуск), наличие `/data/adb/service.d/99-hermes-autostart.sh`, `boot-runner.sh`.

**Бот отвечает, что не может узнать заряд батареи (Permission denied к `/sys/class/power_supply`).**
- Из Termux без root чтение `/sys/class/power_supply` действительно запрещено, но на планшете есть root: правильная команда — `su -c 'dumpsys battery'` (поля `level`, `status` 2=charging/3=discharging/4=not charging/5=full, `temperature` в десятых °C), режим охлаждения — `su -c 'settings get system fan_state_of_mode'` (0 быстрое, 1 сбалансированное). Это добавлено в правило «Device status» в `SOUL.md` (нужен `/new`) и в утреннюю сводку `morning_digest.sh` (с 21.12.2026): строка «Батарея: …% (charging), 31.2 °C; зарядка: да/нет» и «Охлаждение: …».

**Не хватает памяти (OOM).**
- Смотрите `MemAvailable` в `/status`; не запускайте SDXL+Vision+тяжёлые агентские задачи одновременно; при необходимости переключитесь на более лёгкую модель (Qwen3-30B — меньше RAM, 7–8B — ещё легче). Swap 12 ГБ помогает, но медленно.

**Нужно откатить модель/слот.**
- `python ~/.hermes/skills/model-control/model_control.py switch "Умный универсал"` (или другой слот). В крайнем случае вручную поправьте `SOURCE` в `~/.hermes/npu-active.conf` и перезапустите helper/NPU-сервер.
