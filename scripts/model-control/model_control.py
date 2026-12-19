#!/data/data/com.termux/files/usr/bin/python
# -*- coding: utf-8 -*-
"""Model slot control for Hermes Agent (npu-helper on 127.0.0.1:9120).

Commands:
  status                    показать активную модель, память, здоровье сервисов
  slots (или list)          показать слоты и назначенные модели
  switch <слот|файл> [--delay N] [--now]
                            переключить активную модель (по умолчанию через 45 с,
                            чтобы агент успел ответить до перезапуска gateway)
"""
import sys, os, re, json, time, subprocess, shlex, urllib.request, urllib.error

HELPER = "http://127.0.0.1:9120"
HERMES_HOME = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOG = os.path.join(HERMES_HOME, "logs", "model-switch.log")
DEFAULT_DELAY = 45

SLOTS = [
    ("smart", "Умный универсал", re.compile(r"умный\s+универсал", re.I),
     ["умный универсал", "умный", "gpt-oss", "gpt oss", "основная", "main"]),
    ("fast_univ", "Быстрый универсал", re.compile(r"быстрый\s+универсал", re.I),
     ["быстрый универсал", "дублёр", "дублер", "qwen3-30b", "qwen 30b"]),
    ("coder", "Мега кодер / быстрый кодер", re.compile(r"кодер", re.I),
     ["мега кодер", "кодер", "быстрый кодер", "coder"]),
    ("cyber", "Кибербез", re.compile(r"кибербез", re.I),
     ["кибербез", "кибер", "cyber", "cyberbez", "qwen3.5-9b", "qwen3.5 cyber"]),
    ("universal14", "Универсал 14B", re.compile(r"универсал\s*14b", re.I),
     ["универсал 14b", "универсал14b", "14b", "qwen3-14b"]),
    ("agent", "Агент-резерв", re.compile(r"hermes-4|агент-резерв", re.I),
     ["агент", "агент-резерв", "hermes-4", "hermes 4", "hermes"]),
    ("fast_reserve", "Быстрый резерв", re.compile(r"быстрый\s+резерв", re.I),
     ["быстрый резерв", "резерв", "deepseek", "deepseek v2"]),
]


