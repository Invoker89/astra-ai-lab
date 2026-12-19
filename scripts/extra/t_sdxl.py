# -*- coding: utf-8 -*-
import json, sys, time, urllib.error, urllib.request

B = "http://127.0.0.1:19120"


def req(path, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(B + path, data=data, method="POST" if data is not None else "GET",
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return f.status, json.loads(f.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, e.read().decode()[:300]


w = int(sys.argv[1]) if len(sys.argv) > 1 else 512
h = int(sys.argv[2]) if len(sys.argv) > 2 else 768
prompt = sys.argv[3] if len(sys.argv) > 3 else "portrait of a wise old owl wearing tiny round glasses, soft studio light, detailed feathers"
model = sys.argv[4] if len(sys.argv) > 4 else "sdxl"

st, j = req("/sd/generate", {"prompt": prompt, "width": w, "height": h, "steps": 4, "seed": -1, "model": model})
print("start:", st, (j.get("job") or {}).get("stage"), (j.get("error") or "")[:200], flush=True)
if st not in (200, 202):
    sys.exit(1)
t0 = time.time()
last = None
while time.time() - t0 < 420:
    time.sleep(2)
    st, s = req("/sd/status")
    job = s.get("job") or {}
    line = "%s %s%% %s" % (job.get("stage"), job.get("percent"), job.get("message"))
    if line != last:
        print("  +%ds %s" % (int(time.time() - t0), line), flush=True)
        last = line
    if job.get("stage") in ("done", "error"):
        print("result:", job.get("file"), "seconds:", job.get("seconds"), "model:", job.get("model"),
              "npu_restarted:", job.get("npu_restarted"), "err:", (job.get("error") or "")[:200])
        print("images:", [(i.get("name"), i.get("size_bytes")) for i in (s.get("images") or [])][:4])
        break
else:
    print("TIMEOUT")
