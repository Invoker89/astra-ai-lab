#!/data/data/com.termux/files/usr/bin/bash
# Health watchdog для Astra AI Lab: молчит, если всё хорошо; печатает проблему при сбое.
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:/system/bin:$PATH"
# Окно обслуживания: пока существует ~/.hermes/.maintenance — молчим (touch на время ручных работ).
[ -f "$HOME/.hermes/.maintenance" ] && exit 0
problems=""

# Свежий перезапуск NPU-сервера (hexserver.log обновлён <150 с назад): helper/gateway/npu могут быть ещё
# не готовы — это не сбой (убирает ложные алерты при рестартах llama-server и переключении модели).
recent_restart=0
if [ -f /data/local/tmp/hexserver.log ]; then
  log_mtime=$(stat -c %Y /data/local/tmp/hexserver.log 2>/dev/null || echo 0)
  now=$(date +%s)
  if [ "$log_mtime" -gt 0 ] && [ $((now - log_mtime)) -ge 0 ] && [ $((now - log_mtime)) -lt 150 ]; then
    recent_restart=1
  fi
fi

st=$(curl -s -m 5 http://127.0.0.1:9120/status 2>/dev/null)
if [ -z "$st" ]; then
  problems="$problems helper(9120)"
else
  chk=$(printf '%s' "$st" | python -c "import sys,json
try:
 d=json.load(sys.stdin); j=d.get('job') or {}
 busy=j.get('stage') not in (None,'done','idle')
 ok=bool(d.get('ok')) and d.get('gateway')==200 and bool(d.get('npu_health'))
 print('ok' if ok else ('skip' if busy else 'bad'))
except Exception: print('bad')" 2>/dev/null)
  if [ "$chk" = "bad" ] && [ "$recent_restart" = "0" ]; then
    problems="$problems helper/gateway/npu"
  fi
fi

sd=$(curl -s -m 5 http://127.0.0.1:9120/sd/status 2>/dev/null)
if [ -n "$sd" ]; then
  rdy=$(printf '%s' "$sd" | python -c "import sys,json
try: print('ok' if json.load(sys.stdin).get('ready') else 'bad')
except Exception: print('bad')" 2>/dev/null)
  [ "$rdy" = "bad" ] && problems="$problems sd-models"
fi

curl -s -m 4 http://127.0.0.1:8083/health 2>/dev/null | grep -q '"proxy": true' || problems="$problems vision-proxy"

code=$(curl -s -m 8 --retry 2 --retry-delay 2 -o /dev/null -w '%{http_code}' https://api.telegram.org/ 2>/dev/null)
if [ "$code" != "302" ]; then
  sleep 3
  code=$(curl -s -m 8 -o /dev/null -w '%{http_code}' https://api.telegram.org/ 2>/dev/null)
fi
[ "$code" = "302" ] || problems="$problems telegram-api($code)"

if [ -n "$problems" ]; then
  echo "⚠️ Astra Lab watchdog $(date '+%H:%M'):$problems"
fi
