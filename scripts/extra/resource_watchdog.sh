#!/data/data/com.termux/files/usr/bin/bash
# Resource watchdog (no-agent cron, every 5 min): battery temperature/charge,
# skin/SoC thermal zones, free RAM/swap and active model. Silent when normal;
# sends a Telegram alert when thresholds are exceeded (with cooldown), and a
# short recovery notice when values return to normal.
# Thresholds can be overridden via env for manual testing:
#   RES_TEMP_WARN=40.0 RES_SKIN_WARN=40.0 RES_SOC_WARN=75.0 RES_MEM_WARN_MB=400
#   RES_BATTERY_LOW=15 RES_COOLDOWN=3600 RES_STATE_FILE=...
#   RES_FAN_LAUNCH=1 (switch cooling fan app to "Быстрое охлаждение" on high temp)
#   RES_FAN_RESTORE=1 (default on: return to "Сбалансированное рассеяние тепла" on recovery; 0 disables)
# Manual fan test: RES_FAN_TEST=fast|balanced bash resource_watchdog.sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:/system/bin:$PATH"
python - <<'PY'
import glob, json, os, re, subprocess, time, urllib.request
import xml.etree.ElementTree as ET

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
FAN_LAUNCH = str(os.environ.get("RES_FAN_LAUNCH", "1")).strip().lower() not in ("0", "false", "no", "off")
FAN_RESTORE = str(os.environ.get("RES_FAN_RESTORE", "1")).strip().lower() not in ("0", "false", "no", "off")
FAST_TITLES = {"Быстрое охлаждение", "Fast cooling"}
BALANCED_TITLES = {"Сбалансированное рассеяние тепла", "Balanced heat dissipation"}

