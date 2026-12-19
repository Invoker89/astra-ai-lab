---
name: photo-edit
description: "Редактирование присланного фото: убрать/заменить объект по цветной пометке (inpainting) или изменить выражение лица/детали по текстовой инструкции (InstructPix2Pix). Используй для изменения существующего фото, а не для рисования новой картинки."
---

# Photo Edit — редактирование присланного фото

## When to Use

Вызывай этот скилл, когда пользователь присылает фото и просит его **изменить**:
- «убери лопату», «сотри объект», «замени лопату на зонт/велосипед», «убери человека на фоне» — **inpaint по пометке**;
- «сделай лицо весёлым/улыбку», «поменяй одежду», «добавь очки», «сделай фон размытым», «измени цвет» — **instruct** (текстовая инструкция без маски).

Не используй `image_generate` для редактирования существующего фото — он генерирует новую картинку с нуля и не сохраняет лицо/фон.

## Как найти фото

1. В сообщении пользователя с фото Hermes пишет путь: `[User sent an image: /data/data/com.termux/files/home/.hermes/cache/images/img_....jpg]` — бери этот путь.
2. Если путь не виден, скрипт сам возьмёт самый свежий файл из `~/.hermes/cache/images/` (не передавай `--image` или передай `--image latest`).

## Команда

Полный путь к Python: `/data/data/com.termux/files/usr/bin/python`.
Скрипт: `/data/data/com.termux/files/home/.hermes/skills/photo-edit/sd_edit.py`.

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

## Советы

- **Метить нужно только сам объект**, не закрашивая руку/тело/одежду человека: иначе модель нарисует в этой зоне что-то своё (в тесте закрашенная вместе с лопатой рука превратилась в руку с кофейным стаканом и сумкой). Края пометки могут быть чуть больше объекта — маска расширяется автоматически.
- Для удаления объекта: `--prompt "clean asphalt street, natural background, no shovel"` и `--negative "shovel, tool, pole, extra objects"`.
- Для замены: `--prompt "a bicycle leaning against the wall"`.
- Для лица: короткая инструкция `make the person smile gently, happy facial expression, natural photo`; InstructPix2Pix может слегка менять черты лица, особенно при широкой улыбке — если результат плохой, честно скажи пользователю.
- Время: instruct ≈ 3–4.5 мин, inpaint ≈ 3–4 мин (модели SD1.5 на Adreno + Real-ESRGAN). По умолчанию результат апскейлится до исходного размера фото (до 2048 px).

## Ответ пользователю

- Возьми `path` из JSON-ответа скрипта (`/data/data/com.termux/files/home/.hermes/images/edit_....png`).
- Отправь результат строкой `MEDIA:<path>` и короткой подписью на языке пользователя (например: «Готово: убрал лопату с фото.»).
- Не вставляй ASCII-арт и не описывай картинку вместо отправки файла.
- При ошибке/таймауте сообщи текст ошибки простыми словами.
