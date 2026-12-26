# -*- coding: utf-8 -*-
import os, subprocess, time, urllib.request, urllib.error

HOME = "/data/data/com.termux/files/home"
PREFIX = "/data/data/com.termux/files/usr"
HERMES = PREFIX + "/bin/hermes"
LOG_DIR = HOME + "/.hermes/logs"

ENV = dict(os.environ)
ENV.update({
    "HOME": HOME,
    "PREFIX": PREFIX,
    "TMPDIR": PREFIX + "/tmp",
    "PATH": PREFIX + "/bin:" + PREFIX + "/bin/applets:" + os.environ.get("PATH", ""),
    # Терминал Hermes: кап foreground-таймаута (по умолчанию 600 с); >600 с превращает команду в
    # background-процесс. Модель любит timeout=2000 — поднимаем кап, чтобы обычные команды
    # оставались foreground (SOUL всё равно просит timeout не указывать).
    "TERMINAL_MAX_FOREGROUND_TIMEOUT": "2400",
})


def gateway_status():
    try:
        key = ""
        try:
            key = open(HOME + "/.hermes/api_server_key.txt").read().strip()
            if key.startswith("KEY="):
                key = key[4:].strip()
        except Exception:
            pass
        req = urllib.request.Request("http://127.0.0.1:8642/v1/models",
                                     headers={"Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=2.5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


pk = PREFIX + "/bin/pkill"
if not os.path.exists(pk):
    pk = "pkill"
try:
    subprocess.run([pk, "-f", "gateway run"], capture_output=True, timeout=10, env=ENV)
except Exception as e:
    print("pkill err", e)

t0 = time.time()
while time.time() - t0 < 60:
    st = gateway_status()
    if st != 200:
        break
    time.sleep(1.0)
time.sleep(1.0)
print("old gateway stopped in %.1fs (status=%s)" % (time.time() - t0, gateway_status()), flush=True)

os.makedirs(LOG_DIR, exist_ok=True)
with open(LOG_DIR + "/gateway.log", "ab") as logf:
    p = subprocess.Popen([HERMES, "gateway", "run"], stdin=subprocess.DEVNULL, stdout=logf,
                         stderr=subprocess.STDOUT, start_new_session=True, env=ENV, cwd=HOME)
print("new gateway pid", p.pid, flush=True)

t1 = time.time()
gw = 0
while time.time() - t1 < 90:
    gw = gateway_status()
    if gw == 200:
        break
    time.sleep(1.5)
print("gateway health after %.1fs: %s" % (time.time() - t1, gw), flush=True)