def sh(cmd, timeout=8):
    try:
        r = subprocess.run(["su", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return ""

def _fan_set(titles):
    """Open cn.nubia.fan FanModeChooseActivity and select the row with one of titles."""
    try:
        sh("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard; am start -a cn.nubia.fan.action.FAN_MODE_CHOOSE_ACTIVITY", timeout=10)
        time.sleep(2.0)
        def dump():
            x = sh("uiautomator dump /data/local/tmp/ui_fan_wd.xml >/dev/null 2>&1; cat /data/local/tmp/ui_fan_wd.xml", timeout=12)
            a, b = x.find("<"), x.rfind(">")
            return ET.fromstring(x[a:b+1]) if a >= 0 and b > a else None
        def find_row(root):
            parents = {c: p for p in root.iter() for c in p}
            for n in root.iter("node"):
                if (n.attrib.get("text") or "").strip() in titles:
                    r = n
                    while r is not None and r.attrib.get("clickable") != "true":
                        r = parents.get(r)
                    if r is not None:
                        return r
                    p = parents.get(n)
                    return p if p is not None else n
            return None
        root = dump()
        if root is None:
            sh("input keyevent KEYCODE_HOME")
            return "ui_dump_failed"
        row = find_row(root)
        if row is None:
            sh("input keyevent KEYCODE_HOME")
            return "ui_not_found"
        if any(c.attrib.get("checked") == "true" for c in row.iter("node")):
            sh("input keyevent KEYCODE_HOME")
            return "already"
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", row.attrib.get("bounds", ""))
        if not m:
            sh("input keyevent KEYCODE_HOME")
            return "no_bounds"
        x1, y1, x2, y2 = map(int, m.groups())
        sh("input tap %d %d" % ((x1 + x2) // 2, (y1 + y2) // 2))
        time.sleep(1.5)
        root2 = dump()
        ok = False
        if root2 is not None:
            row2 = find_row(root2)
            ok = row2 is not None and any(c.attrib.get("checked") == "true" for c in row2.iter("node"))
        sh("input keyevent KEYCODE_HOME")
        return "ok" if ok else "tap_unverified"
    except Exception as exc:
        try:
            sh("input keyevent KEYCODE_HOME")
        except Exception:
            pass
        return "error:%s" % type(exc).__name__

_fan_test = os.environ.get("RES_FAN_TEST", "").strip().lower()
if _fan_test in ("fast", "balanced"):
    res = _fan_set(FAST_TITLES if _fan_test == "fast" else BALANCED_TITLES)
    print("fan_mode %s: %s" % (_fan_test, res))
    raise SystemExit(0)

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
temp_hot = False
if bat_temp is not None and bat_temp >= TEMP_WARN:
    reasons.append("батарея %.1f°C ≥ %.1f°C" % (bat_temp, TEMP_WARN)); temp_hot = True
if skin is not None and skin >= SKIN_WARN:
    reasons.append("корпус %.1f°C ≥ %.1f°C" % (skin, SKIN_WARN)); temp_hot = True
if soc_max is not None and soc_max >= SOC_WARN:
    reasons.append("SoC %.1f°C (%s) ≥ %.1f°C" % (soc_max, soc_zone, SOC_WARN)); temp_hot = True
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

def save_state(d):
    try:
        json.dump(d, open(state_path, "w", encoding="utf-8"))
    except Exception:
        pass

# --- cooling fan mode: independent of alert cooldown, so hot SoC is cooled immediately
fan_fast = bool(state.get("fan_fast"))
fan_line = ""
fan_changed = False
if temp_hot and FAN_LAUNCH and not fan_fast:
    res = _fan_set(FAST_TITLES)
    if res in ("ok", "already"):
        fan_fast = True
        fan_changed = True
        fan_line = "• Охлаждение: " + (
            "включён режим «Быстрое охлаждение» в приложении вентилятора" if res == "ok"
            else "режим «Быстрое охлаждение» уже включён")
    else:
        fan_line = "• Охлаждение: не удалось переключить режим (%s)" % res
elif (not temp_hot) and fan_fast and FAN_RESTORE:
    res = _fan_set(BALANCED_TITLES)
    if res in ("ok", "already"):
        fan_fast = False
        fan_changed = True
        fan_line = "• Охлаждение: возвращён сбалансированный режим (%s)" % res
    else:
        fan_line = "• Охлаждение: не удалось вернуть сбалансированный режим (%s)" % res

temp_reasons = [r for r in reasons if "°C" in r]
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
        if fan_line:
            print(fan_line)
        print("Рекомендация: дать планшету остыть, снизить нагрузку или сменить модель на более лёгкую; следить за зарядкой.")
        state.update({"last_alert": now, "active": True, "fan_fast": fan_fast})
        save_state(state)
    elif fan_changed and temp_reasons:
        # alert cooldown is active, but temperature just triggered a fan-mode change: report it once
        print("🌡️ Astra Lab: температура — %s" % time.strftime("%H:%M"))
        print("• Причина: " + "; ".join(temp_reasons))
        print(fan_line)
        state.update({"active": True, "fan_fast": fan_fast})
        save_state(state)
else:
    if state.get("active"):
        print("✅ Astra Lab: ресурсы в норме — %s" % time.strftime("%H:%M"))
        print("• Батарея: %s%% (%s), %s°C; корпус %s°C, max SoC %s°C" % (
            "%d" % level if level is not None else "?", bat_status, fmt(bat_temp), fmt(skin), fmt(soc_max)))
        print("• RAM: свободно %s МБ, swap свободно %s МБ; модель: %s" % (
            mem_avail_mb if mem_avail_mb is not None else "?", swap_free_mb if swap_free_mb is not None else "?", model_name))
        if fan_line:
            print(fan_line)
        try:
            os.remove(state_path)
        except Exception:
            pass
    elif fan_changed:
        print("✅ Astra Lab: температура в норме — %s" % time.strftime("%H:%M"))
        print("• Батарея: %s%% (%s), %s°C; корпус %s°C, max SoC %s°C; RAM свободно %s МБ" % (
            "%d" % level if level is not None else "?", bat_status, fmt(bat_temp), fmt(skin), fmt(soc_max),
            mem_avail_mb if mem_avail_mb is not None else "?"))
        print(fan_line)
        state.update({"fan_fast": False})
        save_state(state)
PY
