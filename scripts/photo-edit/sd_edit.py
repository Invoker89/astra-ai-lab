#!/data/data/com.termux/files/usr/bin/python
# -*- coding: utf-8 -*-
"""Редактирование фото через helper (stable-diffusion.cpp: InstructPix2Pix / SD1.5 Inpainting).

Примеры:
  sd_edit.py --image /path/photo.jpg --prompt "make the person smile, happy facial expression"
  sd_edit.py --image /path/photo.jpg --mode inpaint --mask-color magenta \
      --prompt "empty asphalt street, no shovel, natural background"
  sd_edit.py --image /path/photo.jpg --mode restyle --strength 0.55 \
      --prompt "watercolor painting of the same scene, soft colors, detailed"
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

from PIL import Image, ImageChops

HOME = "/data/data/com.termux/files/home"
CACHE_DIR = HOME + "/.hermes/cache/images"
IMG_DIR = HOME + "/.hermes/images"
HELPER = "http://127.0.0.1:9120"

COLORS = {
    "magenta": (255, 0, 255),
    "pink": (255, 105, 180),
    "red": (255, 0, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "orange": (255, 140, 0),
}


def fail(msg, code=1, extra=None):
    out = {"ok": False, "error": msg}
    if extra:
        out.update(extra)
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(code)


def http_json(url, payload=None, timeout=30):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            body = {"error": "HTTP %s" % e.code}
        return e.code, body
    except Exception as e:
        return 0, {"error": str(e)}


def latest_cached_image():
    files = []
    try:
        for fn in os.listdir(CACHE_DIR):
            if fn.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                p = os.path.join(CACHE_DIR, fn)
                if os.path.isfile(p):
                    files.append((os.path.getmtime(p), p))
    except Exception:
        pass
    files.sort()
    return files[-1][1] if files else ""


def parse_colors(spec):
    items = [x.strip().lower() for x in str(spec or "magenta").replace(";", ",").replace(" ", ",").split(",") if x.strip()]
    if not items or items == ["auto"]:
        items = ["magenta"]
    res = []
    for it in items:
        if it.startswith("#") and len(it) in (4, 7):
            h = it[1:]
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            try:
                res.append((int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
                continue
            except Exception:
                pass
        if it in COLORS:
            res.append(COLORS[it])
    return res


def color_pixel_count(path, spec, tol=80):
    colors = parse_colors(spec)
    if not colors:
        return 0
    try:
        rgb = Image.open(path).convert("RGB")
    except Exception:
        return 0
    if max(rgb.size) > 1600:
        s = 1600.0 / max(rgb.size)
        rgb = rgb.resize((max(1, int(rgb.size[0] * s)), max(1, int(rgb.size[1] * s))), Image.LANCZOS)
    channels = rgb.split()
    total = 0
    for c in colors:
        d = None
        for ch, cval in zip(channels, c):
            dd = ImageChops.difference(ch, Image.new("L", rgb.size, cval))
            d = dd if d is None else ImageChops.lighter(d, dd)
        m = d.point(lambda v, _t=tol: 255 if v <= _t else 0)
        total += m.histogram()[255]
    return total


def parse_rects(spec):
    rects = []
    for part in str(spec or "").split(";"):
        part = part.strip()
        if not part:
            continue
        try:
            vals = [float(x) for x in part.replace(" ", ",").split(",") if x.strip()]
            if len(vals) >= 4:
                rects.append(vals[:4])
        except Exception:
            pass
    return rects


def main():
    ap = argparse.ArgumentParser(description="Редактирование фото (InstructPix2Pix / Inpainting) через локальный helper")
    ap.add_argument("--image", default="", help="путь к фото (по умолчанию — самый свежий файл в ~/.hermes/cache/images)")
    ap.add_argument("--prompt", required=True, help="что сделать (на английском для лучшего качества)")
    ap.add_argument("--mode", choices=["auto", "instruct", "inpaint", "restyle", "restyle-fast", "regenerate", "animagine", "anime", "animagine-full"], default="auto")
    ap.add_argument("--strength", type=float, default=0.0, help="сила изменения для restyle/img2img (0.3–0.8) или inpainting (0.5–1.0)")
    ap.add_argument("--mask-color", default="magenta", help="цвет(а) пометки: magenta, pink, red, green, blue, yellow, orange или #hex")
    ap.add_argument("--mask-tolerance", type=int, default=80)
    ap.add_argument("--mask-rects", default="", help="прямоугольники 'x0,y0,x1,y1;...' (нормированные 0..1 или пиксели)")
    ap.add_argument("--mask-path", default="", help="готовая маска (PNG)")
    ap.add_argument("--negative", default="")
    ap.add_argument("--steps", type=int, default=0)
    ap.add_argument("--cfg-scale", type=float, default=0.0)
    ap.add_argument("--img-cfg-scale", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=-1)
    ap.add_argument("--no-upscale", action="store_true")
    ap.add_argument("--upscaler", choices=["auto", "anime", "real", "none"], default="auto", help="апскейлер: auto (anime для restyle, real для instruct/inpaint), anime (RealESRGAN anime 6B, быстро), real (x4plus), none")
    ap.add_argument("--timeout", type=int, default=0, help="таймаут ожидания, с (по умолчанию 900; animagine 1800, animagine-full 3600)")
    ap.add_argument("--helper", default=HELPER)
    args = ap.parse_args()

    image = args.image.strip()
    if not image or image.lower() in ("latest", "auto", "last"):
        image = latest_cached_image()
    if not image or not os.path.isfile(image):
        fail("Фото не найдено. Передайте путь из сообщения [User sent an image: ...] или пришлите фото ещё раз.", 2)
    image = os.path.abspath(image)

    rects = parse_rects(args.mask_rects)
    has_geom_mask = bool(rects or args.mask_path.strip())
    colors = parse_colors(args.mask_color)
    tol = max(20, min(160, int(args.mask_tolerance or 80)))
    mask_px = 0
    if not has_geom_mask:
        mask_px = color_pixel_count(image, args.mask_color, tol)

    mode = args.mode
    if mode == "auto":
        mode = "inpaint" if (has_geom_mask or mask_px > 60) else "instruct"
    if mode == "inpaint" and not has_geom_mask and mask_px <= 60:
        fail("На фото не найдена цветная пометка (%s). Попросите пользователя закрасить объект ярко-розовым/пурпурным маркером (magenta, #FF00FF) в редакторе фото Telegram и прислать фото заново." % args.mask_color, 3,
             {"mask_pixels": mask_px})
    if mode in ("restyle", "restyle-fast", "regenerate", "animagine", "anime", "animagine-full") and mask_px > 60 and not args.strength:
        print("note: цветная пометка на фото игнорируется в режиме %s (нужен --mode inpaint для inpainting)" % mode, file=sys.stderr)
    if mode == "regenerate":
        mode = "restyle"
        if not args.strength:
            args.strength = 0.72

    model = {"inpaint": "inpaint", "instruct": "instruct", "restyle": "img2img", "restyle-fast": "img2img-fast",
             "animagine": "animagine", "anime": "animagine", "animagine-full": "animagine-full"}.get(mode, "instruct")
    if not args.timeout:
        args.timeout = 3600 if mode == "animagine-full" else (1800 if mode in ("animagine", "anime") else 900)
    body = {
        "image": image,
        "prompt": args.prompt.strip(),
        "model": model,
        "upscale": not args.no_upscale,
        "seed": args.seed,
    }
    if args.upscaler and args.upscaler != "auto":
        body["upscaler"] = args.upscaler
    if args.negative.strip():
        body["negative_prompt"] = args.negative.strip()
    if args.steps:
        body["steps"] = args.steps
    if args.strength:
        body["strength"] = args.strength
    if args.cfg_scale:
        body["cfg_scale"] = args.cfg_scale
    if args.img_cfg_scale:
        body["img_cfg_scale"] = args.img_cfg_scale
    if mode == "inpaint":
        mask = {"color": args.mask_color, "tolerance": tol}
        if rects:
            mask["rects"] = rects
        if args.mask_path.strip():
            mask["path"] = args.mask_path.strip()
        body["mask"] = mask

    st, resp = http_json(args.helper + "/sd/edit", body, timeout=30)
    if st not in (200, 202) or not resp.get("ok"):
        fail("Helper отклонил запрос (%s): %s" % (st, resp.get("error") or resp), 1)

    t0 = time.time()
    last_msg = ""
    while True:
        time.sleep(2.5)
        st, s = http_json(args.helper + "/sd/status", timeout=10)
        job = (s or {}).get("job") or {}
        msg = str(job.get("message") or "")
        pct = job.get("percent")
        if msg and msg != last_msg:
            last_msg = msg
            print("progress: %s%% %s" % (pct, msg), file=sys.stderr, flush=True)
        stage = job.get("stage")
        if stage == "done":
            name = job.get("file") or ""
            path = os.path.join(IMG_DIR, name)
            if not name or not os.path.isfile(path):
                fail("Готово, но файл результата не найден (%s)" % name, 1)
            print(json.dumps({
                "ok": True, "mode": mode, "path": path, "file": name,
                "seconds": job.get("seconds"), "width": job.get("width"), "height": job.get("height"),
                "model": job.get("model_name") or job.get("model"), "prompt": args.prompt.strip(),
            }, ensure_ascii=False))
            return
        if stage == "error":
            fail("Ошибка редактирования: %s" % (job.get("error") or job.get("message") or "неизвестно"), 1)
        if time.time() - t0 > args.timeout:
            fail("Таймаут ожидания (%s с)" % args.timeout, 2)


if __name__ == "__main__":
    main()
