---
name: photo-edit
description: "Редактирование присланного фото: убрать/заменить объект по цветной пометке (inpainting), изменить выражение лица/детали по инструкции (InstructPix2Pix) или перерисовать/перегенерировать фото в стиле: качественное аниме — Animagine XL 4.0 Opt, быстрый restyle/другая живопись — SDXL-Turbo. Используй для изменения существующего фото, а не для рисования новой картинки."
---

# Photo Edit — редактирование присланного фото

## When to Use

Вызывай этот скилл, когда пользователь присылает фото и просит его **изменить**:
- «убери лопату», «сотри объект», «замени лопату на зонт/велосипед», «убери человека на фоне» — **inpaint по пометке**;
- «сделай лицо весёлым/улыбку», «поменяй одежду», «добавь очки», «сделай фон размытым», «измени цвет» — **instruct** (текстовая инструкция без маски).

Не используй `image_generate` для редактирования существующего фото — он генерирует новую картинку с нуля и не сохраняет лицо/фон.

## Как найти фото

1. В сообщении пользователя с фото Hermes показывает описание и путь вида:
   `[The user sent an image~ Here's what I can see ...]` + `... image_url: /data/data/com.termux/files/home/.hermes/cache/documents/native-inputs/<hash>/img_<id>.jpg`
   (или `[User sent an image: /data/data/com.termux/files/home/.hermes/cache/images/img_<id>.jpg]`) — **бери этот путь** (подходят оба варианта, helper разрешает `cache/images`, `cache/documents`, `images`).
2. Если путь не виден, скрипт сам возьмёт самый свежий файл из `~/.hermes/cache/images/` (не передавай `--image` или передай `--image latest`).

## Команда

Полный путь к Python: `/data/data/com.termux/files/usr/bin/python`.
Скрипт: `/data/data/com.termux/files/home/.hermes/skills/photo-edit/sd_edit.py`.

**Важно:** при запуске через `terminal` обязательно передавай `timeout: 600` (скрипт идёт 3–5 мин; дефолтные 180 с оборвут вызов, хотя процесс продолжит работать в фоне — тогда повторный запуск создаст дубль). Если скрипт уже идёт, helper вернёт ошибку «Уже идёт генерация/редактирование».

### 1. Текстовая правка (без маски): улыбка, выражение лица, одежда, мелкие изменения

```sh
/data/data/com.termux/files/usr/bin/python /data/data/com.termux/files/home/.hermes/skills/photo-edit/sd_edit.py \
  --mode instruct --image /путь/к/фото.jpg \
  --prompt "make the person smile, happy facial expression, natural look"
```

- Промпт — короткая инструкция **на английском**: «make the person smile», «add sunglasses», «change jacket to red».
- Работает 1–4 минуты (SD1.5 InstructPix2Pix + апскейл до исходного размера).

### 2. Удаление/замена объекта по пометке (inpaint)

Пользователь должен **закрасить объект ярко-розовым/пурпурным (magenta) маркером** в редакторе фото Telegram (кисть/маркер) и прислать фото заново. Если пометки нет — не угадывай, попроси пользователя пометить объект magenta и прислать фото ещё раз.

```sh
/data/data/com.termux/files/usr/bin/python /data/data/com.termux/files/home/.hermes/skills/photo-edit/sd_edit.py \
  --mode inpaint --mask-color magenta --image /путь/к/помеченному/фото.jpg \
  --prompt "empty asphalt street, no shovel, natural background"
```

- `--prompt` описывает, **что должно быть на месте объекта** (для удаления: «empty street / natural background, no <object>»; для замены: «a bicycle leaning against the wall»).
- Можно `--negative "shovel, extra objects"`.
- Скрипт сам найдёт magenta-пиксели, построит маску и вызовет SD1.5 Inpainting. Если пометка не найдена — вернётся ошибка с кодом 3, тогда попроси пользователя пометить объект magenta.
- Для сложного фона/лиц качество SD1.5 ограничено; если результат плохой, честно скажи об этом.

### 3a. Качественное аниме — Animagine XL 4.0 Opt (`--mode animagine`)

Для запросов «перерисуй это фото в стиле аниме / Миядзаки / Ghibli / аниме-арт» и когда нужно **нормальное аниме-лицо** используй этот режим (а не `restyle`):

```sh
/data/data/com.termux/files/usr/bin/python /data/data/com.termux/files/home/.hermes/skills/photo-edit/sd_edit.py \
  --mode animagine --strength 0.55 --image /путь/к/фото.jpg \
  --prompt "1boy, solo, short black hair, round face, thick eyebrows, calm expression, black winter puffer jacket, fur-trimmed hood, standing, snowing, night, city street, gas station sign, glowing lights, upper body, ghibli style, watercolor, traditional media, soft lighting, warm colors, masterpiece, high score, great score, absurdres"
```

