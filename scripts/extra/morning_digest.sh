#!/data/data/com.termux/files/usr/bin/bash
# Утренняя сводка состояния лаборатории (no-agent cron, ежедневно 09:00).
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:/system/bin:$PATH"
python - <<'PY'
import glob, json, os, subprocess, time, urllib.request

def get(url, timeout=4):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None

home = os.environ.get("HOME", "/data/data/com.termux/files/home")
print("☀️ Astra AI Lab — сводка", time.strftime("%d.%m %H:%M"))
st = get("http://127.0.0.1:9120/status")
if st:
    a = st.get("active") or {}
    mem = round((st.get("mem") or {}).get("MemAvailable", 0) / 1e9, 2)
    name = a.get("name") or a.get("alias") or "?"
    print("• Модель: %s (%s ctx)" % (name, a.get("ctx")))
    print("• Gateway: %s, NPU: %s, свободно RAM: %s ГБ" % (
        st.get("gateway"), "ok" if st.get("npu_health") else "нет", mem))
else:
    print("• Helper 9120 недоступен")
sd = get("http://127.0.0.1:9120/sd/status")
if sd:
    print("• Картинки: %s" % ("модели готовы" if sd.get("ready") else "модели не готовы"))
imgs = len(glob.glob(os.path.join(home, ".hermes", "images", "img_*.png")))
print("• Картинок в галерее: %d" % imgs)
vp = get("http://127.0.0.1:8083/health")
print("• Vision-прокси 8083: %s" % ("ok" if vp and vp.get("proxy") else "не отвечает"))
try:
    code = subprocess.run(
        ["curl", "-s", "-m", "6", "-o", "/dev/null", "-w", "%{http_code}", "https://api.telegram.org/"],
        capture_output=True, text=True, timeout=8,
    ).stdout.strip()
except Exception:
    code = "000"
print("• Telegram API: %s%s" % (code, "" if code == "302" else " — проверь Shadow Link/VPN"))
PY
