# -*- coding: utf-8 -*-
"""Страховка от boot-loop при рискованной смене модели на NPU (запускается с ПК).

Если планшет внезапно пропадает из ADB (завис/перезагрузился) и затем снова
появляется, скрипт возвращает безопасный конфиг NPU-сервера
(/data/local/tmp/safe.conf -> /data/local/tmp/npu-active.conf).

Пример:
  python bootloop_guard.py --safe-conf safe_npu_active.conf --safe-mark Qwen3-30B-A3B-Instruct-2507
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

ADB = os.environ.get("ADB_PATH") or shutil.which("adb") or "adb"


def run_adb(args, serial="", timeout=12):
    cmd = [ADB] + (["-s", serial] if serial else []) + args
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return (r.stdout or b"").decode("utf-8", "replace"), (r.stderr or b"").decode("utf-8", "replace")
    except Exception as e:
        return "", str(e)


def pick_serial():
    env = os.environ.get("ADB_SERIAL")
    if env:
        return env
    out, _ = run_adb(["devices"], timeout=8)
    devs = [l.split("\t")[0] for l in out.splitlines() if l.endswith("\tdevice")]
    if devs:
        return devs[0]
    return ""


def online(serial):
    out, _ = run_adb(["devices"], timeout=8)
    if serial:
        return ("%s\tdevice" % serial) in out
    return "\tdevice" in out


def restore_safe(serial, safe_conf, safe_mark, attempts=120):
    out, _ = run_adb(["push", safe_conf, "/data/local/tmp/safe.conf"], serial, timeout=20)
    for i in range(attempts):
        out, _ = run_adb(
            ["shell", "su -c 'cp /data/local/tmp/safe.conf /data/local/tmp/npu-active.conf; "
                       "chmod 644 /data/local/tmp/npu-active.conf; cat /data/local/tmp/npu-active.conf'"],
            serial, timeout=15,
        )
        if safe_mark in out:
            print("GUARD: safe config restored (attempt %d)" % i, flush=True)
            return True
        time.sleep(1)
    print("GUARD: restore failed", flush=True)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--safe-conf", required=True, help="локальный файл безопасного npu-active.conf")
    ap.add_argument("--safe-mark", required=True, help="строка-маркер, которая должна быть в конфиге")
    ap.add_argument("--minutes", type=int, default=60, help="сколько минут следить (по умолчанию 60)")
    ap.add_argument("--serial", default="")
    args = ap.parse_args()

    serial = args.serial or pick_serial()
    was = online(serial)
    print("guard started, online=%s serial=%s" % (was, serial or "auto"), flush=True)
    t_start = time.time()
    while time.time() - t_start < args.minutes * 60:
        time.sleep(2)
        on = online(serial)
        if was and not on:
            print("GUARD: device disconnected (crash/reboot detected) - waiting for ADB...", flush=True)
            t0 = time.time()
            while time.time() - t0 < 240 and not online(serial):
                time.sleep(2)
            if online(serial):
                ok = restore_safe(serial, args.safe_conf, args.safe_mark)
                print("GUARD: DONE restore=%s" % ok, flush=True)
                sys.exit(0)
        was = on
    print("guard timeout", flush=True)


if __name__ == "__main__":
    main()
