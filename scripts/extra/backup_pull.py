# -*- coding: utf-8 -*-
"""Pull Hermes config backups from the tablet to the PC (OneDrive) and verify the latest archive.

Usage:
  python backup_pull.py --dest "C:\\path\\to\\tablet-autobackups"
Env: ADB_PATH (default: adb from PATH), ADB_SERIAL (optional).
Exit code 0 if no device is connected (so Task Scheduler stays quiet) or if pull+verify succeeded.
"""
import argparse
import datetime
import os
import shutil
import subprocess
import sys
import tarfile

_win_adb = r"C:\platform-tools\adb.exe"
ADB = os.environ.get("ADB_PATH") or shutil.which("adb") or (_win_adb if os.path.exists(_win_adb) else "adb")
REMOTE_DIR = "/data/data/com.termux/files/home/.hermes/backups"


def run(args, timeout=30, binary=False):
    r = subprocess.run(args, capture_output=True, timeout=timeout)
    if binary:
        return r.returncode, r.stdout, r.stderr.decode("utf-8", "replace")
    return r.returncode, (r.stdout or b"").decode("utf-8", "replace"), (r.stderr or b"").decode("utf-8", "replace")


def pick_serial():
    env = os.environ.get("ADB_SERIAL")
    if env:
        return env
    rc, out, _ = run([ADB, "devices"], timeout=10)
    for line in out.splitlines():
        if line.endswith("\tdevice"):
            return line.split("\t")[0]
    return ""


def verify_latest(dest):
    files = sorted(
        (os.path.join(dest, f) for f in os.listdir(dest) if f.startswith("hermes-cfg-") and f.endswith(".tar.gz")),
        key=os.path.getmtime,
    )
    if not files:
        print("verify: no archives in", dest)
        return False
    latest = files[-1]
    expected = [".hermes/config.yaml", ".hermes/scripts/npu-helper.py",
                ".hermes/cron/jobs.json", ".hermes/SOUL.md"]
    forbidden = [".hermes/.env", ".hermes/api_server_key.txt", ".hermes/hf_token.txt", ".hermes/dashboard_token.txt"]
    try:
        with tarfile.open(latest, "r:gz") as tf:
            names = set(tf.getnames())
            total = sum(m.size for m in tf.getmembers() if m.isfile())
        norm = {n[2:] if n.startswith("./") else n for n in names}
        missing = [e for e in expected if e not in norm and not any(n.endswith("/" + e) for n in norm)]
        leaked = [e for e in forbidden if e in norm or any(n.endswith("/" + e) for n in norm)]
        ok = (not missing) and (not leaked)
        if leaked:
            print("verify:", os.path.basename(latest), "SECRETS FOUND:", ",".join(leaked))
        else:
            print("verify:", os.path.basename(latest), "members=%d bytes=%d" % (len(names), total), "OK" if ok else "MISSING=" + ",".join(missing))
        return ok
    except Exception as e:
        print("verify: FAILED", type(e).__name__, str(e)[:200])
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", required=True)
    ap.add_argument("--limit", type=int, default=10)
    args = ap.parse_args()
    os.makedirs(args.dest, exist_ok=True)
    serial = pick_serial()
    if not serial:
        print("no adb device connected; skip")
        return 0
    base = [ADB, "-s", serial]
    rc, out, err = run(base + ["shell", "run-as", "com.termux", "ls", "-1", REMOTE_DIR], timeout=15)
    if rc != 0:
        print("cannot list backups on tablet:", (err or out).strip()[:200])
        return 0
    names = [n.strip() for n in out.splitlines() if n.strip().startswith("hermes-cfg-") and n.strip().endswith(".tar.gz")]
    names = sorted(names)[-args.limit:]
    pulled = 0
    for n in names:
        dst = os.path.join(args.dest, n)
        rc, data, err = run(base + ["exec-out", "run-as", "com.termux", "cat", REMOTE_DIR + "/" + n], timeout=120, binary=True)
        if rc != 0 or not data.startswith(b"\x1f\x8b"):
            print("pull failed:", n, (err or "")[:120])
            continue
        if os.path.exists(dst) and os.path.getsize(dst) == len(data):
            continue
        tmp = dst + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, dst)
        pulled += 1
        print("pulled:", n, len(data), "bytes")
    print("done %s: archives=%d new=%d" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), len(names), pulled))
    ok = verify_latest(args.dest)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
