#!/data/data/com.termux/files/usr/bin/bash
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export TMPDIR="$PREFIX/tmp"
export TERMINAL_MAX_FOREGROUND_TIMEOUT=2400
export PATH="$PREFIX/bin:$PREFIX/bin/applets:$PATH"
mkdir -p "$TMPDIR"

mkdir -p "$HOME/.hermes/logs"
LOG="$HOME/.hermes/logs/autostart.log"
exec >> "$LOG" 2>&1
echo "=== autostart $(date) ==="
timeout 8 termux-wake-lock 2>/dev/null

S=127.0.0.1:5555
ok=""
SU=/product/bin/su
[ -x "$SU" ] || SU=$(command -v su 2>/dev/null)

# 0) Root (Magisk su) — основной путь; без root остаётся старый путь через ADB
ROOT=0
if [ -n "$SU" ] && "$SU" -c id 2>/dev/null | grep -q 'uid=0'; then ROOT=1; fi
echo "root: $ROOT ($SU)"

# 1a) Firewall: ADB TCP 5555 нужен helper'у только на loopback (127.0.0.1),
# закрываем входящие подключения к нему из Wi-Fi/других интерфейсов.
if [ "$ROOT" = "1" ]; then
  "$SU" -c '/system/bin/iptables -C INPUT ! -i lo -p tcp --dport 5555 -j DROP 2>/dev/null || /system/bin/iptables -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP; /system/bin/ip6tables -C INPUT ! -i lo -p tcp --dport 5555 -j DROP 2>/dev/null || /system/bin/ip6tables -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP' 2>/dev/null
  echo "firewall 5555: $("$SU" -c '/system/bin/iptables -S INPUT 2>/dev/null | grep -c "dport 5555"' 2>/dev/null) rule(s)"
fi

# 1b) Link NET VPN (Shadow Link) — автоподключение после перезагрузки
# (через UI-кнопку LinkNet: BootReceiver блокируется AutoLaunch на этом устройстве)
if [ "$ROOT" = "1" ] && [ -x "$HOME/.hermes/scripts/shadow_auto_connect.sh" ]; then
  if ! "$SU" -c 'ip -o addr show tun0 2>/dev/null' | grep -q tun0; then
    echo "shadow link: подключаю Link NET..."
    timeout 75 bash "$HOME/.hermes/scripts/shadow_auto_connect.sh"
    echo "tun0: $("$SU" -c 'ip -o addr show tun0 2>/dev/null | head -1' | tr -d '\n' | cut -c1-120)"
  fi
fi

# 1) Fallback: ADB daemon (TCP 5555), нужен только если root недоступен
if [ "$ROOT" != "1" ]; then
  pgrep -f 'adb.*fork-server' >/dev/null || { setsid adb start-server </dev/null >/dev/null 2>&1 & sleep 2; }
  for i in $(seq 1 60); do
    adb connect "$S" >/dev/null 2>&1
    if adb -s "$S" shell "echo ok" 2>/dev/null | grep -q ok; then ok=1; break; fi
    sleep 2
  done
  echo "adb($S): ${ok:-FAIL} (tries=$i)"
fi

# 2) NPU llama-server: под root модель читается прямо из ~/.hermes/models (без копий)
if ! curl -s -m 2 http://127.0.0.1:8080/health 2>/dev/null | grep -q '"ok"'; then
  if [ "$ROOT" = "1" ]; then
    "$SU" -c "sh /data/local/tmp/hex-server-generic.sh" >/dev/null 2>&1 &
  elif [ "$ok" = "1" ]; then
    adb -s "$S" shell "sh /data/local/tmp/hex-server-generic.sh" >/dev/null 2>&1
  fi
  for i in $(seq 1 70); do
    curl -s -m 2 http://127.0.0.1:8080/health 2>/dev/null | grep -q '"ok"' && break
    sleep 2
  done
fi
echo "npu 8080: $(curl -s -m 3 http://127.0.0.1:8080/health 2>/dev/null)"
# 2b) Vision VLM server (CPU, 8083)
if [ -x "$HOME/.hermes/scripts/vision-server.sh" ]; then
  "$HOME/.hermes/scripts/vision-server.sh"
  for i in $(seq 1 40); do
    curl -s -m 2 http://127.0.0.1:8083/health 2>/dev/null | grep -q '"ok"' && break
    sleep 1
  done