def _get(path, timeout=8):
    with urllib.request.urlopen(HELPER + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _post(path, body, timeout=15):
    req = urllib.request.Request(HELPER + path, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _norm(s):
    s = str(s or "").lower().replace("ё", "е")
    s = re.sub(r"[^0-9a-zа-я._:+\- ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _gb(n):
    try:
        return "%.2f ГБ" % (float(n) / 1e9)
    except Exception:
        return "?"


def _state():
    st = _get("/status")
    models = _get("/models", timeout=25).get("models") or []
    return st, models


def _slot_map(models):
    res = {}
    for key, title, rx, aliases in SLOTS:
        m = next((x for x in models if rx.search(str(x.get("label") or x.get("name") or ""))), None)
        res[key] = m
    return res


def _active_model(st, models):
    a = (st or {}).get("active") or {}
    af = a.get("file") or ""
    m = next((x for x in models if x.get("file") == af), None)
    if m:
        return m
    return {"file": af, "label": a.get("name") or a.get("alias") or af, "alias": a.get("alias") or "", "size_bytes": 0, "active": True}


def cmd_status():
    st, models = _state()
    a = (st or {}).get("active") or {}
    mem = (st or {}).get("mem") or {}
    job = (st or {}).get("job") or {}
    print("Активная модель: %s" % (a.get("name") or a.get("alias") or "?"))
    print("Файл: %s" % (a.get("file") or "?"))
    print("Alias: %s · ctx: %s" % (a.get("alias") or "?", a.get("ctx") or "?"))
    print("NPU: %s · gateway: %s · root: %s" % (
        "ok" if (st or {}).get("npu_health") else "down",
        (st or {}).get("gateway"), (st or {}).get("root")))
    if mem:
        print("Память: доступно %s из %s · swap свободно %s" % (
            _gb(mem.get("MemAvailable")), _gb(mem.get("MemTotal")), _gb(mem.get("SwapFree"))))
    if job and job.get("stage") not in (None, "", "done", "error"):
        print("Операция helper: %s %s%% — %s" % (job.get("stage"), job.get("percent"), job.get("message") or ""))
    else:
        print("Операция helper: idle")


def cmd_slots():
    st, models = _state()
    act = _active_model(st, models)
    smap = _slot_map(models)
    print("Активна сейчас: %s (%s)" % (act.get("label") or act.get("file"), act.get("file")))
    print("")
    for key, title, rx, aliases in SLOTS:
        m = smap.get(key)
        if not m:
            print("- %s: не назначена" % title)
            continue
        mark = " [АКТИВНА]" if m.get("file") == act.get("file") else ""
        print("- %s: %s — %s (%s, ctx %s)%s" % (
            title, m.get("label") or m.get("name") or "", m.get("file"),
            _gb(m.get("size_bytes")), m.get("target_ctx") or m.get("n_ctx_train") or "?", mark))
    print("")
    print("Команда переключения: switch \"<слот>\" (например: switch \"Кибербез\").")


def _resolve(target, models):
    t = _norm(target)
    if not t:
        return None, "Не указан целевой слот/модель."
    # 1) точное совпадение с алиасами/названиями слотов
    for key, title, rx, aliases in SLOTS:
        names = [_norm(x) for x in ([title, key] + aliases)]
        if t in names or _norm(target) == _norm(title):
            m = next((x for x in models if rx.search(str(x.get("label") or x.get("name") or ""))), None)
            if m:
                return m, ""
    # 2) вхождение алиаса слота в запрос (или наоборот)
    found = {}
    for key, title, rx, aliases in SLOTS:
        for a in [_norm(title), _norm(key)] + [_norm(x) for x in aliases]:
            if len(a) < 3:
                continue
            if a in t or (len(t) >= 4 and t in a):
                m = next((x for x in models if rx.search(str(x.get("label") or x.get("name") or ""))), None)
                if m:
                    found[m["file"]] = m
    # 3) прямое совпадение/вхождение в label/file/base_name/alias
    for m in models:
        fields = [_norm(m.get(k)) for k in ("file", "label", "name", "base_name", "alias", "file") if m.get(k)]
        if any(t == f or (len(t) >= 4 and t in f) for f in fields):
            found[m["file"]] = m
    if len(found) == 1:
        return list(found.values())[0], ""
    if len(found) > 1:
        opts = "; ".join("%s — %s" % (x.get("label") or x.get("name"), x.get("file")) for x in found.values())
        return None, "Неоднозначно: подходит несколько моделей: " + opts + ". Уточни слот."
    return None, "Не нашёл слот/модель «%s». Доступные слоты: %s" % (
        target, ", ".join(title for _, title, _, _ in SLOTS))


def _log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def cmd_do_deploy(fn):
    try:
        r = _post("/deploy", {"file": fn}, timeout=30)
        _log("deploy requested OK for %s: %s" % (fn, str(r)[:200]))
    except Exception as e:
        _log("deploy FAILED for %s: %s" % (fn, str(e)[:300]))


def cmd_switch(target, delay=DEFAULT_DELAY, now=False):
    st, models = _state()
    m, err = _resolve(target, models)
    if not m:
        print("ОШИБКА: " + err)
        return 2
    act = _active_model(st, models)
    if m.get("file") == act.get("file"):
        print("Уже активна: %s (%s). Переключение не требуется." % (m.get("label") or m.get("file"), m.get("file")))
        return 0
    job = (st or {}).get("job") or {}
    if job.get("stage") not in (None, "", "done", "error"):
        print("ОШИБКА: helper сейчас занят операцией «%s» (%s%%). Попробуй чуть позже." % (
            job.get("stage"), job.get("percent") or 0))
        return 3
    fn = m["file"]
    title = m.get("label") or m.get("name") or fn
    if now:
        try:
            _post("/deploy", {"file": fn}, timeout=20)
        except Exception as e:
            print("ОШИБКА запуска deploy: " + str(e)[:300])
            return 1
        print("OK: запускаю немедленное переключение на «%s» (%s)." % (title, fn))
        return 0
    delay = max(5, int(delay))
    script = os.path.abspath(__file__)
    py = sys.executable or "/data/data/com.termux/files/usr/bin/python"
    sh = "/system/bin/sh"
    if not os.path.exists(sh):
        sh = "/data/data/com.termux/files/usr/bin/sh"
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        logf = open(LOG, "ab")
    except Exception:
        logf = subprocess.DEVNULL
    inner = "sleep %d; exec %s %s --do-deploy %s" % (
        delay, shlex.quote(py), shlex.quote(script), shlex.quote(fn))
    subprocess.Popen([sh, "-c", inner], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                     start_new_session=True, close_fds=True)
    _log("scheduled switch to %s (%s) in %d s (target was '%s')" % (fn, title, delay, target))
    print("OK: переключение на «%s» (%s) запланировано через %d с." % (title, fn, delay))
    print("Сейчас НЕ жди переключения: сразу ответь пользователю коротким подтверждением (какой слот выбран и что Hermes перезапустится примерно через минуту).")
    print("После перезапуска диалог можно продолжать — история сохранится.")
    return 0


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd = args[0].lower()
    try:
        if cmd in ("status", "статус"):
            cmd_status(); return 0
        if cmd in ("slots", "list", "слоты", "список"):
            cmd_slots(); return 0
        if cmd in ("switch", "переключить", "переключи", "deploy"):
            rest = args[1:]
            delay = DEFAULT_DELAY
            now = False
            target_parts = []
            i = 0
            while i < len(rest):
                a = rest[i]
                if a == "--now":
                    now = True; i += 1; continue
                if a == "--delay" and i + 1 < len(rest):
                    delay = int(rest[i + 1]); i += 2; continue
                if a.startswith("--delay="):
                    delay = int(a.split("=", 1)[1]); i += 1; continue
                target_parts.append(a); i += 1
            target = " ".join(target_parts).strip()
            return cmd_switch(target, delay=delay, now=now)
        if cmd == "--do-deploy":
            fn = args[1] if len(args) > 1 else ""
            if fn:
                cmd_do_deploy(fn)
            return 0
        print("Неизвестная команда: %s\n" % args[0])
        print(__doc__)
        return 2
    except urllib.error.URLError as e:
        print("ОШИБКА: helper 127.0.0.1:9120 недоступен: " + str(e)[:200])
        return 1
    except Exception as e:
        print("ОШИБКА: " + str(e)[:300])
        return 1


if __name__ == "__main__":
    sys.exit(main())
