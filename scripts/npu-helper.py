# -*- coding: utf-8 -*-
"""NPU model manager helper for Hermes on RedMagic Astra (Termux, 127.0.0.1:9120)."""
import copy
import glob
import json
import math
import os
import re
import shutil
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode, quote, urlsplit

HOME = "/data/data/com.termux/files/home"
PREFIX = "/data/data/com.termux/files/usr"
ADB = PREFIX + "/bin/adb"
HERMES = PREFIX + "/bin/hermes"
SERIAL = "127.0.0.1:5555"
CONF_DEV = "/data/local/tmp/npu-active.conf"
LAUNCHER = "/data/local/tmp/hex-server-generic.sh"
CONF_LOCAL = HOME + "/.hermes/npu-active.conf"
LOG_DIR = HOME + "/.hermes/logs"
MODEL_DIRS = [HOME + "/.hermes/models", HOME + "/models"]

ENV = dict(os.environ)
ENV.update({
    "HOME": HOME,
    "PREFIX": PREFIX,
    "TMPDIR": PREFIX + "/tmp",
    "PATH": PREFIX + "/bin:" + PREFIX + "/bin/applets:" + os.environ.get("PATH", ""),
})

DEFAULT_ACTIVE = {
    "file": "NousResearch_Hermes-4-14B-Q4_K_M.gguf",
    "deployed": HOME + "/.hermes/models/NousResearch_Hermes-4-14B-Q4_K_M.gguf",
    "alias": "hermes-4-14b",
    "name": "Hermes-4-14B Q4_K_M",
    "ctx": 65536,
    "extra": "--rope-scaling yarn --rope-scale 1.6 --yarn-orig-ctx 40960",
}

# --- root (Magisk su) с fallback на adb ---
SU = None
for _c in ("/product/bin/su", PREFIX + "/bin/su", "/system/bin/su", "/system/xbin/su"):
    if os.path.exists(_c):
        SU = _c
        break
if not SU:
    SU = shutil.which("su", path=ENV["PATH"])
ROOT_CACHE = {"ok": False, "ts": 0.0}


class _R:
    def __init__(self, rc=0, out="", err=""):
        self.returncode = rc
        self.stdout = out
        self.stderr = err


def root_ok(refresh=False, ttl=15.0):
    """Есть ли root через Magisk su (кэш на ttl секунд)."""
    now = time.time()
    if not refresh and ROOT_CACHE["ok"] and now - ROOT_CACHE["ts"] < ttl:
        return True
    if not SU:
        ROOT_CACHE.update(ok=False, ts=now)
        return False
    try:
        r = subprocess.run([SU, "-c", "id"], capture_output=True, text=True, timeout=8, env=ENV)
        ok = r.returncode == 0 and "uid=0" in (r.stdout or "")
    except Exception:
        ok = False
    ROOT_CACHE.update(ok=ok, ts=now)
    return ok


def su_run(cmd, timeout=30):
    try:
        return subprocess.run([SU, "-c", cmd], capture_output=True, text=True, timeout=timeout, env=ENV)
    except subprocess.TimeoutExpired:
        return _R(124, "", "timeout")
    except Exception as e:
        return _R(1, "", str(e))


def root_spawn(cmd):
    return subprocess.Popen([SU, "-c", cmd], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env=ENV)

LOCK = threading.Lock()
JOB = None
ACTIVE_CACHE = None
META_CACHE = {}
TARGET_CTX = 65536

# ---------------- per-model tool profiles (platform_toolsets.api_server) ----------------
ALL_API_TOOLSETS = [
    "browser", "clarify", "code_execution", "connections", "cronjob", "delegation", "file",
    "image_gen", "memory", "session_search", "skills", "terminal", "todo", "tts", "vision", "web",
]
TOOL_PROFILES = {
    # супер-кодер: только код/терминал/веб/память
    "huihui-qwen3-coder-30b-a3b-instruct-abliterated-q2-k": ["terminal", "file", "code_execution", "web", "memory", "todo", "skills"],
    # умный универсал: полный набор
    "qwen3-30b-a3b-instruct-2507-q2-k": list(ALL_API_TOOLSETS),
    # кибербез: минимум
    "whiterabbitneo-2-5-qwen-2-5-coder-7b-obliterated-i1-q4-k-m": ["terminal", "file", "web", "code_execution", "memory", "skills"],
    # abliterated чат (tool-calling слабый): почти без инструментов
    "huihui-ai-qwen3-14b-abliterated-q4-k-m": ["memory", "todo", "session_search", "web"],
    # резерв: нативный Hermes-агент — полный набор; быстрый DeepSeek — как кодер
    "hermes-4-14b": list(ALL_API_TOOLSETS),
    "deepseek-coder-v2-lite-instruct-q2-k": ["terminal", "file", "code_execution", "web", "memory", "todo", "skills"],
}


def _current_api_toolsets():
    try:
        r = subprocess.run([HERMES, "tools", "list", "--platform", "api_server"], capture_output=True,
                           text=True, timeout=60, env=ENV, cwd=HOME)
    except Exception:
        return None
    en = set()
    for line in (r.stdout or "").splitlines():
        s2 = line.strip()
        if s2.startswith("✓"):
            parts = s2.split()
            if len(parts) >= 3:
                en.add(parts[2])
    return en


VLM_START = "/data/local/tmp/start-vlm-npu.sh"
VLM_STOP = "/data/local/tmp/stop-vlm-npu.sh"
VLM_BASE = "http://127.0.0.1:8084/v1"
# auxiliary.vision всегда смотрит на умный прокси 8083: он сам решает — резидентный VLM на NPU (лёгкая основная
# модель) или on-demand своп через helper /vision/acquire|release (тяжёлая основная модель).
VISION_PROXY_BASE = "http://127.0.0.1:8083/v1"
VLM_MIN_AVAIL = int(7.0 * 1024 ** 3)  # резидентно VLM на NPU — только при лёгкой основной (7B/8B, MemAvail ~11 ГБ); с GPT-OSS/30B (~5 ГБ) VLM съедает память и замедляет основную в 5–10 раз → там on-demand своп
VISION_SWAP_LOCK = threading.Lock()


def vlm_npu_health():
    try:
        st, body = http_get("http://127.0.0.1:8084/health", timeout=2.0)
        return st == 200 and '"ok"' in body
    except Exception:
        return False


def vision_acquire():
    """On-demand Vision (вызывает прокси 8083, когда основная модель тяжёлая): остановить основную NPU-модель
    и поднять VLM на NPU (8084). Возвращает True, если VLM поднялся."""
    with VISION_SWAP_LOCK:
        try:
            if npu_health():
                su_run("pkill -f 'bin/llama-server'", timeout=10)
                t0 = time.time()
                while time.time() - t0 < 25 and npu_health():
                    time.sleep(0.4)
            if not vlm_npu_health():
                su_run("sh " + VLM_START, timeout=30)
                t0 = time.time()
                while time.time() - t0 < 60 and not vlm_npu_health():
                    time.sleep(0.8)
            ok = vlm_npu_health()
            print("vision_acquire: ok=%s" % ok, flush=True)
            return ok
        except Exception as e:
            print("vision_acquire err:", e, flush=True)
            return False


def vision_release():
    """Остановить VLM на NPU (8084) и вернуть основную NPU-модель из /data/local/tmp/npu-active.conf."""
    with VISION_SWAP_LOCK:
        try:
            su_run("sh " + VLM_STOP, timeout=20)
            time.sleep(1.0)
            if not npu_health():
                su_run("sh " + LAUNCHER, timeout=30)
                t0 = time.time()
                while time.time() - t0 < 150 and not npu_health():
                    time.sleep(1.2)
            ok = npu_health()
            print("vision_release: ok=%s" % ok, flush=True)
            return ok
        except Exception as e:
            print("vision_release err:", e, flush=True)
            return False


def configure_vision(gjob=None):
    """Vision: auxiliary.vision всегда → умный прокси 8083. Резидентный VLM на NPU (8084) держим только при
    лёгкой основной модели (MemAvailable >= 5.5 ГБ); при тяжёлой — VLM-NPU остановлен, прокси сделает своп
    по запросу через /vision/acquire|release. Возвращает (base_url, config_changed)."""
    mem = mem_info().get("MemAvailable", 0)
    cfg_path = HOME + "/.hermes/config.yaml"
    before = ""
    try:
        before = open(cfg_path, "r", encoding="utf-8", errors="replace").read()
    except Exception:
        pass
    try:
        if mem >= VLM_MIN_AVAIL:
            if not vlm_npu_health():
                if gjob is not None:
                    _upd(gjob, stage="gateway", percent=100, message="Поднимаю VLM на NPU (8084) резидентно…")
                su_run("sh " + VLM_START, timeout=30)
                t0 = time.time()
                while time.time() - t0 < 60 and not vlm_npu_health():
                    time.sleep(1.0)
        else:
            su_run("sh " + VLM_STOP, timeout=20)
        subprocess.run([HERMES, "config", "set", "auxiliary.vision.base_url", VISION_PROXY_BASE],
                       capture_output=True, text=True, timeout=40, env=ENV, cwd=HOME)
        subprocess.run([HERMES, "config", "set", "auxiliary.vision.model", "qwen3-vl-2b-instruct"],
                       capture_output=True, text=True, timeout=40, env=ENV, cwd=HOME)
        after = ""
        try:
            after = open(cfg_path, "r", encoding="utf-8", errors="replace").read()
        except Exception:
            pass
        changed = (before != after)
        print("vision mode: proxy 8083, vlm_resident=%s (MemAvailable=%.1f GB, changed=%s)" % (
            vlm_npu_health(), mem / 1e9, changed), flush=True)
        return VISION_PROXY_BASE, changed
    except Exception as e:
        print("configure_vision err:", e, flush=True)
        return None, False


def apply_tool_profile(alias):
    """Выставляет platform_toolsets.api_server под профиль модели. Возвращает (changed, enabled_list)."""
    desired = set(TOOL_PROFILES.get(alias or "", ALL_API_TOOLSETS))
    cur = _current_api_toolsets()
    if cur is None:
        return False, []
    known = set(ALL_API_TOOLSETS)
    cur_known = cur & known
    to_enable = sorted(desired - cur_known)
    to_disable = sorted(cur_known - desired)
    changed = False
    for name in to_enable:
        try:
            subprocess.run([HERMES, "tools", "enable", "--platform", "api_server", name],
                           capture_output=True, text=True, timeout=40, env=ENV, cwd=HOME)
            changed = True
        except Exception:
            pass
    for name in to_disable:
        try:
            subprocess.run([HERMES, "tools", "disable", "--platform", "api_server", name],
                           capture_output=True, text=True, timeout=40, env=ENV, cwd=HOME)
            changed = True
        except Exception:
            pass
    print("tool profile %s: +%s -%s" % (alias, to_enable, to_disable), flush=True)
    return changed, sorted(desired)


