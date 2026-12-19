# -*- coding: utf-8 -*-
import json, sys, time, urllib.request, urllib.error, os

HOME = "/data/data/com.termux/files/home"
KEY = open(os.path.join(HOME, ".hermes", "api_server_key.txt")).read().strip()
if KEY.startswith("KEY="):
    KEY = KEY[4:].strip()

prompt = sys.argv[1]
if os.path.isfile(prompt):
    prompt = open(prompt, encoding="utf-8").read().strip()
body = {"model": "hermes-agent", "messages": [{"role": "user", "content": prompt}], "stream": False}
req = urllib.request.Request(
    "http://127.0.0.1:8642/v1/chat/completions",
    data=json.dumps(body).encode("utf-8"),
    headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
    method="POST",
)
t0 = time.time()
try:
    with urllib.request.urlopen(req, timeout=420) as r:
        out = r.read().decode("utf-8", "replace")
        code = r.status
except urllib.error.HTTPError as e:
    out = e.read().decode("utf-8", "replace")
    code = e.code
except Exception as e:
    out = str(e)
    code = 0
print("HTTP", code, "in %.1fs" % (time.time() - t0))
try:
    j = json.loads(out)
    msg = j["choices"][0]["message"]
    print("content:", msg.get("content") or "")
    if msg.get("tool_calls"):
        print("tool_calls:", json.dumps(msg["tool_calls"], ensure_ascii=False)[:1200])
    print("usage:", j.get("usage"))
except Exception:
    print(out[:2000])
