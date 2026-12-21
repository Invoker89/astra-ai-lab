#!/data/data/com.termux/files/usr/bin/bash
# Утренняя сводка состояния лаборатории (no-agent cron, ежедневно 09:00).
# Погода: опционально — укажите город в ~/.hermes/digest_city.txt (например: Москва).
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:/system/bin:$PATH"
python - <<'PY'
import glob, json, os, subprocess, time, urllib.request, urllib.parse

def get(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None

def curl_code(url, timeout=6, retries=0):
    cmd = ["curl", "-s", "-m", str(timeout)]
    if retries:
        cmd += ["--retry", str(retries), "--retry-delay", "2"]
    cmd += ["-o", "/dev/null", "-w", "%{http_code}", url]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + retries * 4 + 4).stdout.strip()
    except Exception:
        return "000"

home = os.environ.get("HOME", "/data/data/com.termux/files/home")
hermes = os.path.join(home, ".hermes")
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
imgs = len(glob.glob(os.path.join(hermes, "images", "img_*.png")))
print("• Картинок в галерее: %d" % imgs)
vp = get("http://127.0.0.1:8083/health")
print("• Vision-прокси 8083: %s" % ("ok" if vp and vp.get("proxy") else "не отвечает"))
code = curl_code("https://api.telegram.org/", timeout=10, retries=2)
print("• Telegram API: %s%s" % (code, "" if code == "302" else " — проверь Shadow Link/VPN"))
tun = False
try:
    r = subprocess.run(["su", "-c", "ip -o addr show tun0 2>/dev/null"], capture_output=True, text=True, timeout=6)
    tun = "tun0" in (r.stdout or "")
except Exception:
    pass
print("• VPN tun0: %s" % ("ok" if tun else "нет"))
# Батарея и заряд (root: dumpsys battery; Termux без root не читает /sys/class/power_supply)
bat = {}
try:
    _r = subprocess.run(["su", "-c", "dumpsys battery"], capture_output=True, text=True, timeout=8)
    for line in (_r.stdout or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            bat[k.strip().lower()] = v.strip()
except Exception:
    pass
def _num(d, k):
    try:
        return float(str(d.get(k, "")).strip())
    except Exception:
        return None
level = _num(bat, "level")
temp_raw = _num(bat, "temperature")
st_code = _num(bat, "status")
_status_map = {1: "unknown", 2: "charging", 3: "discharging", 4: "not charging", 5: "full"}
if level is not None:
    t_s = ("%.1f °C" % (temp_raw / 10.0)) if temp_raw is not None and temp_raw > -100 else "?"
    st_s = _status_map.get(int(st_code), "?") if st_code is not None else "?"
    print("• Батарея: %d%% (%s), %s; зарядка: %s" % (int(level), st_s, t_s, "да" if st_code in (2, 5) else "нет"))
else:
    print("• Батарея: данные недоступны (su/dumpsys battery)")
# Режим охлаждения (cn.nubia.fan: 0 быстрое, 1 сбалансированное)
try:
    _r = subprocess.run(["su", "-c", "settings get system fan_state_of_mode"], capture_output=True, text=True, timeout=5)
    fm = (_r.stdout or "").strip()
    if fm in ("0", "1"):
        print("• Охлаждение: %s" % ("«Быстрое охлаждение»" if fm == "0" else "«Сбалансированное рассеяние тепла»"))
except Exception:
    pass
# Курс валют (open.er-api.com, RUB)
er = get("https://open.er-api.com/v6/latest/USD", timeout=6)
try:
    rates = er["rates"]
    print("• Курс: USD %.2f ₽ · EUR %.2f ₽" % (rates.get("RUB", 0), rates.get("RUB", 0) / rates.get("EUR", 1)))
except Exception:
    pass
# Погода (опционально, если задан город в ~/.hermes/digest_city.txt)
city_file = os.path.join(hermes, "digest_city.txt")
city = ""
try:
    city = open(city_file, encoding="utf-8").read().strip()
except Exception:
    pass
if city:
    try:
        geo = get("https://geocoding-api.open-meteo.com/v1/search?name=" + urllib.parse.quote(city) + "&count=1&language=ru&format=json", timeout=6)
        loc = (geo or {}).get("results", [None])[0]
        if loc:
            wx = get("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,weather_code&timezone=auto" % (loc["latitude"], loc["longitude"]), timeout=6)
            cur = (wx or {}).get("current") or {}
            if cur:
                codes = {0: "ясно", 1: "малооблачно", 2: "облачно", 3: "пасмурно", 45: "туман", 48: "туман", 51: "морось", 53: "морось", 55: "морось", 61: "дождь", 63: "дождь", 65: "дождь", 71: "снег", 73: "снег", 75: "снег", 80: "ливень", 81: "ливень", 82: "ливень", 95: "гроза", 96: "гроза", 99: "гроза"}
                print("• Погода %s: %s°, %s" % (loc.get("name", city), cur.get("temperature_2m"), codes.get(int(cur.get("weather_code") or 0), "")))
    except Exception:
        pass
# Бэкапы: свежесть последнего архива
archs = sorted(glob.glob(os.path.join(hermes, "backups", "hermes-cfg-*.tar.gz")), key=os.path.getmtime)
if archs:
    latest = archs[-1]
    age_h = (time.time() - os.path.getmtime(latest)) / 3600.0
    ts = time.strftime("%d.%m %H:%M", time.localtime(os.path.getmtime(latest)))
    if age_h >= 26:
        print("• Бэкап: %s (%s, %.0f ч назад) — ⚠️ старше 26 ч, проверь daily-backup!" % (os.path.basename(latest), ts, age_h))
    else:
        print("• Бэкап: %s (%s, %.0f ч назад) — ok" % (os.path.basename(latest), ts, age_h))
else:
    print("• Бэкап: архивов нет — проверь daily-backup!")
PY