def shq(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def adb(args, timeout=30):
    """Универсальный «удалённый» вызов: через root (su), без root — через adb (fallback)."""
    if root_ok():
        op = args[0] if args else ""
        if op == "shell":
            return su_run(args[1] if len(args) > 1 else "", timeout=timeout)
        if op == "get-state":
            return _R(0, "device", "")
        if op == "start-server":
            return _R(0, "", "")
        if op == "connect":
            return _R(0, "connected", "")
        if op == "push" and len(args) >= 3:
            src, dst = args[1], args[2]
            return su_run("mkdir -p %s && cp %s %s && chmod 644 %s" % (
                shq(os.path.dirname(dst)), shq(src), shq(dst), shq(dst)), timeout=timeout)
    try:
        return subprocess.run([ADB, "-s", SERIAL] + args, capture_output=True, text=True, timeout=timeout, env=ENV)
    except subprocess.TimeoutExpired:
        return _R(124, "", "timeout")
    except Exception as e:
        return _R(1, "", str(e))


def ensure_adb():
    if root_ok(refresh=True):
        return True
    r = adb(["get-state"], timeout=6)
    if r.returncode == 0 and (r.stdout or "").strip() == "device":
        return True
    try:
        subprocess.run([ADB, "start-server"], capture_output=True, timeout=15, env=ENV)
    except Exception:
        pass
    adb(["connect", SERIAL], timeout=10)
    time.sleep(0.6)
    r = adb(["get-state"], timeout=8)
    return r.returncode == 0 and (r.stdout or "").strip() == "device"


def adb_ready():
    if root_ok():
        return True
    r = adb(["get-state"], timeout=5)
    return r.returncode == 0 and (r.stdout or "").strip() == "device"


def remote_size(path):
    if not path:
        return None
    r = adb(["shell", "stat -c %%s %s 2>/dev/null" % shq(path)], timeout=10)
    try:
        return int((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        return None


def remote_log_tail(n=25):
    r = adb(["shell", "tail -n %d /data/local/tmp/hexserver.log 2>/dev/null" % n], timeout=10)
    return (r.stdout or "")[-2500:]


def http_get(url, timeout=2.5, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def npu_health():
    try:
        st, body = http_get("http://127.0.0.1:8080/health", timeout=2.0)
        return st == 200 and '"ok"' in body
    except Exception:
        return False


def gateway_status():
    try:
        key = ""
        try:
            key = open(HOME + "/.hermes/api_server_key.txt").read().strip()
            if key.startswith("KEY="):
                key = key[4:].strip()
        except Exception:
            pass
        req = urllib.request.Request("http://127.0.0.1:8642/v1/models",
                                     headers={"Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=2.5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


# ---------------- Hugging Face proxy (all GGUF models, sorting, pagination) ----------------
HF_API = "https://huggingface.co/api/models"
HF_BASE = "https://huggingface.co"
HF_UA = "HermesApp/0.7 (Android; local)"
HF_TOKEN_FILE = HOME + "/.hermes/hf_token.txt"
BOOKMARKS_FILE = HOME + "/.hermes/hf_bookmarks.json"
BOOKMARKS_LOCK = threading.Lock()
HF_TOKEN_CACHE = {"token": "", "ts": 0.0, "info": None}
HF_DL = None
HF_DL_ITEMS = []
HF_DL_CANCEL = threading.Event()
HF_DL_STATE_FILE = HOME + "/.hermes/hf_download_state.json"
HF_QUEUE_FILE = HOME + "/.hermes/hf_download_queue.json"
LABELS_FILE = HOME + "/.hermes/model_labels.json"
HF_QUEUE = []
_QUANT_RE = re.compile(r"(?:IQ|Q)\d[_A-Z0-9]*|F16|BF16|F32", re.IGNORECASE)
_SPLIT_RE = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.IGNORECASE)

# ---------------- дополнительные источники моделей ----------------
HF_MIRROR_BASE = "https://hf-mirror.com"
MODELSCOPE_API = "https://www.modelscope.cn/api/v1"
MODELSCOPE_BASE = "https://www.modelscope.cn"
OLLAMA_REG = "https://registry.ollama.ai/v2"
DOWNLOAD_SOURCES = {
    "hf": {"title": "Hugging Face", "kind": "repo", "fields": ["repo", "paths"]},
    "hf-mirror": {"title": "hf-mirror.com (зеркало HF)", "kind": "repo", "fields": ["repo", "paths"]},
    "modelscope": {"title": "ModelScope", "kind": "repo", "fields": ["repo", "paths"]},
    "ollama": {"title": "Ollama Registry", "kind": "ollama", "fields": ["model"]},
    "url": {"title": "Прямая ссылка", "kind": "url", "fields": ["url", "filename"]},
}


def _hf_base_for(source):
    s = str(source or "hf").strip().lower()
    if s == "hf":
        return HF_BASE
    if s == "hf-mirror":
        return HF_MIRROR_BASE
    raise ValueError("неизвестный источник: " + s)


def _api_fetch_json(url, timeout=25, method="GET", body=None, headers=None, opener=None):
    h = {"User-Agent": HF_UA, "Accept": "application/json"}
    if headers:
        h.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    op = opener or urllib.request.build_opener()
    with op.open(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
        return (json.loads(raw) if raw.strip() else {})



def read_hf_token():
    try:
        with open(HF_TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def mask_token(tok):
    tok = str(tok or "")
    if not tok:
        return ""
    if len(tok) <= 10:
        return "***"
    return tok[:5] + "…" + tok[-4:]


def hf_headers(token="", accept="application/json"):
    h = {"User-Agent": HF_UA, "Accept": accept}
    if token:
        h["Authorization"] = "Bearer " + token
    return h


def hf_get_json(url, timeout=25, token=None, fallback_anon=False):
    tok = read_hf_token() if token is None else token

    def _once(t):
        req = urllib.request.Request(url, headers=hf_headers(t))
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, json.loads(r.read().decode("utf-8", "replace"))
    try:
        return _once(tok)
    except urllib.error.HTTPError as e:
        # Битый/просроченный токен не должен ломать публичный поиск и листинг файлов.
        if fallback_anon and tok and e.code in (401, 403):
            return _once("")
        raise


def hf_token_info(force=False):
    tok = read_hf_token()
    if not tok:
        return {"configured": False, "valid": None, "user": None, "masked": "", "error": ""}
    now = time.time()
    cached = HF_TOKEN_CACHE.get("info")
    if not force and cached and HF_TOKEN_CACHE.get("token") == tok and now - float(HF_TOKEN_CACHE.get("ts") or 0) < 60:
        info = dict(cached)
        info["configured"] = True
        info["masked"] = mask_token(tok)
        return info
    info = {"configured": True, "valid": False, "user": None, "masked": mask_token(tok), "error": ""}
    try:
        st, hd, data = hf_get_json(HF_BASE + "/api/whoami-v2", timeout=12, token=tok)
        if isinstance(data, dict) and (data.get("name") or data.get("id")):
            info["valid"] = True
            info["user"] = {"name": data.get("name") or data.get("id"), "type": data.get("type") or "",
                            "fullname": data.get("fullname") or ""}
        else:
            info["error"] = "неожиданный ответ Hugging Face"
    except urllib.error.HTTPError as e:
        info["error"] = ("токен отклонён Hugging Face (HTTP %s)" % e.code) if e.code in (401, 403) else ("HTTP %s" % e.code)
    except Exception as e:
        info["error"] = "нет связи с Hugging Face: " + str(e)[:140]
    HF_TOKEN_CACHE.update({"token": tok, "ts": now, "info": dict(info)})
    return info


def save_hf_token(raw):
    global HF_TOKEN_CACHE
    tok = str(raw or "").strip()
    if tok.lower().startswith("bearer "):
        tok = tok[7:].strip()
    if not tok:
        try:
            os.remove(HF_TOKEN_FILE)
        except FileNotFoundError:
            pass
        except Exception as e:
            raise ValueError("Не удалось удалить токен: " + str(e)[:120])
        HF_TOKEN_CACHE = {"token": "", "ts": time.time(), "info": None}
        return {"configured": False, "valid": None, "user": None, "masked": "", "error": ""}
    if any(ch.isspace() for ch in tok):
        raise ValueError("Токен не должен содержать пробелы")
    try:
        st, hd, data = hf_get_json(HF_BASE + "/api/whoami-v2", timeout=15, token=tok)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ValueError("Hugging Face не принял токен (HTTP %s). Проверьте, что токен действителен и имеет право read." % e.code)
        raise ValueError("Не удалось проверить токен: HTTP %s" % e.code)
    except Exception as e:
        raise ValueError("Не удалось проверить токен (нет связи с Hugging Face?): " + str(e)[:120])
    name = data.get("name") or data.get("id") if isinstance(data, dict) else None
    if not name:
        raise ValueError("Hugging Face вернул неожиданный ответ при проверке токена")
    os.makedirs(os.path.dirname(HF_TOKEN_FILE), exist_ok=True)
    tmp = HF_TOKEN_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, HF_TOKEN_FILE)
    info = {"configured": True, "valid": True,
            "user": {"name": name, "type": (data.get("type") or ""), "fullname": (data.get("fullname") or "")},
            "masked": mask_token(tok), "error": ""}
    HF_TOKEN_CACHE = {"token": tok, "ts": time.time(), "info": dict(info)}
    return info


def hf_search(qs):
    source = (qs.get("source") or ["hf"])[0].strip().lower() or "hf"
    if source == "modelscope":
        return modelscope_search(qs)
    base = _hf_base_for(source)
    api = base + "/api/models"
    cursor = (qs.get("cursor") or [""])[0]
    if cursor:
        if not cursor.startswith(api + "?"):
            raise ValueError("bad cursor")
        url = cursor
    else:
        params = [("filter", "gguf"), ("limit", "20"), ("full", "true")]
        q = (qs.get("q") or [""])[0].strip()
        author = (qs.get("author") or [""])[0].strip()
        sort = (qs.get("sort") or ["downloads"])[0]
        if q:
            params.append(("search", q))
        if author:
            params.append(("author", author))
        smap = {"downloads": "downloads", "likes": "likes", "lastModified": "lastModified"}
        if sort in smap:
            params.append(("sort", smap[sort]))
            params.append(("direction", "-1"))
        url = api + "?" + urlencode(params)
    tok = "" if source == "hf-mirror" else None
    st, hd, data = hf_get_json(url, fallback_anon=True, token=tok)
    link = hd.get("link", "")
    m = re.search(r'<([^>]+)>;\s*rel="next"', link)
    nxt = m.group(1) if m else None
    total = hd.get("x-total-count")
    hits = []
    for x in data or []:
        rid = x.get("id") or ""
        if not rid:
            continue
        author = x.get("author") or (rid.split("/")[0] if "/" in rid else "")
        name = rid.split("/", 1)[1] if "/" in rid else rid
        tags = x.get("tags") or []
        gated = x.get("gated")
        pipe = x.get("pipeline_tag") or ""
        hits.append({
            "repo": rid, "author": author, "name": name,
            "downloads": int(x.get("downloads") or 0), "likes": int(x.get("likes") or 0),
            "lastModified": x.get("lastModified") or "",
            "createdAt": x.get("createdAt") or "",
            "gated": bool(gated), "gatedMode": gated if isinstance(gated, str) else "",
            "pipeline": pipe, "library": x.get("library_name") or "",
            "tags": tags[:12],
            "vision": bool(pipe == "image-text-to-text" or any(t in ("image-text-to-text", "vision", "multimodal") for t in tags)),
        })
    return {"hits": hits, "next": nxt, "total": int(total) if (total and str(total).isdigit()) else None,
            "url": url, "source": source}


def _hf_ram_total():
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
    except Exception:
        pass
    return 24 * (1 << 30)


def _hf_rough_fit(size):
    total = _hf_ram_total()
    need = int(size or 0) + (1 << 30)
    if need <= total * 0.5:
        return "fits-gpu"
    if need <= total * 0.8:
        return "fits-ram"
    return "too-big"


def _repo_validate(repo):
    repo = str(repo or "").strip()
    if not repo or "/" not in repo or ".." in repo:
        raise ValueError("некорректный репозиторий")
    return repo


def _group_gguf_files(entries):
    singles = []
    splits = {}
    for path, size in entries:
        lowname = path.rsplit("/", 1)[-1].lower()
        if not lowname.endswith(".gguf"):
            continue
        if any(x in lowname for x in ("mmproj", "imatrix")) or lowname.startswith(("dspark", "mtp-")) or "draft" in lowname:
            continue
        m = _SPLIT_RE.search(path)
        if m:
            splits.setdefault(path[:m.start()], []).append((int(m.group(1)), path, int(size)))
        else:
            singles.append((path, int(size)))
    groups = []
    for path, size in singles:
        base = path.rsplit("/", 1)[-1]
        m = _QUANT_RE.search(base)
        groups.append({"label": (m.group(0).upper() if m else base), "paths": [path],
                       "total_bytes": int(size), "fit": _hf_rough_fit(size)})
    for stem, parts in splits.items():
        parts.sort()
        base = stem.rsplit("/", 1)[-1]
        m = _QUANT_RE.search(base)
        total = sum(s for _, _, s in parts)
        groups.append({"label": (m.group(0).upper() if m else base), "paths": [p for _, p, _ in parts],
                       "total_bytes": total, "fit": _hf_rough_fit(total)})
    groups.sort(key=lambda g: g["total_bytes"], reverse=True)
    return groups


def hf_files(repo, source="hf"):
    """Листинг GGUF-файлов репозитория (HF, hf-mirror или ModelScope)."""
    source = str(source or "hf").strip().lower() or "hf"
    if source == "modelscope":
        return modelscope_files(repo)
    base = _hf_base_for(source)
    repo = _repo_validate(repo)
    url = base + "/api/models/" + quote(repo, safe="/") + "/tree/main?recursive=true"
    tok = "" if source == "hf-mirror" else None
    st, hd, files = hf_get_json(url, fallback_anon=True, token=tok)
    entries = []
    for f in files or []:
        path = str(f.get("path") or "")
        if path.lower().endswith(".gguf"):
            entries.append((path, int(f.get("size") or 0)))
    return {"files": _group_gguf_files(entries), "source": source}


def modelscope_search(qs):
    q = (qs.get("q") or [""])[0].strip()
    try:
        size = max(1, min(50, int((qs.get("size") or qs.get("limit") or ["24"])[0])))
    except Exception:
        size = 24
    try:
        page = max(1, int((qs.get("page") or ["1"])[0]))
    except Exception:
        page = 1
    gguf_only = (qs.get("gguf") or [""])[0] == "1"
    body = {"PageSize": size, "PageNumber": page, "SortBy": "Default", "Target": "",
            "SingleCriterion": [], "Name": q,
            "Criterion": ([{"category": "libraries", "predicate": "contains", "values": ["gguf"]}]
                          if gguf_only else [])}
    d = _api_fetch_json(MODELSCOPE_API + "/dolphin/models", timeout=30, method="PUT", body=body)
    if d.get("Code") not in (200, None):
        raise RuntimeError(str(d.get("Message") or "ModelScope вернул ошибку"))
    mod = (d.get("Data") or {}).get("Model") or {}
    models = mod.get("Models") or []
    hits = []
    for m in models:
        owner = str(m.get("Path") or "").strip()
        name = str(m.get("Name") or "").strip()
        if not owner or not name:
            continue
        rid = owner + "/" + name
        libs = [str(x).lower() for x in (m.get("Libraries") or [])]
        tags = [str(x) for x in (m.get("Tags") or [])]
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(m.get("Description") or ""))).strip()
        hits.append({
            "repo": rid, "author": owner, "name": name,
            "downloads": int(str(m.get("Downloads") or 0).replace(",", "") or 0),
            "likes": int(str(m.get("Stars") or 0).replace(",", "") or 0),
            "lastModified": str(m.get("LastUpdatedTime") or ""),
            "createdAt": str(m.get("CreatedTime") or ""),
            "gated": False, "gatedMode": "", "pipeline": "", "library": ("gguf" if "gguf" in libs else (libs[0] if libs else "")),
            "tags": tags[:12], "vision": ("vision" in tags), "gguf": ("gguf" in libs or "gguf" in name.lower()),
            "description": desc[:300], "size_bytes": int(str(m.get("StorageSize") or 0) or 0),
        })
    total = int(str(mod.get("TotalCount") or 0).replace(",", "") or 0)
    if gguf_only:
        hits = [h for h in hits if h.get("gguf")]
    return {"hits": hits, "next": None, "total": total, "url": MODELSCOPE_API + "/dolphin/models",
            "source": "modelscope", "page": page, "size": size}


def _ms_list_files(repo, root="", depth=1):
    url = (MODELSCOPE_API + "/models/" + quote(repo, safe="/") + "/repo/files?Revision=master&Root="
           + quote(root, safe="/"))
    d = _api_fetch_json(url, timeout=30)
    if d.get("Code") not in (200, None):
        raise RuntimeError(str(d.get("Message") or "ModelScope вернул ошибку"))
    files = (d.get("Data") or {}).get("Files") or []
    out = []
    for f in files:
        name = str(f.get("Name") or "")
        if not name:
            continue
        path = (root.rstrip("/") + "/" + name) if root else name
        mode = str(f.get("Mode") or "")
        typ = str(f.get("Type") or "").lower()
        if mode == "040000" or typ in ("tree", "dir", "directory"):
            if depth > 0:
                out.extend(_ms_list_files(repo, path, depth - 1))
        else:
            out.append((path, int(f.get("Size") or 0)))
    return out


def modelscope_files(repo):
    repo = _repo_validate(repo)
    entries = [(p, s) for p, s in _ms_list_files(repo, depth=1) if p.lower().endswith(".gguf")]
    return {"files": _group_gguf_files(entries), "source": "modelscope"}


def parse_ollama_ref(ref):
    s = str(ref or "").strip()
    if not s:
        raise ValueError("не указана модель Ollama (например qwen3:8b)")
    if s.startswith("ollama.com/"):
        s = s[len("ollama.com/"):]
    tag = "latest"
    base = s
    if ":" in s:
        base, tag = s.rsplit(":", 1)
        if not base or not tag:
            raise ValueError("некорректная ссылка Ollama")
    parts = [p for p in base.split("/") if p]
    if len(parts) == 1:
        ns, name = "library", parts[0]
    elif len(parts) == 2:
        ns, name = parts
    else:
        raise ValueError("некорректное имя модели Ollama")
    ns, name = ns.lower(), name.lower()
    rx = re.compile(r"^[a-z0-9._-]+$")
    if not rx.match(ns) or not rx.match(name) or not re.match(r"^[A-Za-z0-9._-]+$", tag):
        raise ValueError("некорректное имя/тег модели Ollama")
    return ns, name, tag


def _sanitize_gguf_name(name):
    base = os.path.basename(str(name or "").strip())
    if not base:
        raise ValueError("не указано имя файла")
    base = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._\-+() ]+", "_", base).strip() or "model.gguf"
    if not base.lower().endswith(".gguf"):
        base += ".gguf"
    return base


def ollama_resolve(ref, filename=""):
    ns, name, tag = parse_ollama_ref(ref)
    manifest_url = OLLAMA_REG + "/" + quote(ns, safe="") + "/" + quote(name, safe="") + "/manifests/" + quote(tag, safe="")
    m = _api_fetch_json(manifest_url, timeout=30,
                        headers={"Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"})
    layers = m.get("layers") or []
    model_layers = [l for l in layers if str(l.get("mediaType") or "").endswith("image.model")]
    if not model_layers:
        raise ValueError("в манифесте Ollama нет слоя модели (image.model)")
    if len(model_layers) > 1:
        raise ValueError("в манифесте Ollama несколько слоёв модели — такой вариант не поддерживается")
    layer = model_layers[0]
    digest = str(layer.get("digest") or "")
    if not digest.startswith("sha256:"):
        raise ValueError("некорректный digest в манифесте Ollama")
    fname = _sanitize_gguf_name(filename or ("%s-%s.gguf" % (name, tag)))
    url = OLLAMA_REG + "/" + quote(ns, safe="") + "/" + quote(name, safe="") + "/blobs/" + digest
    spec = {"source": "ollama", "model": "%s/%s:%s" % (ns, name, tag), "repo": "%s/%s" % (ns, name), "paths": [tag]}
    return [{"url": url, "name": fname, "headers": {}, "size": int(layer.get("size") or 0)}], spec


def _url_basename(url, filename=""):
    if filename:
        return _sanitize_gguf_name(filename)
    path = urlsplit(url).path
    base = urllib.parse.unquote(path.rsplit("/", 1)[-1]) if path else ""
    return _sanitize_gguf_name(base or "model.gguf")


# ---------------- HF bookmarks ----------------
def _load_bookmarks():
    try:
        with open(BOOKMARKS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data = data.get("bookmarks", [])
        return [b for b in data if isinstance(b, dict) and b.get("repo")] if isinstance(data, list) else []
    except Exception:
        return []


def _save_bookmarks(items):
    os.makedirs(os.path.dirname(BOOKMARKS_FILE), exist_ok=True)
    tmp = BOOKMARKS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"bookmarks": items}, f, ensure_ascii=False, indent=1)
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, BOOKMARKS_FILE)


def bookmarks_list():
    with BOOKMARKS_LOCK:
        return _load_bookmarks()


def _clean_hit(x):
    x = x if isinstance(x, dict) else {}
    repo = str(x.get("repo") or "").strip()
    if not repo or "/" not in repo or ".." in repo:
        raise ValueError("некорректный репозиторий")
    author = str(x.get("author") or repo.split("/", 1)[0])
    name = str(x.get("name") or repo.split("/", 1)[1])
    return {
        "repo": repo, "author": author, "name": name,
        "downloads": int(x.get("downloads") or 0), "likes": int(x.get("likes") or 0),
        "lastModified": str(x.get("lastModified") or ""), "createdAt": str(x.get("createdAt") or ""),
        "gated": bool(x.get("gated")), "gatedMode": str(x.get("gatedMode") or ""),
        "pipeline": str(x.get("pipeline") or ""), "vision": bool(x.get("vision")),
        "tags": [str(t) for t in (x.get("tags") or [])][:12],
    }


def bookmark_update(body):
    body = body if isinstance(body, dict) else {}
    with BOOKMARKS_LOCK:
        items = _load_bookmarks()
        if body.get("remove"):
            repo = str(body.get("repo") or "").strip()
            items = [b for b in items if b.get("repo") != repo]
            _save_bookmarks(items)
            return {"ok": True, "bookmarks": items}
        hit = _clean_hit(body.get("hit") or {})
        now = time.time()
        existing = next((b for b in items if b.get("repo") == hit["repo"]), None)
        hit["savedAt"] = existing.get("savedAt", now) if existing else now
        hit["updatedAt"] = now
        items = [b for b in items if b.get("repo") != hit["repo"]]
        items.insert(0, hit)
        _save_bookmarks(items)
        return {"ok": True, "bookmarks": items}


# ---------------- HF download (with token, resume, progress, cancel) ----------------
class _HfRedirect(urllib.request.HTTPRedirectHandler):
    """При редиректе на CDN убираем Authorization (подписанный URL в нём не нуждается)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            try:
                old_host = urlsplit(req.full_url).netloc.lower()
                new_host = urlsplit(new.full_url).netloc.lower()
                if old_host != new_host:
                    for k in list(new.headers.keys()):
                        if k.lower() == "authorization":
                            del new.headers[k]
                    for k in list(new.unredirected_hdrs.keys()):
                        if k.lower() == "authorization":
                            del new.unredirected_hdrs[k]
            except Exception:
                pass
        return new


HF_OPENER = urllib.request.build_opener(_HfRedirect())


class _HfCancelled(Exception):
    pass


def _hf_dl_update(**kw):
    with LOCK:
        if HF_DL is not None:
            HF_DL.update(kw)


def hf_download_info():
    with LOCK:
        return copy.deepcopy(HF_DL) if HF_DL is not None else {"stage": "idle"}


def hf_queue_info():
    with LOCK:
        return copy.deepcopy(HF_QUEUE)


def _hf_dl_persist():
    """Сохраняет параметры текущей/прерванной загрузки, чтобы пережить рестарт helper."""
    with LOCK:
        if HF_DL is None:
            return
        snap = {k: HF_DL.get(k) for k in
                ("source", "repo", "paths", "model", "urls", "filename", "label", "stage",
                 "total_bytes", "done_bytes", "percent", "updated_at")}
    try:
        tmp = HF_DL_STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)
        os.replace(tmp, HF_DL_STATE_FILE)
    except Exception:
        pass


def _hf_dl_state_clear():
    try:
        os.remove(HF_DL_STATE_FILE)
    except Exception:
        pass


def _hf_queue_save():
    with LOCK:
        snap = copy.deepcopy(HF_QUEUE)
    try:
        tmp = HF_QUEUE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)
        os.replace(tmp, HF_QUEUE_FILE)
    except Exception:
        pass


def _hf_queue_load():
    global HF_QUEUE
    try:
        with open(HF_QUEUE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            with LOCK:
                HF_QUEUE = [x for x in data if isinstance(x, dict)
                            and (x.get("repo") or x.get("model") or x.get("url") or x.get("urls"))]
    except Exception:
        pass


def _hf_start_next():
    item = None
    with LOCK:
        if HF_QUEUE:
            item = HF_QUEUE.pop(0)
    if item:
        _hf_queue_save()
        try:
            start_download_request(item)
        except Exception as e:
            print("download queue start error:", e, flush=True)
            _hf_start_next()


def load_labels():
    try:
        with open(LABELS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_label(file_name, label):
    fn = os.path.basename(str(file_name or "").strip())
    if not fn:
        raise ValueError("не указан файл модели")
    labels = load_labels()
    label = str(label or "").strip()
    if label:
        labels[fn] = label[:60]
    else:
        labels.pop(fn, None)
    tmp = LABELS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(labels, f, ensure_ascii=False)
    os.replace(tmp, LABELS_FILE)
    return labels


# ---------- image generation (stable-diffusion.cpp, SD-Turbo / SDXL-Turbo on Vulkan) ----------
SD_BIN = HOME + "/.hermes/sd/sd-cli-vkhex"
SD_VK_DIR = HOME + "/.hermes/sd/vk"
SD_ICD = SD_VK_DIR + "/freedreno_icd.json"
SD_MODEL = HOME + "/.hermes/sd/sd_turbo.safetensors"
SD_MODELS = {
    "sd-turbo": {
        "name": "SD-Turbo", "label": "SD-Turbo · GPU (быстро)", "file": HOME + "/.hermes/sd/sd_turbo.safetensors",
        "min_side": 256, "max_side": 768, "stops_npu": False, "vae_tiling": True,
    },
    "sdxl": {
        "name": "SDXL-Turbo", "label": "SDXL-Turbo · GPU (портреты)", "file": HOME + "/.hermes/sd/sdxl_turbo_fp16.safetensors",
        "min_side": 512, "max_side": 768, "stops_npu": True, "vae_tiling": True,
    },
    "npu-turbo": {
        "name": "SD-Turbo · NPU", "label": "SD-Turbo · NPU (эксп.)", "file": HOME + "/.hermes/sd/sd_turbo.safetensors",
        "min_side": 256, "max_side": 768, "stops_npu": True, "vae_tiling": True,
        "npu_engine": True, "npu_model": "sd_turbo.safetensors",
    },
    "npu-sdxl": {
        "name": "SDXL-Turbo · NPU", "label": "SDXL-Turbo · NPU (эксп.)", "file": HOME + "/.hermes/sd/sdxl_turbo_fp16.safetensors",
        "min_side": 512, "max_side": 768, "stops_npu": True, "vae_tiling": True,
        "npu_engine": True, "npu_model": "sdxl_turbo_fp16.safetensors",
    },
}
NPU_DIR = "/data/local/tmp/sd-hex"
NPU_BIN = NPU_DIR + "/sd-cli-vkhex"
NPU_JOB = NPU_DIR + "/run-job.sh"
NPU_MODELS_DIR = NPU_DIR + "/models"
NPU_OUT_DIR = NPU_DIR + "/out"
SD_ESRGAN = HOME + "/.hermes/sd/RealESRGAN_x4plus.pth"
SD_ESRGAN_ANIME = HOME + "/.hermes/sd/RealESRGAN_x4plus_anime_6B.pth"
SD_ESRGAN_TILE = 128
SD_EDIT_MODELS = {
    "instruct": {
        "name": "InstructPix2Pix (SD1.5)",
        "file": HOME + "/.hermes/sd/instruct_pix2pix_fp16.safetensors",
        "kind": "ip2p", "lo": 256, "hi": 640, "area": 512.0 * 576.0,
        "steps": 20, "cfg": 7.5, "img_cfg": 1.5, "steps_max": 60,
    },
    "inpaint": {
        "name": "SD1.5 Inpainting",
        "file": HOME + "/.hermes/sd/sd15_inpainting.safetensors",
        "kind": "inpaint", "lo": 256, "hi": 640, "area": 512.0 * 576.0,
        "steps": 20, "cfg": 7.5, "img_cfg": 1.0, "steps_max": 60,
    },
    "img2img": {
        "name": "SDXL-Turbo img2img",
        "file": HOME + "/.hermes/sd/sdxl_turbo_fp16.safetensors",
        "kind": "img2img", "lo": 320, "hi": 960, "area": 448.0 * 960.0,
        "steps": 4, "cfg": 1.0, "strength": 0.55, "stops_npu": True, "steps_max": 12,
    },
    "img2img-fast": {
        "name": "SD-Turbo img2img",
        "file": HOME + "/.hermes/sd/sd_turbo.safetensors",
        "kind": "img2img", "lo": 256, "hi": 768, "area": 512.0 * 576.0,
        "steps": 4, "cfg": 1.0, "strength": 0.6, "stops_npu": False, "steps_max": 12,
    },
    "animagine": {
        "name": "Animagine XL 4.0 Opt (25 шагов, quality-аниме)",
        "file": HOME + "/.hermes/sd/animagine-xl-4.0-opt.safetensors",
        "kind": "img2img", "lo": 384, "hi": 1088, "area": 448.0 * 960.0,
        "steps": 25, "cfg": 5.0, "strength": 0.55, "stops_npu": True, "steps_max": 35,
        "sampler": "euler_a", "scheduler": "karras",
        "no_upscale": True, "resize_to_orig": True,
        "default_negative": "lowres, bad anatomy, bad hands, text, error, missing finger, extra digits, fewer digits, cropped, worst quality, low quality, low score, bad score, average score, signature, watermark, username, blurry",
    },
}
EDIT_MARK_COLORS = {
    "magenta": (255, 0, 255),
    "pink": (255, 105, 180),
    "red": (255, 0, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "orange": (255, 140, 0),
}
EDIT_ALLOWED_ROOTS = [
    HOME + "/.hermes/cache/images",
    HOME + "/.hermes/images",
    HOME + "/.hermes/cache/documents",
    HOME + "/tmp",
    HOME + "/.hermes/tmp",
]
DIRECT_MAX = 768
IMG_DIR = HOME + "/.hermes/images"
IMG_LOCK = threading.Lock()
IMG_JOB = {"id": None, "stage": "idle", "prompt": "", "percent": 0, "message": "", "file": "", "error": "",
           "started_at": 0, "updated_at": 0, "seconds": 0, "width": 512, "height": 512, "steps": 4, "seed": -1,
           "model": "", "model_name": "", "npu_restarted": None,
           "base_width": 512, "base_height": 512, "upscale": 1}


def _img_upd(**kw):
    with IMG_LOCK:
        IMG_JOB.update(kw)
        IMG_JOB["updated_at"] = time.time()


def img_job_info():
    with IMG_LOCK:
        return copy.deepcopy(IMG_JOB)


def list_images():
    res = []
    try:
        for fn in os.listdir(IMG_DIR):
            if not fn.lower().endswith(".png"):
                continue
            p = os.path.join(IMG_DIR, fn)
            if not os.path.isfile(p):
                continue
            st = os.stat(p)
            res.append({"name": fn, "size_bytes": st.st_size, "mtime": int(st.st_mtime),
                        "url": "/sd/image?name=" + quote(fn)})
    except Exception:
        pass
    res.sort(key=lambda x: -(x.get("mtime") or 0))
    return res


def sd_image_path(name):
    name = os.path.basename(str(name or "").strip())
    if not name.lower().endswith(".png") or name.startswith("."):
        return None
    p = os.path.join(IMG_DIR, name)
    return p if os.path.isfile(p) else None


def sd_model_ready(mid):
    m = SD_MODELS.get(mid)
    if not m:
        return False
    if m.get("npu_engine"):
        return (os.path.isfile(NPU_BIN) and os.path.isfile(NPU_JOB)
                and os.path.isfile(NPU_MODELS_DIR + "/" + m.get("npu_model", "")))
    return os.path.isfile(SD_BIN) and os.path.isfile(m["file"])


def sd_ready():
    return any(sd_model_ready(mid) for mid in SD_MODELS)


def sd_models_info():
    res = []
    for mid, m in SD_MODELS.items():
        res.append({"id": mid, "name": m["name"], "label": m["label"], "ready": sd_model_ready(mid),
                    "min_side": m["min_side"], "max_side": m["max_side"], "stops_npu": m["stops_npu"],
                    "npu_engine": bool(m.get("npu_engine"))})
    return res


def _stop_npu_for_sd():
    """Временно останавливает NPU llama-server, чтобы освободить память под SDXL."""
    try:
        adb(["shell", "pkill -f 'bin/llama-server'"], timeout=15)
    except Exception:
        pass
    t0 = time.time()
    while time.time() - t0 < 20:
        if not npu_health():
            break
        time.sleep(0.7)
    time.sleep(1.0)


def _restart_npu_after_sd():
    """Поднимает NPU llama-server из конфига и ждёт готовности 8080."""
    try:
        adb(["shell", "sh " + LAUNCHER], timeout=20)
    except Exception:
        pass
    t0 = time.time()
    while time.time() - t0 < 120:
        if npu_health():
            return True
        time.sleep(1.5)
    return False


def _sd_log_error(log_path, rc):
    err = "sd-cli завершился с кодом %s" % rc
    try:
        with open(log_path, "rb") as rf:
            rf.seek(0, os.SEEK_END)
            size = rf.tell()
            rf.seek(max(0, size - 8000))
            tailtxt = rf.read().decode("utf-8", "replace")
        lines = [l.strip() for l in tailtxt.replace("\r", "\n").splitlines()
                 if "[E]" in l or "error" in l.lower() or "failed" in l.lower()]
        if lines:
            err = lines[-1][:300]
    except Exception:
        pass
    return err


def _sd_resize(src, dst, w, h):
    from PIL import Image
    im = Image.open(src).convert("RGB")
    im = im.resize((int(w), int(h)), Image.LANCZOS)
    im.save(dst, "PNG")


def run_image_job(jid, prompt, width, height, steps, seed, out_name, model_id="sd-turbo",
                  base_w=None, base_h=None, upscale=1):
    m = SD_MODELS.get(model_id) or SD_MODELS["sd-turbo"]
    os.makedirs(IMG_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    try:
        os.makedirs(HOME + "/tmp", exist_ok=True)
    except Exception:
        pass
    ENV["TMPDIR"] = HOME + "/tmp"
    log_path = LOG_DIR + "/sd-gen-" + jid + ".log"
    out_path = os.path.join(IMG_DIR, out_name)
    gen_w = int(base_w or width)
    gen_h = int(base_h or height)
    base_out = out_path if upscale <= 1 else os.path.join(IMG_DIR, ".base_" + out_name)
    x4_out = os.path.join(IMG_DIR, ".x4_" + out_name)
    up_log = log_path + ".up"
    sd_env = dict(ENV)
    sd_env["LD_LIBRARY_PATH"] = SD_VK_DIR + os.pathsep + PREFIX + "/lib"
    sd_env["VK_ICD_FILENAMES"] = SD_ICD
    sd_env["VK_DRIVER_FILES"] = SD_ICD
    cmd = [SD_BIN, "-m", m["file"], "-p", prompt, "--steps", str(steps), "--cfg-scale", "1.0",
           "-W", str(gen_w), "-H", str(gen_h), "-s", str(seed), "--vae-tiling",
           "--backend", "te=vulkan0,vae=vulkan0,diffusion=vulkan0", "-o", base_out]
    t0 = time.time()
    proc = None
    ok = False
    err = None
    stopped_npu = False
    npu_back = None
    try:
        if m.get("stops_npu"):
            _img_upd(percent=3, message="Останавливаю NPU на время генерации SDXL…")
            _stop_npu_for_sd()
            stopped_npu = True
            _img_upd(percent=5, message="Запускаю SDXL-Turbo…")
        with open(log_path, "wb") as lf:
            proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, cwd=IMG_DIR, env=sd_env)
            last_poll = 0.0
            while proc.poll() is None:
                time.sleep(0.4)
                if time.time() - last_poll < 0.8:
                    continue
                last_poll = time.time()
                if time.time() - t0 > 600:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    break
                try:
                    with open(log_path, "rb") as rf:
                        rf.seek(0, os.SEEK_END)
                        size = rf.tell()
                        rf.seek(max(0, size - 8000))
                        tailtxt = rf.read().decode("utf-8", "replace")
                    tailtxt = tailtxt.replace("\r", "\n")
                    steps_cap = 76 if upscale > 1 else 89
                    dec_base = 78 if upscale > 1 else 90
                    dec_span = 12 if upscale > 1 else 8
                    idx = tailtxt.rfind("sample completed")
                    mm_ = None
                    if idx >= 0:
                        for mm in re.finditer(r"(\d+)/(\d+)\s*-\s*[\d.]+s/it", tailtxt[idx:]):
                            mm_ = mm
                        if mm_:
                            pct = dec_base + min(dec_span - 1, int(dec_span * int(mm_.group(1)) / max(1, int(mm_.group(2)))))
                            _img_upd(percent=min(dec_base + dec_span - 1, pct),
                                     message="Декодирую изображение (VAE)… %s/%s" % (mm_.group(1), mm_.group(2)))
                        else:
                            _img_upd(percent=dec_base + 1, message="Декодирую изображение (VAE)…")
                    else:
                        for mm in re.finditer(r"(\d+)/(\d+)\s*-\s*[\d.]+s/it", tailtxt):
                            mm_ = mm
                        if mm_:
                            pct = min(steps_cap, int(steps_cap * int(mm_.group(1)) / max(1, int(mm_.group(2)))))
                            _img_upd(percent=max(pct, 6),
                                     message="Генерирую: шаг %s из %s" % (mm_.group(1), mm_.group(2)))
                        elif "vae_decode" in tailtxt:
                            _img_upd(percent=dec_base + 2, message="Декодирую изображение (VAE)…")
                        elif "loading" in tailtxt.lower() and img_job_info().get("percent", 0) < 5:
                            _img_upd(percent=5, message="Загружаю модель…")
                except Exception:
                    pass
        rc = proc.returncode if proc is not None else -1
        if rc == 0 and os.path.isfile(base_out) and os.path.getsize(base_out) > 1000:
            ok = True
        else:
            err = _sd_log_error(log_path, rc)
        if ok and upscale > 1:
            _img_upd(percent=93, message="Апскейл Real-ESRGAN ×4 → %d×%d…" % (width, height))
            up_cmd = [SD_BIN, "-M", "upscale", "--upscale-model", SD_ESRGAN,
                      "--upscale-tile-size", str(SD_ESRGAN_TILE), "-i", base_out, "-o", x4_out]
            with open(up_log, "wb") as ulf:
                up_rc = subprocess.call(up_cmd, stdout=ulf, stderr=subprocess.STDOUT, cwd=IMG_DIR, env=sd_env)
            if up_rc == 0 and os.path.isfile(x4_out) and os.path.getsize(x4_out) > 1000:
                _img_upd(percent=98, message="Уменьшаю до %d×%d…" % (width, height))
                try:
                    _sd_resize(x4_out, out_path, width, height)
                except Exception as e:
                    ok = False
                    err = "ресайз не удался: " + str(e)[:200]
                else:
                    ok = os.path.isfile(out_path) and os.path.getsize(out_path) > 1000
                    if not ok:
                        err = "не удалось сохранить итоговое изображение"
            else:
                ok = False
                err = _sd_log_error(up_log, up_rc)
    except Exception as e:
        ok = False
        err = str(e)[:300]
    finally:
        if upscale > 1:
            for p in (base_out, x4_out):
                try:
                    if p and p != out_path and os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass
        if stopped_npu:
            _img_upd(percent=99, message="Возвращаю NPU…")
            npu_back = _restart_npu_after_sd()
    elapsed = round(time.time() - t0, 1)
    if ok and upscale > 1 and not (os.path.isfile(out_path) and os.path.getsize(out_path) > 1000):
        ok = False
        err = err or "итоговый файл не найден"
    if ok:
        msg = "Готово за %.1f с" % elapsed
        if upscale > 1:
            msg += " · HQ (Real-ESRGAN)"
        if stopped_npu and npu_back is False:
            msg += " · NPU не поднялся — проверьте модели"
        _img_upd(stage="done", percent=100, file=out_name, seconds=elapsed, npu_restarted=npu_back, message=msg)
    else:
        err = err or "неизвестная ошибка"
        _img_upd(stage="error", error=err, message="Ошибка генерации: " + err[:240], seconds=elapsed, npu_restarted=npu_back)


def run_npu_image_job(jid, prompt, width, height, steps, seed, out_name, model_id):
    """Экспериментальный движок: UNet на Hexagon NPU (HTP0:0), TE/VAE на Vulkan (turnip).
    Запускается через adb shell от shell-пользователя (Termux не может исполнять файлы в /data/local/tmp)."""
    m = SD_MODELS.get(model_id) or SD_MODELS["npu-turbo"]
    os.makedirs(IMG_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    remote_png = NPU_OUT_DIR + "/" + out_name
    remote_log = remote_png + ".log"
    t0 = time.time()
    ok = False
    err = None
    stopped_npu = False
    npu_back = None
    try:
        _img_upd(percent=3, message="Останавливаю NPU (Hermes) на время генерации…")
        _stop_npu_for_sd()
        stopped_npu = True
        _img_upd(percent=5, message="Запускаю %s (UNet на NPU, TE/VAE Vulkan)…" % m["name"])
        try:
            ensure_adb()
        except Exception:
            pass
        cmd = "sh %s %s %d %d %d %d %s %s" % (
            shq(NPU_JOB), shq(m["npu_model"]), int(width), int(height), int(steps), int(seed),
            shq(out_name), shq(prompt))
        if root_ok():
            proc = root_spawn(cmd)
        else:
            proc = subprocess.Popen([ADB, "-s", SERIAL, "shell", cmd], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, env=ENV)
        last_poll = 0.0
        while proc.poll() is None:
            time.sleep(0.4)
            if time.time() - t0 > 900:
                try:
                    proc.kill()
                except Exception:
                    pass
                err = "таймаут генерации (900 с)"
                break
            if time.time() - last_poll < 1.0:
                continue
            last_poll = time.time()
            try:
                with open(remote_log, "r", encoding="utf-8", errors="replace") as lf:
                    txt = lf.read()[-8000:]
                if "vae_decode completed" in txt or "save result image" in txt:
                    _img_upd(percent=97, message="Сохраняю изображение…")
                elif "sample completed" in txt:
                    _img_upd(percent=88, message="UNet на NPU завершён, декодирую VAE (Vulkan)…")
                elif "encode_prompt completed" in txt:
                    _img_upd(percent=12, message="Генерирую: UNet на Hexagon NPU…")
                elif "Detected model family" in txt or "loading" in txt.lower():
                    if img_job_info().get("percent", 0) < 8:
                        _img_upd(percent=7, message="Загружаю модель…")
            except Exception:
                pass
        rc = proc.returncode if proc is not None else -1
        try:
            proc.stdout.close()
        except Exception:
            pass
        if rc == 0 and os.path.isfile(remote_png) and os.path.getsize(remote_png) > 1000:
            dst = os.path.join(IMG_DIR, out_name)
            shutil.copyfile(remote_png, dst)
            try:
                os.chmod(dst, 0o644)
            except Exception:
                pass
            ok = True
            try:
                adb(["shell", "rm -f %s %s" % (shq(remote_png), shq(remote_log))], timeout=10)
            except Exception:
                pass
        else:
            err = "sd-cli-vkhex завершился с кодом %s" % rc
            try:
                with open(remote_log, "r", encoding="utf-8", errors="replace") as lf:
                    txt = lf.read()
                lines = [l.strip() for l in txt.replace("\r", "\n").splitlines()
                         if "[E]" in l or "failed" in l.lower() or "compute pipeline" in l.lower()]
                if lines:
                    err = lines[-1][:300]
            except Exception:
                pass
    except Exception as e:
        err = str(e)[:300]
    finally:
        if stopped_npu:
            _img_upd(percent=99, message="Возвращаю NPU…")
            npu_back = _restart_npu_after_sd()
    elapsed = round(time.time() - t0, 1)
    if ok:
        msg = "Готово за %.1f с · NPU (эксп.)" % elapsed
        if stopped_npu and npu_back is False:
            msg += " · NPU не поднялся — проверьте модели"
        _img_upd(stage="done", percent=100, file=out_name, seconds=elapsed, npu_restarted=npu_back, message=msg)
    else:
        err = err or "неизвестная ошибка"
        _img_upd(stage="error", error=err, message="Ошибка генерации: " + err[:240], seconds=elapsed, npu_restarted=npu_back)


def start_image_job(body):
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("не указан промпт")
    prompt = prompt[:1500]
    model_id = str(body.get("model") or "sd-turbo").strip().lower()
    if model_id not in SD_MODELS:
        raise ValueError("неизвестная модель: " + model_id)
    m = SD_MODELS[model_id]
    try:
        width = int(body.get("width") or 512)
    except Exception:
        width = 512
    try:
        height = int(body.get("height") or 512)
    except Exception:
        height = 512
    try:
        steps = int(body.get("steps") or 4)
    except Exception:
        steps = 4
    try:
        seed = int(body.get("seed") if body.get("seed") is not None else -1)
    except Exception:
        seed = -1
    width = max(256, min(2048, (width // 64) * 64))
    height = max(256, min(2048, (height // 64) * 64))
    lo, hi = m["min_side"], m["max_side"]
    upscale = 1
    base_w, base_h = width, height
    npu_engine = bool(m.get("npu_engine"))
    if npu_engine and (width > DIRECT_MAX or height > DIRECT_MAX):
        raise ValueError("Для NPU-движка доступны размеры до 768 px (HQ недоступен)")
    if width > DIRECT_MAX or height > DIRECT_MAX:
        upscale = 2
        base_w = max(lo, min(hi, ((width // 2) // 64) * 64))
        base_h = max(lo, min(hi, ((height // 2) // 64) * 64))
        width = base_w * 2
        height = base_h * 2
        if not os.path.isfile(SD_ESRGAN):
            raise RuntimeError("Апскейлер Real-ESRGAN (x4plus) не найден на планшете")
    else:
        width = max(lo, min(hi, (width // 64) * 64))
        height = max(lo, min(hi, (height // 64) * 64))
        base_w, base_h = width, height
    steps = max(1, min(12, steps))
    if not sd_model_ready(model_id):
        raise RuntimeError("Модель %s не найдена на планшете" % m["name"])
    with IMG_LOCK:
        if IMG_JOB.get("stage") == "generating":
            raise RuntimeError("Уже идёт генерация")
        jid = uuid.uuid4().hex[:8]
        out_name = "img_%s_%s.png" % (time.strftime("%Y%m%d_%H%M%S"), jid[:4])
        IMG_JOB.update({"id": jid, "stage": "generating", "prompt": prompt, "percent": 2,
                        "message": "Загружаю модель…", "file": "", "error": "", "started_at": time.time(),
                        "updated_at": time.time(), "seconds": 0, "width": width, "height": height,
                        "steps": steps, "seed": seed, "model": model_id, "model_name": m["name"],
                        "npu_restarted": None, "base_width": base_w, "base_height": base_h, "upscale": upscale})
        snap = copy.deepcopy(IMG_JOB)
    if npu_engine:
        threading.Thread(target=run_npu_image_job,
                         args=(jid, prompt, width, height, steps, seed, out_name, model_id),
                         daemon=True).start()
    else:
        threading.Thread(target=run_image_job,
                         args=(jid, prompt, width, height, steps, seed, out_name, model_id, base_w, base_h, upscale),
                         daemon=True).start()
    return snap


def sd_edit_models_info():
    return [{"id": k, "name": v["name"], "ready": os.path.isfile(v["file"])} for k, v in SD_EDIT_MODELS.items()]


def _edit_resolve_path(p):
    p = os.path.realpath(str(p or "").strip())
    if not p or not os.path.isfile(p):
        return ""
    for root in EDIT_ALLOWED_ROOTS:
        try:
            rr = os.path.realpath(root)
            if os.path.commonpath([p, rr]) == rr:
                return p
        except Exception:
            pass
    return ""


def _edit_color_list(spec):
    if isinstance(spec, (list, tuple)):
        items = [str(x).strip().lower() for x in spec if str(x).strip()]
    else:
        items = [x.strip().lower() for x in re.split(r"[,;\s]+", str(spec or "")) if x.strip()]
    if not items or items == ["auto"]:
        items = ["magenta"]
    colors = []
    for it in items:
        if it.startswith("#") and len(it) in (4, 7):
            h = it[1:]
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            try:
                colors.append((int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
                continue
            except Exception:
                pass
        if it in EDIT_MARK_COLORS:
            colors.append(EDIT_MARK_COLORS[it])
    return colors


def _edit_build_mask(src_path, work_size, mask_spec):
    """Строит маску (L, 255 = область перерисовки) в размере work_size. Возвращает PIL.Image или None."""
    from PIL import Image, ImageChops, ImageFilter, ImageDraw
    spec = mask_spec if isinstance(mask_spec, dict) else {}
    mask = None
    if spec.get("path"):
        mp = _edit_resolve_path(spec.get("path"))
        if not mp:
            raise ValueError("mask_path не найден или вне разрешённых папок")
        m = Image.open(mp).convert("L").resize(work_size, Image.LANCZOS)
        mask = m.point(lambda v: 255 if v > 96 else 0)
    rects = spec.get("rects")
    if rects:
        if mask is None:
            mask = Image.new("L", work_size, 0)
        try:
            with Image.open(src_path) as oim:
                ow, oh = oim.size
        except Exception:
            ow, oh = work_size
        drw = ImageDraw.Draw(mask)
        W, H = work_size
        for r in rects:
            try:
                x0, y0, x1, y1 = [float(v) for v in r[:4]]
            except Exception:
                continue
            if max(x0, y0, x1, y1) <= 1.5:
                x0 *= W; x1 *= W; y0 *= H; y1 *= H
            else:
                x0 = x0 * W / max(1, ow); x1 = x1 * W / max(1, ow)
                y0 = y0 * H / max(1, oh); y1 = y1 * H / max(1, oh)
            if x1 < x0:
                x0, x1 = x1, x0
            if y1 < y0:
                y0, y1 = y1, y0
            drw.rectangle([int(x0), int(y0), int(x1), int(y1)], fill=255)
    has_color = bool(spec.get("color")) or ("color" in spec and spec.get("color") is not None) or (mask is None and not spec.get("no_color"))
    if has_color:
        colors = _edit_color_list(spec.get("color") if spec.get("color") else "magenta")
        if colors:
            try:
                tol = int(spec.get("tolerance") or 80)
            except Exception:
                tol = 80
            tol = max(20, min(160, tol))
            with Image.open(src_path) as oim:
                rgb = oim.convert("RGB")
                channels = rgb.split()
                cmask = Image.new("L", rgb.size, 0)
                for c in colors:
                    d = None
                    for ch, cval in zip(channels, c):
                        dd = ImageChops.difference(ch, Image.new("L", rgb.size, cval))
                        d = dd if d is None else ImageChops.lighter(d, dd)
                    m = d.point(lambda v, _t=tol: 255 if v <= _t else 0)
                    cmask = ImageChops.lighter(cmask, m)
                cmask = cmask.filter(ImageFilter.MaxFilter(9))
                if cmask.size != tuple(work_size):
                    cmask = cmask.resize(tuple(work_size), Image.LANCZOS)
                cmask = cmask.point(lambda v: 255 if v > 30 else 0)
                cmask = cmask.filter(ImageFilter.MaxFilter(5))
                mask = cmask if mask is None else ImageChops.lighter(mask, cmask)
    if mask is None:
        return None
    mask = mask.filter(ImageFilter.MaxFilter(9))
    mask = mask.filter(ImageFilter.GaussianBlur(1.5))
    if mask.getextrema()[1] == 0:
        return None
    return mask


def run_edit_job(jid, prompt, neg_prompt, src_path, out_name, model_id, do_upscale, mask_spec, steps, seed,
                 strength, cfg_scale, img_cfg_scale, up_model=None):
    m = SD_EDIT_MODELS.get(model_id) or SD_EDIT_MODELS["instruct"]
    os.makedirs(IMG_DIR, exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    try:
        os.makedirs(HOME + "/tmp", exist_ok=True)
    except Exception:
        pass
    ENV["TMPDIR"] = HOME + "/tmp"
    log_path = LOG_DIR + "/sd-edit-" + jid + ".log"
    out_path = os.path.join(IMG_DIR, out_name)
    work_in = os.path.join(IMG_DIR, "._edit_%s_in.png" % jid)
    work_mask = os.path.join(IMG_DIR, "._edit_%s_mask.png" % jid)
    base_out = os.path.join(IMG_DIR, "._edit_%s_base.png" % jid)
    x4_out = os.path.join(IMG_DIR, "._edit_%s_x4.png" % jid)
    up_log = log_path + ".up"
    sd_env = dict(ENV)
    sd_env["LD_LIBRARY_PATH"] = SD_VK_DIR + os.pathsep + PREFIX + "/lib"
    sd_env["VK_ICD_FILENAMES"] = SD_ICD
    sd_env["VK_DRIVER_FILES"] = SD_ICD
    t0 = time.time()
    proc = None
    ok = False
    err = None
    final_w = final_h = 0
    gw = gh = 512
    stopped_npu = False
    npu_back = None
    kind = m.get("kind") or "ip2p"
    try:
        from PIL import Image
        with Image.open(src_path) as oim:
            orig_w, orig_h = oim.size
            rgb = oim.convert("RGB")
            gw, gh = _edit_work_dims(orig_w, orig_h, m.get("lo", 256), m.get("hi", 640), m.get("area", 512.0 * 576.0))
            work = rgb.resize((gw, gh), Image.LANCZOS)
            work.save(work_in, "PNG")
        mask_img = _edit_build_mask(src_path, (gw, gh), mask_spec) if kind != "img2img" else None
        if mask_img is not None:
            mask_img.save(work_mask, "PNG")
        if do_upscale or m.get("resize_to_orig"):
            s = min(1.0, 2048.0 / max(orig_w, orig_h))
            final_w = max(64, int(round(orig_w * s)))
            final_h = max(64, int(round(orig_h * s)))
        else:
            final_w, final_h = gw, gh
        if kind == "img2img":
            prompt_run = prompt
            if m.get("lora_prompt"):
                prompt_run = (prompt + " " + m["lora_prompt"]).strip()
            cmd = [SD_BIN, "-m", m["file"], "-i", work_in, "-p", prompt_run, "--steps", str(steps),
                   "--cfg-scale", "%.2f" % cfg_scale, "-W", str(gw), "-H", str(gh), "-s", str(seed),
                   "--strength", "%.2f" % strength, "--vae-tiling"]
            if m.get("lora_dir") and m.get("lora_prompt"):
                cmd += ["--lora-model-dir", m["lora_dir"]]
            if m.get("sampler"):
                cmd += ["--sampling-method", m["sampler"]]
            if m.get("scheduler"):
                cmd += ["--scheduler", m["scheduler"]]
            cmd += ["--backend", "te=vulkan0,vae=vulkan0,diffusion=vulkan0"]
            if neg_prompt and cfg_scale > 1.0:
                cmd += ["-n", neg_prompt]
        else:
            cmd = [SD_BIN, "-m", m["file"], "-p", prompt, "--steps", str(steps),
                   "--cfg-scale", "%.2f" % cfg_scale, "--img-cfg-scale", "%.2f" % img_cfg_scale,
                   "--sampling-method", "euler_a", "--scheduler", "karras",
                   "-W", str(gw), "-H", str(gh), "-s", str(seed), "--vae-tiling",
                   "--backend", "te=vulkan0,vae=vulkan0,diffusion=vulkan0"]
            if neg_prompt:
                cmd += ["-n", neg_prompt]
            if mask_img is not None:
                cmd += ["-i", work_in, "--mask", work_mask, "--strength", "%.2f" % strength]
            else:
                cmd += ["-r", work_in]
        cmd += ["-o", base_out]
        if m.get("stops_npu"):
            _img_upd(percent=3, message="Останавливаю NPU на время SDXL…")
            _stop_npu_for_sd()
            stopped_npu = True
            _img_upd(percent=5, message="Запускаю SDXL-Turbo…")
        with open(log_path, "wb") as lf:
            proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, cwd=IMG_DIR, env=sd_env)
            last_poll = 0.0
            while proc.poll() is None:
                time.sleep(0.4)
                if time.time() - last_poll < 1.0:
                    continue
                last_poll = time.time()
                if time.time() - t0 > (2400 if model_id == "animagine" else 900):
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    break
                try:
                    with open(log_path, "rb") as rf:
                        rf.seek(0, os.SEEK_END)
                        size = rf.tell()
                        rf.seek(max(0, size - 6000))
                        tailtxt = rf.read().decode("utf-8", "replace").replace("\r", "\n")
                    mm_ = None
                    for mm in re.finditer(r"(\d+)/(\d+)\s*-\s*[\d.]+s/it", tailtxt):
                        mm_ = mm
                    if mm_:
                        tot = max(1, int(mm_.group(2)))
                        cur = int(mm_.group(1))
                        pct = 8 + int((80 if do_upscale else 88) * cur / tot)
                        _img_upd(percent=min(90, max(6, pct)),
                                 message="Редактирую: шаг %s из %s" % (cur, tot))
                    elif "loading" in tailtxt.lower() and img_job_info().get("percent", 0) < 8:
                        _img_upd(percent=5, message="Загружаю модель…")
                except Exception:
                    pass
        rc = proc.returncode if proc is not None else -1
        if rc == 0 and os.path.isfile(base_out) and os.path.getsize(base_out) > 1000:
            ok = True
        else:
            err = _sd_log_error(log_path, rc)
        if ok and do_upscale:
            _img_upd(percent=93, message="Апскейл Real-ESRGAN ×4 → %d×%d…" % (final_w, final_h))
            up_cmd = [SD_BIN, "-M", "upscale", "--upscale-model", up_model or SD_ESRGAN,
                      "--upscale-tile-size", str(SD_ESRGAN_TILE), "-i", base_out, "-o", x4_out]
            with open(up_log, "wb") as ulf:
                up_rc = subprocess.call(up_cmd, stdout=ulf, stderr=subprocess.STDOUT, cwd=IMG_DIR, env=sd_env)
            if up_rc == 0 and os.path.isfile(x4_out) and os.path.getsize(x4_out) > 1000:
                _img_upd(percent=98, message="Уменьшаю до %d×%d…" % (final_w, final_h))
                try:
                    im = Image.open(x4_out).convert("RGB").resize((final_w, final_h), Image.LANCZOS)
                    im.save(out_path, "PNG")
                except Exception as e:
                    ok = False
                    err = "ресайз не удался: " + str(e)[:200]
                else:
                    ok = os.path.isfile(out_path) and os.path.getsize(out_path) > 1000
                    if not ok:
                        err = "не удалось сохранить итоговое изображение"
            else:
                ok = False
                err = _sd_log_error(up_log, up_rc)
        elif ok:
            im = Image.open(base_out).convert("RGB")
            if not do_upscale and m.get("resize_to_orig"):
                im = im.resize((final_w, final_h), Image.LANCZOS)
            else:
                final_w, final_h = im.size
            im.save(out_path, "PNG")
            ok = os.path.isfile(out_path) and os.path.getsize(out_path) > 1000
    except Exception as e:
        ok = False
        err = str(e)[:300]
    finally:
        for p in (work_in, work_mask, base_out, x4_out):
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
    if stopped_npu:
        _img_upd(percent=99, message="Возвращаю NPU…")
        npu_back = _restart_npu_after_sd()
    elapsed = round(time.time() - t0, 1)
    if ok:
        msg = "Готово за %.1f с%s" % (elapsed, " · HQ (Real-ESRGAN)" if do_upscale else "")
        if stopped_npu and npu_back is False:
            msg += " · NPU не поднялся — проверьте модели"
        _img_upd(stage="done", percent=100, file=out_name, seconds=elapsed, width=final_w, height=final_h,
                 upscale=(2 if do_upscale else 1), base_width=gw, base_height=gh, npu_restarted=npu_back,
                 message=msg)
    else:
        err = err or "неизвестная ошибка"
        _img_upd(stage="error", error=err, message="Ошибка редактирования: " + err[:240], seconds=elapsed,
                 npu_restarted=npu_back)


def _edit_work_dims(ow, oh, lo=256, hi=640, target_area=512.0 * 576.0):
    """Ближайшая к исходной пропорции пара размеров, кратная 64, с площадью около target_area."""
    ratio = float(ow) / max(1.0, float(oh))
    best = None
    for gw in range(int(lo), int(hi) + 1, 64):
        for gh in range(int(lo), int(hi) + 1, 64):
            r = gw / float(gh)
            score = abs(math.log(r / ratio)) * 14.0 + abs(math.log((gw * gh) / target_area)) * 0.6
            if best is None or score < best[0]:
                best = (score, gw, gh)
    return best[1], best[2]


def start_edit_job(body):
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("не указан prompt (что изменить на фото)")
    prompt = prompt[:1500]
    neg_prompt = str(body.get("negative_prompt") or body.get("negative") or "").strip()[:600]
    src_path = _edit_resolve_path(body.get("image") or body.get("path") or "")
    if not src_path:
        raise ValueError("image не найден или вне разрешённых папок (~/.hermes/cache/images, ~/.hermes/images)")
    try:
        from PIL import Image
        with Image.open(src_path) as im:
            im.verify()
    except Exception as e:
        raise ValueError("не удалось открыть изображение: " + str(e)[:120])
    mask_spec = body.get("mask") if isinstance(body.get("mask"), dict) else {}
    if not mask_spec:
        mk = {}
        for k in ("mask_color", "mask_rects", "mask_path", "mask_tolerance"):
            if body.get(k) is not None:
                mk[k[5:]] = body.get(k)
        if mk:
            mask_spec = mk
    wants_mask = bool(mask_spec.get("path") or mask_spec.get("rects") or mask_spec.get("color") is not None)
    model_id = str(body.get("model") or ("inpaint" if wants_mask else "instruct")).strip().lower()
    aliases = {"ip2p": "instruct", "pix2pix": "instruct", "instruct-pix2pix": "instruct",
               "instruct_pix2pix": "instruct", "sd15-inpaint": "inpaint", "sd-inpaint": "inpaint",
               "inpainting": "inpaint", "restyle": "img2img", "regenerate": "img2img",
               "img2img-sdxl": "img2img", "sdxl": "img2img", "restyle-fast": "img2img-fast",
               "img2img-sd": "img2img-fast", "fast": "img2img-fast", "sd-turbo": "img2img-fast",
               "anime": "animagine", "anime-quality": "animagine", "animagine-xl": "animagine",
               "animagine4": "animagine", "animagine-xl-4.0": "animagine", "anime-full": "animagine",
               "animagine-25": "animagine", "animagine_full": "animagine", "animagine-full": "animagine"}
    model_id = aliases.get(model_id, model_id)
    if model_id not in SD_EDIT_MODELS:
        raise ValueError("неизвестная модель редактирования: " + model_id)
    m = SD_EDIT_MODELS[model_id]
    if not os.path.isfile(m["file"]):
        raise RuntimeError("Модель %s не найдена на планшете (%s)" % (m["name"], os.path.basename(m["file"])))
    if not neg_prompt and m.get("default_negative"):
        neg_prompt = str(m.get("default_negative"))[:600]
    kind = m.get("kind") or "ip2p"
    if model_id == "inpaint" and not wants_mask:
        raise ValueError("для inpainting нужна маска (mask.color / mask.rects / mask.path)")
    if kind == "img2img":
        mask_spec = {}
        wants_mask = False
    default_steps = int(m.get("steps") or 20)
    try:
        steps = int(body.get("steps") or default_steps)
    except Exception:
        steps = default_steps
    steps = max(1, min(int(m.get("steps_max") or 60), steps))
    try:
        seed = int(body.get("seed") if body.get("seed") is not None else -1)
    except Exception:
        seed = -1
    default_strength = float(m.get("strength") or (0.85 if model_id == "inpaint" else 0.55))
    try:
        strength = float(body.get("strength") if body.get("strength") is not None else default_strength)
    except Exception:
        strength = default_strength
    strength = max(0.1, min(1.0, strength))
    default_cfg = float(m.get("cfg") or 7.5)
    try:
        cfg_scale = float(body.get("cfg_scale") if body.get("cfg_scale") is not None else default_cfg)
    except Exception:
        cfg_scale = default_cfg
    default_img_cfg = float(m.get("img_cfg") if m.get("img_cfg") is not None else 1.0)
    try:
        img_cfg_scale = float(body.get("img_cfg_scale") if body.get("img_cfg_scale") is not None else default_img_cfg)
    except Exception:
        img_cfg_scale = default_img_cfg
    do_upscale = body.get("upscale", True)
    if isinstance(do_upscale, str):
        do_upscale = do_upscale.strip().lower() not in ("0", "false", "no", "off")
    do_upscale = bool(do_upscale)
    upscaler = str(body.get("upscaler") or "auto").strip().lower()
    if upscaler in ("", "auto"):
        upscaler = "anime" if kind == "img2img" else "real"
    if upscaler in ("none", "off", "no", "0"):
        do_upscale = False
        up_model = ""
    elif upscaler in ("anime", "anime6b", "anime_6b"):
        upscaler = "anime"
        up_model = SD_ESRGAN_ANIME
    elif upscaler in ("real", "x4plus", "general"):
        upscaler = "real"
        up_model = SD_ESRGAN
    else:
        raise ValueError("неизвестный upscaler: " + upscaler)
    if m.get("no_upscale"):
        do_upscale = False
        up_model = ""
    if do_upscale and not os.path.isfile(up_model):
        raise RuntimeError("Апскейлер %s не найден на планшете" % upscaler)
    with IMG_LOCK:
        if IMG_JOB.get("stage") == "generating":
            raise RuntimeError("Уже идёт генерация/редактирование")
        jid = uuid.uuid4().hex[:8]
        out_name = "edit_%s_%s.png" % (time.strftime("%Y%m%d_%H%M%S"), jid[:4])
        try:
            from PIL import Image
            with Image.open(src_path) as im:
                ow, oh = im.size
        except Exception:
            ow, oh = 512, 512
        IMG_JOB.update({"id": jid, "stage": "generating", "prompt": prompt, "percent": 2,
                        "message": "Готовлю изображение…", "file": "", "error": "", "started_at": time.time(),
                        "updated_at": time.time(), "seconds": 0, "width": ow, "height": oh,
                        "steps": steps, "seed": seed, "model": model_id, "model_name": m["name"],
                        "npu_restarted": None, "base_width": ow, "base_height": oh,
                        "upscale": 2 if do_upscale else 1, "upscaler": upscaler, "mode": "edit"})
        snap = copy.deepcopy(IMG_JOB)
    threading.Thread(target=run_edit_job,
                     args=(jid, prompt, neg_prompt, src_path, out_name, model_id, do_upscale, mask_spec,
                           steps, seed, strength, cfg_scale, img_cfg_scale, up_model),
                     daemon=True).start()
    return snap


def restore_hf_download_state():
    """После рестарта helper показывает прерванную загрузку с возможностью докачки."""
    global HF_DL
    try:
        with open(HF_DL_STATE_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return False
    try:
        source = str(st.get("source") or "hf").strip().lower() or "hf"
        label = str(st.get("label") or "")
        repo = str(st.get("repo") or "").strip()
        model_ref = str(st.get("model") or "").strip()
        paths = []
        for p in (st.get("paths") or []):
            if source in ("hf", "hf-mirror", "modelscope"):
                try:
                    paths.append(_hf_sanitize_rel(p))
                except Exception:
                    pass
            else:
                paths.append(str(p))
        urls = [str(u) for u in (st.get("urls") or []) if u]
        if source in ("hf", "hf-mirror", "modelscope"):
            if not repo or "/" not in repo or not paths:
                _hf_dl_state_clear()
                return False
        elif source == "ollama":
            if not model_ref and not repo:
                _hf_dl_state_clear()
                return False
        elif source == "url":
            if not urls:
                _hf_dl_state_clear()
                return False
        else:
            _hf_dl_state_clear()
            return False
        models_dir = HOME + "/.hermes/models"
        done = 0
        if source in ("hf", "hf-mirror", "modelscope"):
            for rel in paths:
                dest = os.path.join(models_dir, rel.rsplit("/", 1)[-1])
                if os.path.exists(dest):
                    done += os.path.getsize(dest)
            first_file = paths[0].rsplit("/", 1)[-1]
        elif source == "ollama":
            fname = _sanitize_gguf_name(st.get("filename") or "model.gguf")
            dest = os.path.join(models_dir, fname)
            if os.path.exists(dest):
                done += os.path.getsize(dest)
            first_file = fname
        else:
            fname = _sanitize_gguf_name(st.get("filename") or _url_basename(urls[0]))
            dest = os.path.join(models_dir, fname)
            if os.path.exists(dest):
                done += os.path.getsize(dest)
            first_file = fname
        total = int(st.get("total_bytes") or 0)
        if done <= 0 and total <= 0:
            _hf_dl_state_clear()
            return False
        with LOCK:
            HF_DL = {
                "id": uuid.uuid4().hex[:10], "stage": "cancelled", "source": source,
                "repo": repo, "model": model_ref or repo, "paths": paths, "urls": urls,
                "filename": str(st.get("filename") or ""),
                "label": label or first_file,
                "file_index": 0, "files_count": max(1, len(paths) or len(urls)),
                "current_file": first_file,
                "done_bytes": done, "total_bytes": total,
                "percent": int(min(99, done * 100 / total)) if total else 0,
                "speed_bps": 0, "eta_s": 0, "error": "",
                "message": "Загрузка прервана перезапуском helper — нажмите «Продолжить», чтобы докачать.",
                "started_at": time.time(), "updated_at": time.time(), "dest_files": [],
            }
        return True
    except Exception:
        _hf_dl_state_clear()
        return False


def _hf_sanitize_rel(path):
    p = str(path or "").replace("\\", "/").strip().lstrip("/")
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        raise ValueError("некорректный путь файла")
    if not parts[-1].lower().endswith(".gguf"):
        raise ValueError("файл не в формате .gguf")
    return "/".join(parts)


def _hf_http_error(e, token, source="hf"):
    body = ""
    try:
        body = e.read().decode("utf-8", "replace")[:400]
    except Exception:
        pass
    detail = ""
    try:
        j = json.loads(body)
        detail = str(j.get("error") or j.get("message") or j.get("Message") or "")
    except Exception:
        detail = body.strip()[:160]
    src_names = {"hf": "Hugging Face", "hf-mirror": "hf-mirror.com", "modelscope": "ModelScope",
                 "ollama": "Ollama Registry", "url": "сервер"}
    sname = src_names.get(str(source or "hf"), "источник")
    if e.code == 401:
        hint = "%s требует авторизацию (401). " % sname
        hint += ("Проверьте HF-токен — возможно, он недействителен." if token else
                 ("Добавьте HF-токен кнопкой «🔑 HF-токен»." if source in ("hf", "hf-mirror")
                  else "Авторизация для этого источника не поддерживается."))
    elif e.code == 403:
        hint = "Доступ запрещён (403). Для gated-модели примите условия на странице репозитория и проверьте токен."
    elif e.code == 404:
        hint = "Файл или репозиторий не найден (404)."
    else:
        hint = "HTTP %s." % e.code
    if detail:
        hint += " Ответ %s: %s" % (sname, detail[:160])
    return hint


def _resolve_download_request(body):
    """Возвращает (spec, items): spec — метаданные для job/очереди, items — [(url, filename, headers)]."""
    body = body if isinstance(body, dict) else {}
    src = str(body.get("source") or "hf").strip().lower() or "hf"
    if src not in DOWNLOAD_SOURCES:
        raise ValueError("неизвестный источник: " + src)
    label = str(body.get("label") or "").strip()
    if src in ("hf", "hf-mirror"):
        repo = _repo_validate(body.get("repo"))
        paths = body.get("paths") or ([body.get("path")] if body.get("path") else [])
        if isinstance(paths, str):
            paths = [paths]
        clean = []
        for p in paths:
            cp = _hf_sanitize_rel(p)
            if cp not in clean:
                clean.append(cp)
        if not clean:
            raise ValueError("не выбраны .gguf файлы")
        base = _hf_base_for(src)
        items = []
        for rel in clean:
            name = rel.rsplit("/", 1)[-1]
            url = (base + "/" + quote(repo, safe="/") + "/resolve/main/" + quote(rel, safe="/") + "?download=true")
            items.append({"url": url, "name": name, "headers": {}, "hf_token": src == "hf"})
        spec = {"source": src, "repo": repo, "paths": clean, "label": label or clean[0].rsplit("/", 1)[-1]}
        return spec, items
    if src == "modelscope":
        repo = _repo_validate(body.get("repo"))
        paths = body.get("paths") or ([body.get("path")] if body.get("path") else [])
        if isinstance(paths, str):
            paths = [paths]
        clean = []
        for p in paths:
            cp = _hf_sanitize_rel(p)
            if cp not in clean:
                clean.append(cp)
        if not clean:
            raise ValueError("не выбраны .gguf файлы")
        items = []
        for rel in clean:
            name = rel.rsplit("/", 1)[-1]
            url = (MODELSCOPE_API + "/models/" + quote(repo, safe="/") + "/repo?Revision=master&FilePath="
                   + quote(rel, safe=""))
            items.append({"url": url, "name": name, "headers": {}})
        spec = {"source": src, "repo": repo, "paths": clean, "label": label or clean[0].rsplit("/", 1)[-1]}
        return spec, items
    if src == "ollama":
        ref = body.get("model") or body.get("ref") or body.get("repo") or ""
        if ":" not in str(ref) and body.get("paths"):
            ref = str(ref) + ":" + str((body.get("paths") or [""])[0])
        items, spec = ollama_resolve(ref, body.get("filename") or "")
        spec["source"] = "ollama"
        spec["filename"] = items[0]["name"] if items else ""
        spec["label"] = label or ("%s (%s)" % (spec["model"], items[0]["name"]) if items else spec["model"])
        return spec, items
    urls = body.get("urls") or ([body.get("url")] if body.get("url") else [])
    if isinstance(urls, str):
        urls = [urls]
    urls = [str(u).strip() for u in urls if str(u or "").strip()]
    if not urls:
        raise ValueError("не указана ссылка (url)")
    fname = str(body.get("filename") or "").strip()
    items = []
    for i, u in enumerate(urls):
        if not re.match(r"^https?://", u, re.I):
            raise ValueError("ссылка должна начинаться с http:// или https://")
        name = _url_basename(u, fname if len(urls) == 1 else "")
        if len(urls) > 1 and fname:
            base, ext = os.path.splitext(_sanitize_gguf_name(fname))
            name = "%s-%d%s" % (base, i + 1, ext)
        items.append({"url": u, "name": name, "headers": {}})
    spec = {"source": "url", "urls": urls, "filename": items[0]["name"] if len(items) == 1 else "",
            "paths": [it["name"] for it in items],
            "label": label or (items[0]["name"] if len(items) == 1 else "Прямые ссылки (%d)" % len(items))}
    return spec, items


def _start_download(spec, items):
    global HF_DL, HF_DL_ITEMS
    if not items:
        raise ValueError("нет файлов для загрузки")
    with LOCK:
        if HF_DL and HF_DL.get("stage") == "downloading":
            HF_QUEUE.append(spec)
            position = len(HF_QUEUE)
            snap = None
        else:
            HF_DL_CANCEL.clear()
            HF_DL_ITEMS = list(items)
            file_names = [it["name"] for it in items]
            first_file = file_names[0] if file_names else ""
            total_guess = sum(int(it.get("size") or 0) for it in items)
            HF_DL = {
                "id": uuid.uuid4().hex[:10], "stage": "downloading", "source": spec.get("source", "hf"),
                "repo": spec.get("repo", ""), "model": spec.get("model", ""),
                "paths": spec.get("paths", []), "urls": spec.get("urls", []),
                "filename": spec.get("filename", ""),
                "label": spec.get("label") or first_file,
                "file_index": 0, "files_count": len(items), "current_file": first_file,
                "done_bytes": 0, "total_bytes": total_guess, "percent": 0, "speed_bps": 0, "eta_s": 0,
                "error": "", "message": "Подключение к источнику…", "started_at": time.time(),
                "updated_at": time.time(), "dest_files": [],
            }
            snap = copy.deepcopy(HF_DL)
            position = 0
    if snap is None:
        _hf_queue_save()
        return {"queued": True, "position": position, "source": spec.get("source", "hf"),
                "repo": spec.get("repo", ""), "label": spec.get("label", ""), "stage": "queued"}
    _hf_dl_persist()
    threading.Thread(target=run_download, args=(list(items),), daemon=True).start()
    return snap


def start_hf_download(repo, paths, label="", source="hf"):
    return start_download_request({"source": source, "repo": repo, "paths": paths, "label": label})


def start_download_request(body):
    spec, items = _resolve_download_request(body)
    return _start_download(spec, items)


def cancel_hf_download():
    with LOCK:
        active = bool(HF_DL and HF_DL.get("stage") == "downloading")
    if active:
        HF_DL_CANCEL.set()
        return True
    return False


def clear_hf_download():
    global HF_DL, HF_DL_ITEMS
    with LOCK:
        if HF_DL and HF_DL.get("stage") == "downloading":
            return False
        HF_DL = None
        HF_DL_ITEMS = []
    _hf_dl_state_clear()
    return True


def run_download(items):
    token = read_hf_token()
    src_name = str((hf_download_info() or {}).get("source") or "hf")
    models_dir = HOME + "/.hermes/models"
    total_known = 0
    completed = 0
    dest_files = []
    last_file = ""
    last_persist = time.time()
    MAX_TRIES = 40  # переживаем временные обрывы Wi-Fi/DNS (докачка через Range)
    try:
        os.makedirs(models_dir, exist_ok=True)
        for idx, item in enumerate(items):
            if HF_DL_CANCEL.is_set():
                raise _HfCancelled()
            fname = os.path.basename(str(item.get("name") or "model.gguf"))
            if not fname.lower().endswith(".gguf"):
                fname += ".gguf"
            last_file = fname
            dest = os.path.join(models_dir, fname)
            url = str(item.get("url") or "")
            extra_headers = dict(item.get("headers") or {})
            use_token = bool(item.get("hf_token")) and bool(token)
            file_known = int(item.get("size") or 0)
            _hf_dl_update(file_index=idx, current_file=fname, message="Загрузка %s…" % fname)
            file_done = False
            for attempt in range(1, MAX_TRIES + 1):
                if HF_DL_CANCEL.is_set():
                    raise _HfCancelled()
                existing = os.path.getsize(dest) if os.path.exists(dest) else 0
                headers = {"User-Agent": HF_UA, "Accept": "*/*", "Accept-Encoding": "identity"}
                headers.update(extra_headers)
                if use_token:
                    headers["Authorization"] = "Bearer " + token
                if existing > 0:
                    headers["Range"] = "bytes=%d-" % existing
                req = urllib.request.Request(url, headers=headers)
                try:
                    resp = HF_OPENER.open(req, timeout=60)
                except urllib.error.HTTPError as e:
                    if e.code == 416 and existing > 0:
                        cr = e.headers.get("Content-Range") or ""
                        m = re.search(r"/(\d+)\s*$", cr)
                        if m and int(m.group(1)) == existing:
                            completed += existing
                            total_known = max(total_known, completed)
                            dest_files.append(dest)
                            _hf_dl_update(done_bytes=completed, total_bytes=total_known,
                                          percent=int(min(99, completed * 100 / total_known)) if total_known else 0,
                                          updated_at=time.time())
                            file_done = True
                            break
                    raise RuntimeError(_hf_http_error(e, token if use_token else "", src_name))
                except Exception as e:
                    if attempt >= MAX_TRIES:
                        raise RuntimeError("сеть недоступна: " + str(e)[:160])
                    print("download open retry %d/%d: %s" % (attempt, MAX_TRIES, str(e)[:120]), flush=True)
                    _hf_dl_update(message="Нет сети — повтор %d/%d…" % (attempt, MAX_TRIES), updated_at=time.time())
                    time.sleep(min(20, 3 + attempt * 2))
                    continue
                attempt_error = ""
                try:
                    with resp:
                        status = getattr(resp, "status", 200)
                        if status == 206:
                            cr = resp.headers.get("Content-Range") or ""
                            m = re.search(r"bytes (\d+)-(\d+)/(\d+)", cr)
                            if m:
                                start = int(m.group(1))
                                part_total = int(m.group(3))
                            else:
                                start = existing
                                part_total = existing + int(resp.headers.get("Content-Length") or file_known or 0)
                            mode = "ab" if start == existing and existing > 0 else "wb"
                            if mode == "wb":
                                start = 0
                        else:
                            start = 0
                            part_total = int(resp.headers.get("Content-Length") or file_known or 0)
                            mode = "wb"
                        total_known = max(total_known, completed + (part_total or 0))
                        _hf_dl_update(total_bytes=total_known, done_bytes=completed + start, current_file=fname,
                                      message="Загрузка %s…" % fname, updated_at=time.time())
                        done_now = start
                        sample_t = time.time()
                        sample_done = 0
                        last_upd = 0.0
                        with open(dest, mode) as f:
                            while True:
                                if HF_DL_CANCEL.is_set():
                                    raise _HfCancelled()
                                chunk = resp.read(1024 * 1024)
                                if not chunk:
                                    break
                                f.write(chunk)
                                done_now += len(chunk)
                                sample_done += len(chunk)
                                now = time.time()
                                if now - last_upd >= 0.4:
                                    dt = max(0.05, now - sample_t)
                                    speed = sample_done / dt
                                    overall_done = completed + done_now
                                    overall_total = max(total_known, completed + (part_total or 0))
                                    eta = int((overall_total - overall_done) / speed) if (speed > 0 and overall_total > overall_done) else 0
                                    pct = int(min(99, overall_done * 100 / overall_total)) if overall_total else 0
                                    _hf_dl_update(done_bytes=overall_done, total_bytes=overall_total, percent=pct,
                                                  speed_bps=int(speed), eta_s=eta, updated_at=now)
                                    sample_t = now
                                    sample_done = 0
                                    last_upd = now
                                    if now - last_persist >= 5:
                                        _hf_dl_persist()
                                        last_persist = now
                            f.flush()
                            os.fsync(f.fileno())
                    if part_total and done_now < part_total:
                        attempt_error = "недокачано %.0f из %.0f МБ" % (done_now / 1e6, part_total / 1e6)
                    else:
                        completed += done_now
                        total_known = max(total_known, completed)
                        dest_files.append(dest)
                        pct = int(min(99, completed * 100 / total_known)) if total_known else 0
                        _hf_dl_update(done_bytes=completed, total_bytes=total_known, percent=pct, updated_at=time.time())
                        file_done = True
                        break
                except _HfCancelled:
                    raise
                except Exception as e:
                    attempt_error = str(e)[:160]
                if HF_DL_CANCEL.is_set():
                    raise _HfCancelled()
                if attempt >= MAX_TRIES:
                    raise RuntimeError("загрузка прервана: " + (attempt_error or "ошибка"))
                print("download stream retry %d/%d: %s" % (attempt, MAX_TRIES, attempt_error), flush=True)
                _hf_dl_update(message="Обрыв связи (%d/%d), докачиваю…" % (attempt, MAX_TRIES), updated_at=time.time())
                time.sleep(min(20, 3 + attempt * 2))
            if not file_done:
                raise RuntimeError("не удалось скачать " + fname)
        _hf_dl_update(stage="done", percent=100, done_bytes=total_known, total_bytes=total_known,
                      speed_bps=0, eta_s=0, dest_files=dest_files, updated_at=time.time(),
                      message="Готово: %s" % (last_file or ""))
        _hf_dl_state_clear()
        _hf_start_next()
    except _HfCancelled:
        _hf_dl_update(stage="cancelled", speed_bps=0, eta_s=0, dest_files=dest_files, updated_at=time.time(),
                      message="Загрузка отменена — при следующем запуске продолжится с того же места")
        _hf_dl_persist()
        _hf_start_next()
    except Exception as e:
        msg = str(e)[:500]
        _hf_dl_update(stage="error", error=msg, speed_bps=0, eta_s=0, dest_files=dest_files, updated_at=time.time(),
                      message="Ошибка загрузки: " + msg[:240])
        _hf_dl_persist()
        print("download error:", msg[:300], flush=True)
        _hf_start_next()


# ---------------- GGUF metadata ----------------
def _rd(f, n):
    b = f.read(n)
    if len(b) != n:
        raise EOFError("short read")
    return b


def _u32(f):
    return struct.unpack("<I", _rd(f, 4))[0]


def _u64(f):
    return struct.unpack("<Q", _rd(f, 8))[0]


def _str(f):
    n = _u64(f)
    if n > 10 * 1024 * 1024:
        raise ValueError("string too long")
    return _rd(f, n).decode("utf-8", "replace")


_FIXED = {0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2), 4: ("<I", 4),
          5: ("<i", 4), 6: ("<f", 4), 7: ("<B", 1), 10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8)}


def _skip_val(f, t):
    if t in _FIXED:
        _rd(f, _FIXED[t][1])
    elif t == 8:
        n = _u64(f)
        if n > 100 * 1024 * 1024:
            raise ValueError("str too long")
        f.seek(n, os.SEEK_CUR)
    elif t == 9:
        et = _u32(f)
        cnt = _u64(f)
        if et in _FIXED:
            f.seek(_FIXED[et][1] * cnt, os.SEEK_CUR)
        else:
            for _ in range(min(cnt, 2000000)):
                _skip_val(f, et)
    else:
        raise ValueError("unknown gguf type %r" % t)


def _read_val(f, t):
    if t in _FIXED:
        fmt, sz = _FIXED[t]
        return struct.unpack(fmt, _rd(f, sz))[0]
    if t == 8:
        return _str(f)
    _skip_val(f, t)
    return None


def read_gguf_meta(path):
    meta = {"name": None, "architecture": None, "n_ctx_train": None}
    with open(path, "rb") as f:
        if _rd(f, 4) != b"GGUF":
            raise ValueError("not GGUF")
        ver = _u32(f)
        if ver == 1:
            _rd(f, 4); _rd(f, 4)  # tensor_count, kv_count 32-bit
            n_kv = struct.unpack("<I", _rd(f, 4))[0]
            hdr32 = True
        else:
            _u64(f)
            n_kv = _u64(f)
            hdr32 = False
        arch = None
        ctx = None
        name = None
        for _ in range(min(n_kv, 200000)):
            klen = _u32(f) if hdr32 else _u64(f)
            key = _rd(f, klen).decode("utf-8", "replace")
            vt = _u32(f)
            val = _read_val(f, vt)
            if key == "general.architecture" and isinstance(val, str):
                arch = val
            elif key == "general.name" and isinstance(val, str):
                name = val
            elif key.endswith(".context_length") and isinstance(val, int):
                if arch is None or key == arch + ".context_length":
                    ctx = val
            meta["architecture"] = arch
            meta["name"] = name
            meta["n_ctx_train"] = ctx
            if arch is not None and ctx is not None and name is not None:
                break
    return meta


KV_LIGHT_ARCHS = ("qwen3moe", "qwen2moe", "gpt-oss", "gptoss")  # маленький KV-кэш (мало KV-голов) — 64K влезает даже на 11-12-ГБ модели


def make_plan(native, size_bytes=0, arch=None):
    big = (size_bytes or 0) > 9800000000
    target = 32768 if (big and arch not in KV_LIGHT_ARCHS) else TARGET_CTX
    arch_note = ""
    arch_extra = ""  # --reasoning-effort low проверен: агентные циклы не ускоряет (доминирует prefill ~10K промпта), а надёжность падает — оставляем default (medium)
    if arch == "deepseek2" and target > 32768:
        if (size_bytes or 0) <= 7500000000:
            # Q2_K (6.43 ГБ): 64K проверено — Hermes требует ≥64K, MemAvail ~2.2 ГБ
            arch_note = " (deepseek2: 64K для Q2_K — KV-кэш ~7.6 ГБ, RAM впритык)"
        else:
            target = 32768
            arch_note = " (deepseek2: максимум 32K — KV-кэш этой архитектуры съедает RAM)"
    if not native:
        return target, arch_extra, None, ("Контекст модели не прочитан — запускаю %dK без YaRN" % (target // 1024)) + arch_note
    if native >= target:
        return target, arch_extra, None, arch_note.strip()
    scale = math.ceil(target / native * 100.0) / 100.0
    extra = "--rope-scaling yarn --rope-scale %g --yarn-orig-ctx %d" % (scale, native)
    if arch_extra:
        extra = (extra + " " + arch_extra).strip()
    note = "Родной контекст %d → YaRN ×%g до %d" % (native, scale, target)
    if big and arch not in KV_LIGHT_ARCHS:
        note += " (большая модель: контекст снижен до 32K для экономии RAM)"
    if native < 32768:
        note += "; качество может быть ниже"
    return target, extra, scale, (note + arch_note).strip()


def make_alias(filename):
    stem = re.sub(r"\.gguf$", "", filename, flags=re.I)
    stem = re.sub(r"-\d{5}-of-\d{5}$", "", stem)
    s = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return (s[:60] or "npu-model")


def model_info(path):
    st = os.stat(path)
    fn = os.path.basename(path)
    key = (path, st.st_size, int(st.st_mtime))
    meta = META_CACHE.get(key)
    if meta is None:
        try:
            meta = read_gguf_meta(path)
        except Exception as e:
            meta = {"name": None, "architecture": None, "n_ctx_train": None, "error": str(e)}
        META_CACHE[key] = meta
    target, extra, scale, note = make_plan(meta.get("n_ctx_train"), st.st_size, meta.get("architecture"))
    name = meta.get("name") or re.sub(r"\.gguf$", "", fn, flags=re.I).replace("_", " ")
    label = load_labels().get(fn, "")
    return {
        "file": fn, "path": path, "size_bytes": st.st_size,
        "name": label or name, "base_name": name, "label": label, "alias": make_alias(fn),
        "arch": meta.get("architecture"), "n_ctx_train": meta.get("n_ctx_train"),
        "target_ctx": target, "yarn_scale": scale, "extra": extra, "note": note,
        "active": False,
    }


def discover_models():
    active = get_active()
    with LOCK:
        dl = copy.deepcopy(HF_DL)
    dl_names = set()
    if dl and dl.get("stage") == "downloading":
        for p in (dl.get("paths") or []):
            dl_names.add(str(p).rsplit("/", 1)[-1])
    res = []
    seen = set()
    for d in MODEL_DIRS:
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(".gguf") or fn in seen:
                continue
            if fn in dl_names:
                continue
            p = os.path.join(d, fn)
            if not os.path.isfile(p):
                continue
            seen.add(fn)
            try:
                info = model_info(p)
            except Exception:
                continue
            info["active"] = bool(active and active.get("file") == fn)
            res.append(info)
    return res


# ---------------- active config ----------------
def parse_conf_text(txt):
    d = {}
    for line in txt.splitlines():
        m = re.match(r"^([A-Z_]+)=(.*)$", line.strip())
        if not m:
            continue
        k, v = m.group(1), m.group(2)
        if len(v) >= 2 and v[0] == "'" and v[-1] == "'":
            v = v[1:-1].replace("'\\''", "'")
        d[k] = v
    if not d.get("MODEL"):
        return None
    try:
        ctx = int(d.get("CTX") or TARGET_CTX)
    except Exception:
        ctx = TARGET_CTX
    return {
        "file": d.get("SOURCE", ""), "deployed": d.get("MODEL", ""),
        "alias": d.get("ALIAS", "npu-model"), "name": d.get("NAME", ""),
        "ctx": ctx, "extra": d.get("EXTRA_ARGS", ""),
    }


def conf_text(a):
    def q(v):
        return "'" + str(v).replace("'", "'\\''") + "'"
    return "\n".join([
        "MODEL=" + q(a.get("deployed", "")),
        "CTX=%d" % int(a.get("ctx") or TARGET_CTX),
        "ALIAS=" + q(a.get("alias", "npu-model")),
        "NAME=" + q(a.get("name", "")),
        "SOURCE=" + q(a.get("file", "")),
        "EXTRA_ARGS=" + q(a.get("extra", "")),
    ]) + "\n"


def get_active():
    global ACTIVE_CACHE
    r = adb(["shell", "cat " + CONF_DEV], timeout=8)
    if r.returncode == 0 and "MODEL=" in (r.stdout or ""):
        a = parse_conf_text(r.stdout)
        if a:
            ACTIVE_CACHE = a
            return dict(a)
    return dict(ACTIVE_CACHE or DEFAULT_ACTIVE)


def write_conf(a):
    os.makedirs(os.path.dirname(CONF_LOCAL), exist_ok=True)
    with open(CONF_LOCAL, "w", encoding="utf-8") as f:
        f.write(conf_text(a))
    r = adb(["push", CONF_LOCAL, CONF_DEV], timeout=20)
    if r.returncode != 0:
        raise RuntimeError("adb push conf failed: " + ((r.stdout or "") + (r.stderr or ""))[-200:])


# ---------------- deploy job ----------------
def _upd(job, **kw):
    with LOCK:
        job.update(kw)


def _restart_gateway(gjob=None):
    """Перезапуск Hermes gateway: дождаться остановки старого (освобождение порта 8642), старт нового, ожидание health."""
    try:
        pk = shutil.which("pkill", path=ENV["PATH"]) or (PREFIX + "/bin/pkill")
        subprocess.run([pk, "-f", "gateway run"], capture_output=True, timeout=10, env=ENV)
    except Exception:
        pass
    # Старый gateway корректно завершается ~31 с и держит порт 8642; иначе новый не забиндится и выйдет.
    t_stop = time.time()
    while time.time() - t_stop < 60:
        if gateway_status() != 200:
            break
        if gjob is not None:
            _upd(gjob, stage="gateway", percent=100,
                 message="Жду остановки старого gateway… %.0f с" % (time.time() - t_stop))
        time.sleep(1.0)
    time.sleep(1.0)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        logf = open(LOG_DIR + "/gateway.log", "ab")
        subprocess.Popen([HERMES, "gateway", "run"], stdin=subprocess.DEVNULL, stdout=logf,
                         stderr=subprocess.STDOUT, start_new_session=True, env=ENV, cwd=HOME)
    except Exception:
        pass
    gw = 0
    t1 = time.time()
    while time.time() - t1 < 90:
        gw = gateway_status()
        if gw == 200:
            break
        if gjob is not None:
            _upd(gjob, stage="gateway", message="Жду Hermes API (8642)… %.0f с" % (time.time() - t1))
        time.sleep(1.5)
    return gw


def run_deploy(model):
    global JOB, ACTIVE_CACHE
    fn = model["file"]
    src = model["path"]
    size = model["size_bytes"]
    prev = get_active()
    job = {
        "id": uuid.uuid4().hex[:10], "file": fn, "name": model.get("name", fn),
        "stage": "starting", "message": "Подготовка…", "percent": 0,
        "done_bytes": 0, "total_bytes": size, "error": None, "log_tail": "",
        "started_at": time.time(),
    }
    with LOCK:
        JOB = job
        gjob = JOB
    try:
        if size > 12 * 1024 * 1024 * 1024:
            msg = ("Модель %.1f ГБ слишком велика: вместе с Hermes-сервером не хватит RAM (24 ГБ) — "
                   "планшет может зависнуть. Загрузка на NPU отклонена." % (size / 1e9))
            _upd(gjob, stage="error", error=msg, message="Отказ: " + msg)
            return
        if not ensure_adb():
            raise RuntimeError("root (su) и ADB 127.0.0.1:5555 недоступны — сервер не запущен?")
        if fn == prev.get("file") and npu_health():
            # Модель уже активна — но профиль инструментов мог смениться/отсутствовать: применяем
            try:
                alias0 = prev.get("alias") or make_alias(fn)
                changed, _ = apply_tool_profile(alias0)
            except Exception:
                changed = False
            try:
                _, vchanged = configure_vision(gjob)
            except Exception:
                vchanged = False
            if changed or vchanged:
                _upd(gjob, stage="gateway", percent=100, message="Профиль/vision обновлены — перезапускаю gateway…")
                _restart_gateway(gjob)
            _upd(gjob, stage="done", percent=100, done_bytes=size, message="Модель уже активна на NPU")
            return
        if root_ok():
            # root-процесс llama-server читает модель прямо из ~/.hermes/models — копии в /data/local/tmp не нужны
            if not os.path.isfile(src) or os.path.getsize(src) != size:
                raise RuntimeError("файл модели изменился или недоступен: " + src)
            deployed = src
            _upd(gjob, stage="loading", percent=99, done_bytes=size,
                 message="Модель читается напрямую из ~/.hermes/models (root)")
        else:
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", fn)
            dest = "/data/local/tmp/npu-models/" + safe
            deployed = None
            for cand in (dest, prev.get("deployed"), "/data/local/tmp/hermes14b.gguf"):
                if cand and remote_size(cand) == size:
                    deployed = cand
                    break
            if deployed is None:
                adb(["shell", "mkdir -p /data/local/tmp/npu-models"], timeout=15)
                part = dest + ".part"
                adb(["shell", "rm -f " + shq(part)], timeout=15)
                _upd(gjob, stage="copying", message="Копирую модель на NPU: 0 / %.0f МБ" % (size / 1e6))
                p = subprocess.Popen([ADB, "-s", SERIAL, "push", src, part],
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=ENV)
                while p.poll() is None:
                    sz = remote_size(part) or 0
                    pct = min(99, int(sz * 100 / size)) if size else 0
                    _upd(gjob, percent=pct, done_bytes=sz,
                         message="Копирую модель на NPU: %.0f / %.0f МБ (%d%%)" % (sz / 1e6, size / 1e6, pct))
                    time.sleep(1.0)
                out = p.stdout.read() if p.stdout else ""
                if p.returncode != 0:
                    raise RuntimeError("adb push не удался: " + out[-200:])
                r = adb(["shell", "mv " + shq(part) + " " + shq(dest)], timeout=20)
                if r.returncode != 0 or remote_size(dest) != size:
                    raise RuntimeError("не удалось переименовать файл модели на устройстве")
                deployed = dest
        alias = make_alias(fn)
        dispname = model.get("name", fn)
        if fn == DEFAULT_ACTIVE["file"]:
            alias = DEFAULT_ACTIVE["alias"]
            dispname = DEFAULT_ACTIVE["name"]
        elif fn == prev.get("file") and prev.get("alias"):
            alias = prev["alias"]
        new_active = {
            "file": fn, "deployed": deployed, "alias": alias,
            "name": dispname, "ctx": model.get("target_ctx") or TARGET_CTX,
            "extra": model.get("extra") or "",
        }
        _upd(gjob, stage="restarting", percent=99, done_bytes=size, message="Перезапускаю NPU-сервер…")
        write_conf(new_active)
        r = adb(["shell", "sh " + LAUNCHER], timeout=30)
        if r.returncode != 0:
            raise RuntimeError("launcher: " + ((r.stdout or "") + (r.stderr or ""))[-300:])
        t0 = time.time()
        ok = False
        while time.time() - t0 < 180:
            if npu_health():
                ok = True
                break
            if time.time() - t0 > 8:
                r = adb(["shell", "pgrep -f 'bin/llama-server' | head -1"], timeout=8)
                if not (r.stdout or "").strip():
                    break
            _upd(gjob, stage="waiting", message="Загружаю модель на NPU… %.0f с" % (time.time() - t0))
            time.sleep(1.5)
        if not ok:
            tail = remote_log_tail(25)
            _upd(gjob, stage="rollback", message="Модель не запустилась — возвращаю " + str(prev.get("alias")),
                 log_tail=tail)
            rb_ok = False
            try:
                write_conf(prev)
                adb(["shell", "sh " + LAUNCHER], timeout=30)
                t1 = time.time()
                while time.time() - t1 < 150:
                    if npu_health():
                        rb_ok = True
                        break
                    time.sleep(1.5)
            except Exception as e:
                tail += " | rollback err: " + str(e)
            _upd(gjob, log_tail=tail)
            raise RuntimeError("NPU не поднялся на модели %s (лог: %s). Откат: %s" % (
                fn, " | ".join(tail.strip().splitlines()[-4:])[-300:], "ok" if rb_ok else "FAILED"))
        _upd(gjob, stage="gateway", percent=100,
             message="Обновляю Hermes (модель по умолчанию, профиль инструментов и gateway)…")
        try:
            subprocess.run([HERMES, "config", "set", "model.default", alias],
                           capture_output=True, text=True, timeout=40, env=ENV)
        except Exception:
            pass
        try:
            apply_tool_profile(alias)
        except Exception as e:
            print("apply_tool_profile err:", e, flush=True)
        try:
            configure_vision(gjob)
        except Exception as e:
            print("configure_vision err:", e, flush=True)
        gw = _restart_gateway(gjob)
        ACTIVE_CACHE = dict(new_active)
        if gw == 200:
            _upd(gjob, stage="done", percent=100, done_bytes=size,
                 message="Активна модель: %s (Hermes готов)" % dispname, error=None)
        else:
            _upd(gjob, stage="done", percent=100, done_bytes=size,
                 message="Модель %s на NPU, но Hermes API не ответил (HTTP %s)" % (dispname, gw),
                 error=None)
    except Exception as e:
        _upd(gjob, stage="error", error=str(e), message="Ошибка: " + str(e)[:400])
        print("deploy error:", e, flush=True)


def mem_info():
    d = {}
    try:
        with open("/proc/meminfo", "r") as f:
            for line in f:
                k, v = line.split(":", 1)
                if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                    parts = v.split()
                    if parts:
                        d[k] = int(parts[0]) * 1024
    except Exception:
        pass
    return d


def build_status():
    active = get_active()
    with LOCK:
        job = copy.deepcopy(JOB)
    return {
        "ok": True, "time": time.time(), "adb": adb_ready(), "root": root_ok(),
        "npu_health": npu_health(), "gateway": gateway_status(),
        "active": active, "job": job, "mem": mem_info(),
        "tool_profile": sorted(TOOL_PROFILES.get(active.get("alias", ""), ALL_API_TOOLSETS)),
        "vision_npu": vlm_npu_health(),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/status":
            self._send(200, build_status())
        elif path == "/sources":
            self._send(200, {
                "sources": DOWNLOAD_SOURCES,
                "usage": {
                    "search": "GET /hf/models?source=hf|hf-mirror|modelscope&q=... (для modelscope: page/size)",
                    "files": "GET /hf/files?source=hf|hf-mirror|modelscope&repo=owner/name",
                    "download": "POST /hf/download или POST /download: {source, repo, paths, label} | {source:'ollama', model:'name:tag', label} | {source:'url', url:'https://.../file.gguf', label}",
                    "job": "GET /hf/download",
                },
            })
        elif path == "/models":
            self._send(200, {"models": discover_models()})
        elif path == "/hf/models":
            try:
                qs = parse_qs(parsed.query)
                self._send(200, hf_search(qs))
            except urllib.error.HTTPError as e:
                code = e.code if e.code in (400, 401, 403, 404) else 502
                self._send(code, {"error": _hf_http_error(e, "", (parse_qs(parsed.query).get("source") or ["hf"])[0])})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:
                self._send(502, {"error": "Источник недоступен: " + str(e)[:200]})
        elif path == "/modelscope/search":
            try:
                qs = parse_qs(parsed.query)
                qs["source"] = ["modelscope"]
                self._send(200, hf_search(qs))
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:
                self._send(502, {"error": "ModelScope недоступен: " + str(e)[:200]})
        elif path == "/hf/token":
            self._send(200, hf_token_info())
        elif path == "/hf/bookmarks":
            self._send(200, {"bookmarks": bookmarks_list()})
        elif path == "/hf/download":
            self._send(200, {"job": hf_download_info(), "queue": hf_queue_info()})
        elif path == "/labels":
            self._send(200, {"labels": load_labels()})
        elif path == "/sd/status":
            job = img_job_info()
            self._send(200, {"job": job, "images": list_images(), "ready": sd_ready(),
                             "model": os.path.basename(SD_MODEL), "models": sd_models_info(),
                             "edit_models": sd_edit_models_info(),
                             "busy": job.get("stage") == "generating"})
        elif path == "/sd/image":
            name = (parse_qs(parsed.query).get("name") or [""])[0]
            p = sd_image_path(name)
            if not p:
                self._send(404, {"error": "not found"})
                return
            try:
                with open(p, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                self._send(500, {"error": str(e)[:160]})
        elif path in ("/hf/files", "/modelscope/files"):
            qs = parse_qs(parsed.query)
            repo = (qs.get("repo") or [""])[0]
            if path == "/modelscope/files":
                source = "modelscope"
            else:
                source = (qs.get("source") or ["hf"])[0]
            try:
                self._send(200, hf_files(repo, source))
            except urllib.error.HTTPError as e:
                code = e.code if e.code in (400, 401, 403, 404) else 502
                self._send(code, {"error": _hf_http_error(e, read_hf_token() if source == "hf" else "", source)})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:
                self._send(502, {"error": "Не удалось получить файлы: " + str(e)[:200]})
        else:
            self._send(404, {"error": "not found"})

    def _upload(self, raw_name):
        name = os.path.basename(str(raw_name or "").strip())
        if not name.lower().endswith(".gguf"):
            self._send(400, {"error": "Файл должен быть в формате .gguf"})
            return
        name = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._\-() ]+", "_", name).strip() or "local-model.gguf"
        if not name.lower().endswith(".gguf"):
            name += ".gguf"
        try:
            ln = int(self.headers.get("Content-Length") or 0)
        except Exception:
            ln = 0
        if ln <= 0:
            self._send(411, {"error": "Не указан размер файла (Content-Length)"})
            return
        d = HOME + "/.hermes/models"
        os.makedirs(d, exist_ok=True)
        dest = os.path.join(d, name)
        if os.path.exists(dest):
            self._send(409, {"error": "Модель с именем %s уже есть в ~/.hermes/models" % name})
            return
        part = dest + ".part"
        remaining = ln
        try:
            with open(part, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
                f.flush()
                os.fsync(f.fileno())
            if remaining != 0:
                try:
                    os.remove(part)
                except Exception:
                    pass
                self._send(400, {"error": "Соединение прервано, файл не сохранён"})
                return
            os.replace(part, dest)
        except Exception as e:
            try:
                os.remove(part)
            except Exception:
                pass
            self._send(500, {"error": str(e)[:200]})
            return
        self._send(200, {"ok": True, "file": name, "size_bytes": ln})

    def do_POST(self):
        global JOB
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/upload":
            qs = parse_qs(parsed.query)
            self._upload((qs.get("name") or [""])[0])
            return
        if path in ("/hf/download/cancel", "/hf/download/clear"):
            try:
                ln = int(self.headers.get("Content-Length") or 0)
                if ln > 0:
                    self.rfile.read(ln)
            except Exception:
                pass
            if path == "/hf/download/cancel":
                self._send(200, {"ok": True, "cancelled": cancel_hf_download()})
            else:
                self._send(200, {"ok": clear_hf_download()})
            return
        if path not in ("/deploy", "/hf/token", "/hf/bookmarks", "/hf/download", "/download", "/labels",
                        "/sd/generate", "/sd/edit", "/sd/delete", "/vision/acquire", "/vision/release"):
            self._send(404, {"error": "not found"})
            return
        try:
            ln = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(ln).decode("utf-8") or "{}")
            if not isinstance(body, dict):
                raise ValueError("bad json")
        except Exception:
            self._send(400, {"error": "bad json"})
            return
        if path == "/vision/acquire":
            ok = vision_acquire()
            self._send(200 if ok else 503, {"ok": ok, "vlm": vlm_npu_health(), "npu": npu_health()})
            return
        if path == "/vision/release":
            ok = vision_release()
            self._send(200 if ok else 503, {"ok": ok, "vlm": vlm_npu_health(), "npu": npu_health()})
            return
        if path == "/hf/token":
            try:
                info = save_hf_token(body.get("token") or "")
                self._send(200, {"ok": True, **info})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            return
        if path == "/hf/bookmarks":
            try:
                self._send(200, bookmark_update(body))
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": "Не удалось сохранить закладку: " + str(e)[:160]})
            return
        if path in ("/hf/download", "/download"):
            try:
                snap = start_download_request(body)
                if isinstance(snap, dict) and snap.get("queued"):
                    self._send(202, {"ok": True, "queued": True, "position": snap.get("position"),
                                     "job": hf_download_info(), "queue": hf_queue_info()})
                else:
                    self._send(202, {"ok": True, "job": snap, "queue": hf_queue_info()})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except urllib.error.HTTPError as e:
                code = e.code if e.code in (400, 401, 403, 404) else 502
                self._send(502, {"error": _hf_http_error(e, read_hf_token(), (body.get("source") or "hf"))})
            except RuntimeError as e:
                self._send(409, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": "Не удалось начать загрузку: " + str(e)[:160]})
            return
        if path == "/labels":
            try:
                labels = save_label(body.get("file"), body.get("label"))
                self._send(200, {"ok": True, "labels": labels})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": "Не удалось сохранить название: " + str(e)[:160]})
            return
        if path == "/sd/generate":
            try:
                job = start_image_job(body)
                self._send(202, {"ok": True, "job": job})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except RuntimeError as e:
                self._send(409, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": "Не удалось запустить генерацию: " + str(e)[:160]})
            return
        if path == "/sd/edit":
            try:
                job = start_edit_job(body)
                self._send(202, {"ok": True, "job": job})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except RuntimeError as e:
                self._send(409, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": "Не удалось запустить редактирование: " + str(e)[:160]})
            return
        if path == "/sd/delete":
            name = os.path.basename(str(body.get("name") or "").strip())
            p = sd_image_path(name)
            if not p:
                self._send(404, {"error": "файл не найден"})
                return
            try:
                os.remove(p)
                self._send(200, {"ok": True})
            except Exception as e:
                self._send(500, {"error": str(e)[:160]})
            return
        fname = str(body.get("file") or "")
        models = discover_models()
        m = next((x for x in models if x["file"] == fname), None)
        if not m:
            self._send(404, {"error": "модель не найдена (искал в ~/.hermes/models и ~/models)"})
            return
        with LOCK:
            if JOB and JOB.get("stage") not in ("done", "error"):
                self._send(409, {"error": "Уже идёт операция: " + str(JOB.get("message"))})
                return
            JOB = {"id": "pending", "stage": "starting", "message": "Запуск…", "percent": 0,
                   "done_bytes": 0, "total_bytes": m["size_bytes"], "file": fname, "error": None}
        t = threading.Thread(target=run_deploy, args=(m,), daemon=True)
        t.start()
        self._send(202, {"ok": True, "file": fname})


def wakelock_watchdog():
    """Не даём Android заморозить Termux (gateway/dashboard) в фоне: держим wake lock.
    Периодически переустанавливаем lock (unlock+lock), т.к. после снятия системой
    в TermuxService может остаться «залипший» объект wake lock в состоянии DISABLED."""
    wl = PREFIX + "/bin/termux-wake-lock"
    wu = PREFIX + "/bin/termux-wake-unlock"
    while True:
        try:
            if os.path.exists(wu):
                subprocess.run([wu], capture_output=True, timeout=10, env=ENV)
                time.sleep(0.25)
            if os.path.exists(wl):
                subprocess.run([wl], capture_output=True, timeout=15, env=ENV)
        except Exception:
            pass
        time.sleep(20)


def main():
    os.makedirs(LOG_DIR, exist_ok=True)
    try:
        ensure_adb()
        get_active()
    except Exception:
        pass
    threading.Thread(target=wakelock_watchdog, daemon=True).start()
    _hf_queue_load()
    try:
        if restore_hf_download_state():
            print("hf download state restored (paused, can resume)", flush=True)
    except Exception:
        pass
    srv = ThreadingHTTPServer(("127.0.0.1", 9120), Handler)
    srv.daemon_threads = True
    print("npu-helper listening on 127.0.0.1:9120", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
