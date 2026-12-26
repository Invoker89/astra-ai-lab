# -*- coding: utf-8 -*-
"""telegram-send plugin: deterministic file delivery to the user's Telegram chat.

Registers the ``telegram_send_file`` tool. It sends real attachments via the
already-configured Hermes Telegram transport (``hermes send -t telegram
"MEDIA:/abs/path"``) and returns the actual delivery status, so the agent
cannot hallucinate "files sent" without the file really arriving.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

HERMES_HOME = os.environ.get("HERMES_HOME") or "/data/data/com.termux/files/home/.hermes"
HOME_DIR = os.path.dirname(HERMES_HOME)
HERMES_BIN = (
    os.environ.get("HERMES_BIN")
    or shutil.which("hermes")
    or "/data/data/com.termux/files/usr/bin/hermes"
)
MAX_BYTES = 50 * 1024 * 1024  # Telegram Bot API document limit
_SECRET_NAMES = {".env", "api_server_key.txt", "hf_token.txt", "dashboard_token.txt"}
_SECRET_SUFFIXES = (".keystore", ".jks", ".p12", ".pfx", ".key", ".pem")


def _available():
    return os.path.exists(HERMES_BIN) and os.path.exists(os.path.join(HERMES_HOME, ".env"))


def _is_secret(path: str) -> bool:
    base = os.path.basename(os.path.realpath(path)).lower()
    return (
        base in _SECRET_NAMES
        or base.startswith(".env")
        or base.startswith("id_rsa")
        or base.endswith(_SECRET_SUFFIXES)
    )


def _similar_files(path: str, limit: int = 6):
    """Best-effort list of real files in the same dir whose names resemble the missing one."""
    folder = os.path.dirname(path) or "."
    base = os.path.basename(path).lower()
    tokens = [t for t in "".join(ch if ch.isalnum() else " " for ch in base).split() if len(t) >= 3]
    compact = "".join(tokens)
    out = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for fn in names:
        full = os.path.join(folder, fn)
        if not os.path.isfile(full):
            continue
        low = fn.lower()
        fn_compact = "".join(ch for ch in low if ch.isalnum())
        if (compact and compact in fn_compact) or any(t in fn_compact for t in tokens):
            out.append(full)
            if len(out) >= limit:
                break
    return out


def _send_one(path: str, caption: str = "") -> dict:
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        res = {"ok": False, "path": path, "error": "file not found"}
        similar = _similar_files(path)
        if similar:
            res["similar_files"] = similar
            res["hint"] = "exact path missing; retry telegram_send_file with the closest real path(s) from similar_files"
        else:
            res["hint"] = "no similar files; run: ls -1 <dir> | grep -i <part> to find the real name"
        return res
    if _is_secret(path):
        return {"ok": False, "path": path, "error": "refused: secret/key files cannot be sent to chat"}
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        return {"ok": False, "path": path, "error": "cannot stat file: %s" % exc}
    if size <= 0:
        return {"ok": False, "path": path, "error": "file is empty"}
    if size > MAX_BYTES:
        return {"ok": False, "path": path, "error": "file too large for Telegram bot (>50 MB)"}

    msg = "MEDIA:%s" % path
    if caption and caption.strip():
        msg = caption.strip() + "\n\n" + msg
    env = dict(os.environ)
    env.setdefault("HOME", HOME_DIR)
    env.setdefault("PREFIX", "/data/data/com.termux/files/usr")
    env["PATH"] = env["PREFIX"] + "/bin:/system/bin:" + env.get("PATH", "")
    try:
        proc = subprocess.run(
            [HERMES_BIN, "send", "-t", "telegram", msg],
            capture_output=True, text=True, timeout=150, env=env,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "path": path, "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode == 0 and "Sent to" in out:
        return {"ok": True, "path": path, "name": os.path.basename(path), "bytes": size}
    return {
        "ok": False, "path": path,
        "error": "hermes send failed (rc=%s): %s" % (proc.returncode, out[-300:]),
    }


def _handle_send_file(args, **kwargs):
    args = args or {}
    paths = []
    if isinstance(args.get("paths"), list):
        paths.extend([str(p) for p in args["paths"] if isinstance(p, str) and p.strip()])
    if isinstance(args.get("path"), str) and args["path"].strip():
        paths.append(args["path"].strip())
    uniq, seen = [], set()
    for p in paths:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    if not uniq:
        return json.dumps(
            {"ok": False, "error": "provide 'path' or 'paths' with absolute file path(s)"},
            ensure_ascii=False,
        )
    caption = args.get("caption") if isinstance(args.get("caption"), str) else ""
    results = [_send_one(p, caption if i == 0 else "") for i, p in enumerate(uniq)]
    sent = [r for r in results if r.get("ok")]
    failed = [r for r in results if not r.get("ok")]
    return json.dumps(
        {"ok": not failed, "count": len(results), "sent": sent, "failed": failed},
        ensure_ascii=False,
    )


SCHEMA = {
    "name": "telegram_send_file",
    "description": (
        "Send local file(s) to the user's Telegram chat as real attachments (documents). "
        "MUST be used whenever the user asks to send/receive/attach files or you created "
        "files for the user. Returns the actual delivery status: report success ONLY if "
        "ok=true; otherwise report the error. If a file is not found, the error lists "
        "similar_files — send the closest real match(es) and state their exact names. Never "
        "paste whole file contents instead of sending. Secret files (.env, keys, keystores) are refused."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "paths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Absolute paths of files to send as Telegram attachments (recommended for multiple files).",
            },
            "path": {
                "type": "string",
                "description": "Single absolute path of a file to send (alternative to paths).",
            },
            "caption": {
                "type": "string",
                "description": "Optional short caption/message text for the first file.",
            },
        },
        "required": [],
    },
}


def register(ctx) -> None:
    ctx.register_tool(
        name="telegram_send_file",
        toolset="telegram_send",
        schema=SCHEMA,
        handler=_handle_send_file,
        check_fn=_available,
        description="Send local files to the user's Telegram chat as attachments",
        emoji="📎",
    )