- Модель Animagine XL 4.0 Opt (SDXL-файнтюн на аниме), 25 шагов, CFG 5, Euler a, Karras, база 448×960 (для 582×1280), финал ресайзится к исходному размеру; ESRGAN не используется; negative-промпт (`lowres, bad anatomy, ...`) подставляется автоматически.
- Промпт — **Danbooru-теги на английском**, не свободный текст: `1boy/1girl, solo,` + внешность (цвет/длина волос, лицо, брови, выражение) + одежда + сцена + стиль (`ghibli style, watercolor, traditional media, ...`) + `masterpiece, high score, great score, absurdres`.
- `--strength`: 0.45–0.5 — сильнее сохраняет исходное лицо/позу; 0.55 — баланс (по умолчанию); 0.65–0.75 — сильнее перерисовывает.
- Время: **~6,5–7 мин** (тест 406.6 с: 14 шагов семплинга + VAE ~2 мин + возврат NPU). Передавай в terminal `timeout: 900`.
- Lightning-LoRA 8-step с Animagine не используем — даёт мыльные артефакты (проверено). `--mode restyle` (SDXL-Turbo) остаётся быстрым запасным вариантом (~3–4,5 мин) для не-аниме стилей или когда нужно быстрее, но лица у него грубее.

### 3. Перерисовка / регенерация фото (img2img, без маски, SDXL-Turbo)

Когда пользователь просит «перерисуй фото в стиле …», «сделай из фото картину/аниме/киберпанк/зиму», «перегенерируй это фото», «сделай похожее фото, но …» — используй `img2img` SDXL-Turbo:

```sh
/data/data/com.termux/files/usr/bin/python /data/data/com.termux/files/home/.hermes/skills/photo-edit/sd_edit.py \
  --mode restyle --strength 0.5 --image /путь/к/фото.jpg \
  --prompt "Studio Ghibli style anime illustration: a young man with short dark hair, round face, thick eyebrows, calm expression, wearing a black winter puffer jacket, standing in front of a gas station sign on a snowy city street at night, falling snow, detailed anime face, expressive eyes, clean line art, soft colors"
```

- **В промпте обязательно опиши самого человека/персонажа и одежду** (цвет и длина волос, форма лица, брови, выражение, куртка и т.п. — возьми из vision-описания фото) + сцену + желаемый стиль + «detailed anime face, expressive eyes, clean line art». Не пиши только стиль («Miyazaki style, pastel, dreamy») — иначе SDXL-Turbo потеряет лицо и нарисует случайного аниме-человека.
- «Миядзаки / Studio Ghibli» формулируй как `Studio Ghibli style anime illustration, hand-drawn, soft watercolor background, gentle colors, detailed expressive face` и всё равно с описанием внешности.
- `--upscaler auto` (по умолчанию): для restyle — RealESRGAN anime 6B (быстрый ~75 с, чёткие аниме-линии), для instruct/inpaint — RealESRGAN x4plus. Можно явно `--upscaler anime|real|none`.
- Время restyle ≈ 3–4.5 мин (генерация ~1.5–2 мин на 448×960 + аниме-апскейл ~1.5 мин); `--mode restyle-fast` (SD-Turbo) быстрее, но слабее следует промпту и хуже рисует лицо; `--mode regenerate` — strength 0.72 (сильно меняет лицо).
- `--strength`: 0.4–0.45 — мягкая стилизация (лицо сохраняется лучше); 0.5–0.6 — аниме/живопись (лицо перерисовывается, черты меняются); 0.7–0.85 — сильная перегенерация.
- Если просят одновременно убрать конкретный объект и перерисовать стиль — можно сначала `restyle`, затем при необходимости inpaint; или наоборот.

## Советы

- **Метить нужно только сам объект**, не закрашивая руку/тело/одежду человека: иначе модель нарисует в этой зоне что-то своё (в тесте закрашенная вместе с лопатой рука превратилась в руку с кофейным стаканом и сумкой). Края пометки могут быть чуть больше объекта — маска расширяется автоматически.
- Для удаления объекта: `--prompt "clean asphalt street, natural background, no shovel"` и `--negative "shovel, tool, pole, extra objects"`.
- Для замены: `--prompt "a bicycle leaning against the wall"`.
- Для лица: короткая инструкция `make the person smile gently, happy facial expression, natural photo`; InstructPix2Pix может слегка менять черты лица, особенно при широкой улыбке — если результат плохой, честно скажи пользователю.
- Время: instruct ≈ 3–4.5 мин, inpaint ≈ 3.5–5 мин (SD1.5 + RealESRGAN x4plus), restyle ≈ 3–4.5 мин (SDXL-Turbo + RealESRGAN anime 6B). По умолчанию результат апскейлится до исходного размера фото (до 2048 px).

## Ответ пользователю

- Возьми `path` из JSON-ответа скрипта (`/data/data/com.termux/files/home/.hermes/images/edit_....png`).
- Отправь результат строкой `MEDIA:<path>` и короткой подписью на языке пользователя (например: «Готово: убрал лопату с фото.»).
- Не вставляй ASCII-арт и не описывай картинку вместо отправки файла.
- При ошибке/таймауте сообщи текст ошибки простыми словами.
