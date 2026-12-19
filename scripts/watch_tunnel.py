# -*- coding: utf-8 -*-
"""Фоновый монитор туннеля и шлюза Hermes (запускается на ПК).

Каждые 25 секунд опрашивает npu-helper (/status на ПК через adb forward),
проверяет tun0 на планшете и логирует изменения. При падении gateway/tunnel
снимает копию диагностического лога Shadow Link (nova_diagnostic_log.txt).

Настройка через переменные окружения:
  ADB_PATH            путь к adb (по умолчанию берётся из PATH)
  ADB_SERIAL          серийный номер/адрес устройства (иначе первый online)
  HELPER_STATUS_URL   по умолчанию http://127.0.0.1:19120/status (adb forward tcp:19120 tcp:9120)
  SHADOW_LINK_DIAG    путь к диагностическому логу на устройстве
  WATCH_LOG           путь к локальному логу (по умолчанию рядом со скриптом)
  WATCH_HOURS         сколько часов следить (по умолчанию 4; 0 = бесконечно)
"""
import datetime
import json
import os
import shutil
import subprocess
import time
import urllib.request

ADB = os.environ.get("ADB_PATH") or shutil.which("adb") or "adb"
HELPER = os.environ.get("HELPER_STATUS_URL", "http://127.0.0.1:19120/status")
DIAG_REMOTE = os.environ.get(
    "SHADOW_LINK_DIAG",
    "/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt",
)
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("WATCH_LOG", os.path.join(HERE, "tunnel_watch.log"))
HOURS = float(os.environ.get("WATCH_HOURS", "4"))


def log(msg: str) -> None:
    line = "[%s] %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(OUT, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def pick_serial() -> str:
    env = os.environ.get("ADB_SERIAL")
    if env:
        return env
    try:
        out = subprocess.run([ADB, "devices"], capture_output=True, timeout=8).stdout.decode("utf-8", "replace")
        devs = [l.split("\t")[0] for l in out.splitlines() if l.endswith("\tdevice")]
        if devs:
            return devs[0]
    except Exception:
        pass
    return ""


SERIAL = pick_serial()


def adb(args, timeout=12):
    cmd = [ADB] + (["-s", SERIAL] if SERIAL else []) + args
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def helper_status():
    try:
        with urllib.request.urlopen(HELPER, timeout=6) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"_err": str(e)[:120]}


def dev_tun_gw():
    try:
        r = adb(["shell", "ip -o addr show tun0 2>/dev/null; echo GWCHECK; dumpsys connectivity | grep -m1 -o VALIDATED"], timeout=10)
        out = (r.stdout or b"").decode("utf-8", "replace")
        return {"tun": "tun0" in out, "raw": out.strip()[:200]}
    except Exception as e:
        return {"tun": False, "err": str(e)[:120]}


def pull_diag():
    try:
        dst = os.path.join(HERE, "nova_diag_%s.txt" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        b64 = __import__("base64").b64encode(("cat " + DIAG_REMOTE).encode()).decode()
        subprocess.run(
            [ADB] + (["-s", SERIAL] if SERIAL else []) + ["shell", "su -c 'echo %s | base64 -d | sh'" % b64],
            capture_output=True, timeout=15,
        )
        # Надёжнее: читаем через su прямо в файл на ПК
        with open(dst, "wb") as f:
            subprocess.run(
                [ADB] + (["-s", SERIAL] if SERIAL else []) + ["exec-out", "su", "-c", "cat " + DIAG_REMOTE],
                stdout=f, stderr=subprocess.DEVNULL, timeout=20,
            )
        if os.path.getsize(dst) > 0:
            log("diagnostic snapshot saved: " + dst)
        else:
            os.remove(dst)
            log("diagnostic log is empty or unavailable")
    except Exception as e:
        log("diag pull err " + str(e)[:120])


def main():
    log("monitor started (serial=%s)" % (SERIAL or "auto"))
    last = None
    last_tun = None
    t0 = time.time()
    while HOURS <= 0 or time.time() - t0 < HOURS * 3600:
        s = helper_status()
        if "_err" in s:
            key = ("helper_err", s["_err"][:60])
            if key != last:
                log("helper unreachable: " + s["_err"][:100])
                last = key
            time.sleep(15)
            continue
        a = s.get("active") or {}
        j = s.get("job") or {}
        gw = s.get("gateway")
        npu = s.get("npu_health")
        alias = a.get("alias")
        stage = j.get("stage")
        mem = round((s.get("mem") or {}).get("MemAvailable", 0) / 1e9, 2)
        tun = dev_tun_gw()
        key = (gw, npu, alias, stage, tun.get("tun"))
        if key != last:
            log("state gw=%s npu=%s active=%s job=%s tun=%s mem=%.2fGB" % (gw, npu, alias, stage, tun.get("tun"), mem))
            last = key
        if gw != 200 or not tun.get("tun"):
            if last_tun != (gw, tun.get("tun")):
                pull_diag()
                last_tun = (gw, tun.get("tun"))
        else:
            last_tun = None
        time.sleep(25)


if __name__ == "__main__":
    main()
