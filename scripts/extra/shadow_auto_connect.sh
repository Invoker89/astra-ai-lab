#!/data/data/com.termux/files/usr/bin/bash
# Ensure Shadow Link Link NET VPN is connected after boot (Termux autostart, uses su).
export HOME=/data/data/com.termux/files/home PREFIX=/data/data/com.termux/files/usr PATH=/data/data/com.termux/files/usr/bin:/system/bin
su -c 'ip -o addr show tun0 2>/dev/null | grep -q tun0' && { echo "tun0 already up"; exit 0; }
su -c 'am start -n io.github.ewenloy.byedpixtg/com.shadow.linknet.MainActivity' >/dev/null 2>&1
sleep 5
python - <<'PY'
import re, subprocess, time

def sh(cmd):
    return subprocess.run(['su', '-c', cmd], capture_output=True, text=True, timeout=20).stdout

def tun_up():
    return bool(sh('ip -o addr show tun0 2>/dev/null | head -1').strip())

def tap_connect():
    sh('uiautomator dump /data/local/tmp/ui_link.xml >/dev/null 2>&1')
    xml = sh('cat /data/local/tmp/ui_link.xml')
    for s in re.findall(r'<node[^>]*>', xml):
        rid = re.search(r'resource-id="([^"]*)"', s)
        txt = re.search(r'text="([^"]*)"', s)
        b = re.search(r'bounds="([^"]*)"', s)
        t = txt.group(1) if txt else ''
        if rid and rid.group(1).endswith('id/btnConnect') and b and t.strip().upper().startswith(('ПОДКЛЮЧ', 'CONNECT')):
            m = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', b.group(1))
            if m:
                x = (int(m.group(1)) + int(m.group(3))) // 2
                y = (int(m.group(2)) + int(m.group(4))) // 2
                print('tap connect:', x, y, t.strip()[:40])
                sh('input tap %d %d' % (x, y))
                return True
    return False

if not tap_connect():
    print('connect button not found (app state may be stale)')
for _ in range(6):
    if tun_up():
        break
    time.sleep(1)
print('tun0:', tun_up())
for i in range(24):
    if not tun_up():
        break
    code = sh("curl -sS -m 6 -o /dev/null -w '%{http_code}' https://api.telegram.org/").strip()
    if code.startswith('302'):
        print('telegram API via tunnel: 302 after %ds' % (i + 1))
        break
    time.sleep(2)
else:
    print('tunnel is up but Telegram API did not answer 302 yet')
sh('input keyevent KEYCODE_HOME')
PY
