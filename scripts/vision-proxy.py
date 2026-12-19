#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Умный Vision-прокси (127.0.0.1:8083) для Qwen3-VL-2B на Hexagon NPU (127.0.0.1:8084).

- Если VLM на NPU уже резидентный (лёгкая основная модель) — просто проксирует запрос на 8084.
- Если VLM не запущен (основная модель тяжёлая, напр. 30B на 64K) — делает on-demand своп через helper (9120):
    POST /vision/acquire  — helper останавливает основную NPU-модель и поднимает VLM на NPU;
    запрос проксируется на 8084;
    POST /vision/release  — helper останавливает VLM и возвращает основную модель из npu-active.conf.
"""
import http.server
import json
import os
import threading
import time
import urllib.error
import urllib.request

HOME = os.environ.get("HOME", "/data/data/com.termux/files/home")
LISTEN_PORT = 8083
VLM_PORT = 8084
HELPER = "http://127.0.0.1:9120"
PROXY_LOG = os.path.join(HOME, ".hermes", "logs", "vision-proxy.log")

lock = threading.Lock()


def log(msg):
    try:
        with open(PROXY_LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def vlm_ok(timeout=2.0):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % VLM_PORT, timeout=timeout) as f:
            return f.status == 200
    except Exception:
        return False


def helper_post(path, timeout=200):
    try:
        req = urllib.request.Request(HELPER + path, data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception as e:
        log("helper %s failed: %s" % (path, e))
        return False


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, data, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def do_GET(self):
        if self.path.startswith("/health"):
            self._send(200, json.dumps({"status": "ok", "proxy": True, "backend": "npu", "vlm": vlm_ok()}).encode())
        elif self.path.startswith("/v1/models"):
            self._send(200, b'{"object":"list","data":[{"id":"qwen3-vl-2b-instruct","object":"model"}]}')
        else:
            self._send(404, b'{"error":"not found"}')

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except Exception:
            n = 0
        body = self.rfile.read(n) if n > 0 else b""
        if not self.path.startswith("/v1/chat/completions"):
            self._send(404, b'{"error":"not found"}')
            return
        with lock:
            swapped = False
            code = 502
            ctype = "application/json"
            data = json.dumps({"error": {"message": "vision backend unavailable", "type": "server_error"}}).encode()
            try:
                if not vlm_ok():
                    t0 = time.time()
                    log("vlm not running -> helper /vision/acquire")
                    if not helper_post("/vision/acquire", timeout=120):
                        code = 503
                        data = json.dumps({"error": {"message": "vision: helper /vision/acquire failed", "type": "server_error"}}).encode()
                        self._send(code, data, ctype)
                        return
                    swapped = True
                    log("acquire done in %.1fs" % (time.time() - t0))
                req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % VLM_PORT,
                                             data=body, method="POST", headers={"Content-Type": "application/json"})
                t1 = time.time()
                try:
                    with urllib.request.urlopen(req, timeout=600) as resp:
                        data = resp.read()
                        code = resp.status
                        ctype = resp.headers.get("Content-Type", "application/json")
                except urllib.error.HTTPError as e:
                    code = e.code
                    data = e.read()
                    ctype = "application/json"
                except Exception as e:
                    code = 502
                    data = json.dumps({"error": {"message": "vision backend error: " + str(e)[:200], "type": "server_error"}}).encode()
                log("vlm request done in %.1fs (code %s)" % (time.time() - t1, code))
            finally:
                if swapped:
                    t2 = time.time()
                    ok = helper_post("/vision/release", timeout=200)
                    log("release ok=%s in %.1fs" % (ok, time.time() - t2))
            self._send(code, data, ctype)


def main():
    os.makedirs(os.path.dirname(PROXY_LOG), exist_ok=True)
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", LISTEN_PORT), Handler)
    log("smart vision proxy (NPU + on-demand swap) listening on %d" % LISTEN_PORT)
    srv.serve_forever()


if __name__ == "__main__":
    main()
