#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Astra AI Lab healthcheck (stdlib only).

Modes:
  python healthcheck.py              # run on the tablet in Termux (or via adb shell)
  python healthcheck.py --pc         # run on a Windows/Linux PC after `adb forward`
  python healthcheck.py --pc --serial <YOUR_DEVICE_SERIAL>

Tablet mode checks: helper 9120 (/status), /sd/status, vision-proxy 8083 (/health),
Telegram API reachability (expects 302), tun0, latest backup archive age.
PC mode checks forwarded ports 19120/18083/18642 and (if adb is available) tun0
and Telegram API from the device via `adb shell`.

Exit code: 0 if every required check passed, 1 otherwise. `[WARN]` does not fail.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

IS_WIN = os.name == "nt"
WIN_ADB = r"C:\platform-tools\adb.exe"

results = []


def report(level, name, detail):
    results.append((level, name, detail))
    print("[%s] %-22s %s" % (level, name, detail))


def http_json(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"__error__": "%s: %s" % (type(e).__name__, str(e)[:80])}


def telegram_status(timeout=8):
    """HTTPS status of https://api.telegram.org/ without following redirects."""
    import http.client
    conn = None
    try:
        conn = http.client.HTTPSConnection("api.telegram.org", timeout=timeout)
        conn.request("GET", "/")
        return conn.getresponse().status
    except Exception:
        return 0
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def run(cmd, timeout=12):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return "%s: %s" % (type(e).__name__, e)


def find_adb():
    return os.environ.get("ADB_PATH") or shutil.which("adb") or (WIN_ADB if os.path.exists(WIN_ADB) else "adb")


def check_ports(helper, vision, api_scheme_host):
    base_helper = helper.rsplit("/status", 1)[0]

    st = http_json(helper)
    if "__error__" in st:
        report("FAIL", "helper 9120", st["__error__"])
    else:
        active = st.get("active") or {}
        name = active.get("name") or active.get("alias") or "?"
        ok = bool(st.get("ok")) and st.get("gateway") == 200 and bool(st.get("npu_health"))
        mem = (st.get("mem") or {}).get("MemAvailable")
        mem_s = ("%.2f GB" % (mem / 1e9)) if isinstance(mem, (int, float)) else "?"
        detail = "ok=%s gateway=%s npu=%s active=%s ctx=%s freeRAM=%s" % (
            st.get("ok"), st.get("gateway"), st.get("npu_health"), name, active.get("ctx"), mem_s)
        report("OK" if ok else "FAIL", "helper/NPU/gateway", detail)

    sd = http_json(base_helper + "/sd/status")
    if "__error__" in sd:
        report("FAIL", "image models", sd["__error__"])
    else:
        ready = bool(sd.get("ready"))
        models = sd.get("models") or []
        if isinstance(models, dict):
            models = list(models.values())
        ready_n = sum(1 for m in models if isinstance(m, dict) and m.get("ready"))
        report("OK" if ready else "FAIL", "image models", "ready=%s (%d/%d)" % (ready, ready_n, len(models)))

    vp = http_json(vision, timeout=4)
    if "__error__" in vp:
        report("FAIL", "vision-proxy", vp["__error__"])
    else:
        is_proxy = bool(vp.get("proxy")) or "models" in vp or "data" in vp
        report("OK" if is_proxy else "FAIL", "vision-proxy", "response=%s" % json.dumps(vp, ensure_ascii=False)[:80])

    try:
        import urllib.error
        try:
            with urllib.request.urlopen(api_scheme_host + "/health", timeout=5) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        report("OK", "hermes API 8642", "HTTP %s" % code)
    except Exception as e:
        report("FAIL", "hermes API 8642", "%s: %s" % (type(e).__name__, str(e)[:80]))


def tablet_mode():
    check_ports("http://127.0.0.1:9120/status", "http://127.0.0.1:8083/health", "http://127.0.0.1:8642")

    code = telegram_status()
    if code == 302:
        report("OK", "Telegram API", "302 (VPN route works)")
    else:
        report("FAIL", "Telegram API", "%s (check Shadow Link/VPN)" % (code or "no response"))

    out = run(["su", "-c", "ip -o addr show tun0 2>/dev/null"])
    if "tun0" in out:
        report("OK", "VPN tun0", "up")
    else:
        report("FAIL", "VPN tun0", "missing")

    home = os.environ.get("HOME", "/data/data/com.termux/files/home")
    hermes = os.path.join(home, ".hermes")
    archs = sorted(glob.glob(os.path.join(hermes, "backups", "hermes-cfg-*.tar.gz")), key=os.path.getmtime)
    if not archs:
        report("FAIL", "backup archive", "none found in ~/.hermes/backups")
    else:
        latest = archs[-1]
        age_h = (time.time() - os.path.getmtime(latest)) / 3600.0
        detail = "%s (%.1f h old, %.2f MB)" % (os.path.basename(latest), age_h, os.path.getsize(latest) / 1e6)
        report("OK" if age_h < 26 else "FAIL", "backup archive", detail)

    jobs = os.path.join(hermes, "cron", "jobs.json")
    if os.path.exists(jobs):
        try:
            data = json.load(open(jobs, encoding="utf-8"))
            names = [j.get("name") for j in (data.get("jobs") or []) if isinstance(j, dict)]
            report("OK" if names else "WARN", "cron jobs", ", ".join(str(n) for n in names) or "none")
        except Exception as e:
            report("WARN", "cron jobs", "cannot parse jobs.json: %s" % e)
    else:
        report("WARN", "cron jobs", "jobs.json not found")


def pc_mode(serial):
    check_ports("http://127.0.0.1:19120/status", "http://127.0.0.1:18083/health", "http://127.0.0.1:18642")
    adb = find_adb()
    if not shutil.which(adb) and not os.path.exists(adb):
        report("WARN", "adb checks", "adb not found — tun0/Telegram API skipped")
        return
    base = [adb] + (["-s", serial] if serial else [])
    devs = run(base + ["devices"], timeout=10)
    online = [ln.split("\t")[0] for ln in devs.splitlines()[1:] if "\tdevice" in ln]
    if not online:
        report("WARN", "adb checks", "no device online — tun0/Telegram API skipped")
        return
    tun = run(base + ["shell", "ip -o addr show tun0 2>/dev/null || true"])
    if "tun0" in tun:
        report("OK", "VPN tun0 (device)", "up")
    else:
        report("FAIL", "VPN tun0 (device)", "missing")
    tg = run(base + ["shell", "curl -s -m 10 -o /dev/null -w '%{http_code}' https://api.telegram.org/ || true"])
    tg = tg.strip().splitlines()[-1].strip() if tg.strip() else "000"
    report("OK" if tg == "302" else "FAIL", "Telegram API (device)", tg + ("" if tg == "302" else " (expected 302)"))


def main():
    ap = argparse.ArgumentParser(description="Astra AI Lab healthcheck")
    ap.add_argument("--pc", action="store_true", help="run on PC using adb-forwarded ports")
    ap.add_argument("--serial", default=os.environ.get("ADB_SERIAL", ""), help="adb serial (PC mode)")
    args = ap.parse_args()
    print("Astra AI Lab healthcheck — %s — %s" % ("PC" if args.pc else "tablet", time.strftime("%Y-%m-%d %H:%M:%S")))
    if args.pc:
        pc_mode(args.serial)
    else:
        tablet_mode()
    fails = [r for r in results if r[0] == "FAIL"]
    print("Result: %d OK, %d WARN, %d FAIL" % (
        sum(1 for r in results if r[0] == "OK"),
        sum(1 for r in results if r[0] == "WARN"),
        len(fails)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