fi
echo "vision 8083: $(curl -s -m 3 http://127.0.0.1:8083/health 2>/dev/null)"

# 2c) Vision on NPU (8084): при лёгкой основной модели хватает RAM — VLM резидентно на NPU
AVAIL_KB=$(awk '/MemAvailable/ {print $2}' /proc/meminfo)
if [ "${AVAIL_KB:-0}" -ge 7340000 ]; then
  if ! curl -s -m 2 http://127.0.0.1:8084/health 2>/dev/null | grep -q '"ok"'; then
    "$SU" -c "sh /data/local/tmp/start-vlm-npu.sh" >/dev/null 2>&1
    for i in $(seq 1 45); do
      curl -s -m 2 http://127.0.0.1:8084/health 2>/dev/null | grep -q '"ok"' && break
      sleep 1
    done
  fi
  hermes config set auxiliary.vision.base_url http://127.0.0.1:8083/v1 >/dev/null 2>&1
  echo "vision-npu 8084 (resident): $(curl -s -m 3 http://127.0.0.1:8084/health 2>/dev/null)"
else
  "$SU" -c "sh /data/local/tmp/stop-vlm-npu.sh" >/dev/null 2>&1
  hermes config set auxiliary.vision.base_url http://127.0.0.1:8083/v1 >/dev/null 2>&1
  echo "vision-npu: off (MemAvailable ${AVAIL_KB} kB < 7340000), прокси 8083 сделает on-demand своп на NPU"
fi

# 3) Hermes gateway (API 8642)
KEY=$(sed 's/^KEY=//' "$HOME/.hermes/api_server_key.txt" 2>/dev/null)
chk_gw() { curl -s -m 2 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $KEY" http://127.0.0.1:8642/v1/models 2>/dev/null; }
if [ "$(chk_gw)" != "200" ]; then
  setsid nohup hermes gateway run >> "$HOME/.hermes/logs/gateway.log" 2>&1 < /dev/null &
  for i in $(seq 1 60); do
    [ "$(chk_gw)" = "200" ] && break
    sleep 2
  done
fi
echo "gateway 8642: $(chk_gw)"

# 4) Dashboard (9119) with persistent token
DTOK="$HOME/.hermes/dashboard_token.txt"
if [ ! -s "$DTOK" ]; then
  head -c 32 /dev/urandom | base64 | tr -d '/+=\n' | cut -c1-40 > "$DTOK"
  chmod 600 "$DTOK"
fi
export HERMES_DASHBOARD_SESSION_TOKEN="file:$DTOK"
if ! curl -s -m 2 -o /dev/null http://127.0.0.1:9119/ 2>/dev/null; then
  setsid nohup hermes dashboard --no-open --host 127.0.0.1 --port 9119 >> "$HOME/.hermes/logs/dashboard.log" 2>&1 < /dev/null &
  for i in $(seq 1 90); do
    curl -s -m 2 -o /dev/null http://127.0.0.1:9119/ 2>/dev/null && break
    sleep 1
  done
fi
echo "dash 9119: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:9119/ 2>/dev/null)"

# 5) NPU model manager helper (9120)
if ! curl -s -m 2 -o /dev/null http://127.0.0.1:9120/status 2>/dev/null; then
  setsid nohup python "$HOME/.hermes/scripts/npu-helper.py" >> "$HOME/.hermes/logs/npu-helper.log" 2>&1 < /dev/null &
  for i in $(seq 1 12); do
    curl -s -m 1 -o /dev/null http://127.0.0.1:9120/status 2>/dev/null && break
    sleep 0.5
  done
fi
echo "helper 9120: $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:9120/status 2>/dev/null)"
# не даём Android заморозить Termux/gateway в фоне
timeout 8 termux-wake-lock 2>/dev/null

timeout 10 termux-notification --title "Гермес" --content "Автозапуск завершён: NPU 8080, API 8642, панель 9119" 2>/dev/null
echo "=== autostart done $(date) ==="
