#!/data/data/com.termux/files/usr/bin/bash
# Resource watchdog (no-agent cron, every 5 min): battery temperature/charge,
# skin/SoC thermal zones, free RAM/swap and active model. Silent when normal;
# sends a Telegram alert when thresholds are exceeded (with cooldown), and a
# short recovery notice when values return to normal.
# Thresholds can be overridden via env for manual testing:
#   RES_TEMP_WARN=40.0 RES_SKIN_WARN=40.0 RES_SOC_WARN=75.0 RES_MEM_WARN_MB=400
#   RES_BATTERY_LOW=15 RES_COOLDOWN=3600 RES_STATE_FILE=...
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:/system/bin:$PATH"
python - <<'PY'
import glob, json, os, re, subprocess, time, urllib.request

home = os.environ.get("HOME", "/data/data/com.termux/files/home")
hermes = os.path.join(home, ".hermes")
state_path = os.environ.get("RES_STATE_FILE") or os.path.join(hermes, ".resource_watchdog_state")

def envf(name, default):
    try:
        return float(os.environ.get(name, default))
    except Exception:
        return float(default)

TEMP_WARN = envf("RES_TEMP_WARN", 40.0)
SKIN_WARN = envf("RES_SKIN_WARN", 40.0)
SOC_WARN = envf("RES_SOC_WARN", 75.0)
MEM_WARN_MB = envf("RES_MEM_WARN_MB", 400)
BATTERY_LOW = envf("RES_BATTERY_LOW", 15)
COOLDOWN = envf("RES_COOLDOWN", 3600)

def sh(cmd, timeout=8):
    try:
        r = subprocess.run(["su", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return ""

# --- battery via dumpsys (root) ---
bat = {}
out = sh("dumpsys battery")
for line in out.splitlines():
    if ":" in line:
        k, v = line.split(":", 1)
        bat[k.strip().lower()] = v.strip()
def num(d, k):
    try:
        return float(str(d.get(k, "")).strip())
    except Exception:
        return None
level = num(bat, "level")
temp_raw = num(bat, "temperature")
bat_temp = temp_raw / 10.0 if temp_raw is not None and temp_raw > -100 else None
status_code = num(bat, "status")
status_map = {1: "unknown", 2: "charging", 3: "discharging", 4: "not charging", 5: "full"}
bat_status = status_map.get(int(status_code), "?") if status_code is not None else "?"
charging = status_code in (2, 5)

# --- thermal zones ---
skin = None
soc_max = None
soc_zone = None
soc_prefixes = ("cpu", "cpuss", "gpuss", "aoss", "ddr", "nsphvx", "nsphmx", "mdmss", "video")
for zdir in glob.glob("/sys/class/thermal/thermal_zone*"):
    try:
        ztype = open(os.path.join(zdir, "type")).read().strip()
        raw = float(open(os.path.join(zdir, "temp")).read().strip())
    except Exception:
        continue
    if raw <= -40000 or raw == 0:
        continue
    val = raw / 1000.0
    if ztype == "skin-msm-therm":
        skin = val
    if ztype.startswith(soc_prefixes) and (soc_max is None or val > soc_max):
        soc_max = val
        soc_zone = ztype

# --- memory ---
mem_avail_mb = None
swap_free_mb = None
try:
    mi = {}
    for line in open("/proc/meminfo"):
        m = re.match(r"(\w+):\s+(\d+)", line)
        if m:
            mi[m.group(1)] = int(m.group(2))
    mem_avail_mb = round(mi.get("MemAvailable", 0) / 1024.0)
    swap_free_mb = round(mi.get("SwapFree", 0) / 1024.0)
except Exception:
    pass

# --- helper: active model / job ---
model_name = "?"
job_stage = "?"
npu_ok = False
try:
    with urllib.request.urlopen("http://127.0.0.1:9120/status", timeout=4) as r:
        st = json.loads(r.read().decode("utf-8", "replace"))
    a = st.get("active") or {}
    model_name = a.get("name") or a.get("alias") or "?"
    job_stage = str((st.get("job") or {}).get("stage") or "idle")
    npu_ok = bool(st.get("npu_health"))
except Exception:
    pass

def fmt(v):
    return "?" if v is None else "%.1f" % v

reasons = []
if bat_temp is not None and bat_temp >= TEMP_WARN:
    reasons.append("батарея %.1f°C ≥ %.1f°C" % (bat_temp, TEMP_WARN))
if skin is not None and skin >= SKIN_WARN:
    reasons.append("корпус %.1f°C ≥ %.1f°C" % (skin, SKIN_WARN))
if soc_max is not None and soc_max >= SOC_WARN:
    reasons.append("SoC %.1f°C (%s) ≥ %.1f°C" % (soc_max, soc_zone, SOC_WARN))
if mem_avail_mb is not None and mem_avail_mb < MEM_WARN_MB:
    reasons.append("RAM свободно %d МБ < %d МБ" % (mem_avail_mb, MEM_WARN_MB))
if level is not None and level <= BATTERY_LOW and not charging:
    reasons.append("заряд %d%% ≤ %d%% (%s)" % (level, BATTERY_LOW, bat_status))

state = {}
try:
    state = json.load(open(state_path, encoding="utf-8"))
except Exception:
    state = {}
now = time.time()

if reasons:
    last = float(state.get("last_alert") or 0)
    if now - last >= COOLDOWN:
        print("🌡️ Astra Lab: ресурсы под нагрузкой — %s" % time.strftime("%H:%M"))
        print("• Причина: " + "; ".join(reasons))
        print("• Батарея: %s%% (%s), %s°C" % (
            "%d" % level if level is not None else "?", bat_status, fmt(bat_temp)))
        print("• Температуры: корпус %s°C, max SoC %s°C%s" % (
            fmt(skin), fmt(soc_max), (" (%s)" % soc_zone) if soc_zone else ""))
        print("• RAM: свободно %s МБ, swap свободно %s МБ" % (
            mem_avail_mb if mem_avail_mb is not None else "?", swap_free_mb if swap_free_mb is not None else "?"))
        print("• Модель: %s (job=%s, NPU=%s)" % (model_name, job_stage, "ok" if npu_ok else "?"))
        print("Рекомендация: дать планшету остыть, снизить нагрузку или сменить модель на более лёгкую; следить за зарядкой.")
        try:
            json.dump({"last_alert": now, "active": True}, open(state_path, "w", encoding="utf-8"))
        except Exception:
            pass
else:
    if state.get("active"):
        print("✅ Astra Lab: ресурсы в норме — %s" % time.strftime("%H:%M"))
        print("• Батарея: %s%% (%s), %s°C; корпус %s°C, max SoC %s°C" % (
            "%d" % level if level is not None else "?", bat_status, fmt(bat_temp), fmt(skin), fmt(soc_max)))
        print("• RAM: свободно %s МБ, swap свободно %s МБ; модель: %s" % (
            mem_avail_mb if mem_avail_mb is not None else "?", swap_free_mb if swap_free_mb is not None else "?", model_name))
        try:
            os.remove(state_path)
        except Exception:
            pass
PY
