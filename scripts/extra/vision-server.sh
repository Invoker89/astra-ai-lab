#!/data/data/com.termux/files/usr/bin/bash
# Запускает vision-proxy.py на 8083, если он ещё не отвечает (используется в autostart.sh).
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:$PATH"
if curl -s -m 2 http://127.0.0.1:8083/health 2>/dev/null | grep -q '"ok"'; then
  echo "vision proxy already running"
  exit 0
fi
mkdir -p "$HOME/.hermes/logs"
setsid nohup "$PREFIX/bin/python" "$HOME/.hermes/scripts/vision-proxy.py" \
  >> "$HOME/.hermes/logs/vision-proxy.log" 2>&1 < /dev/null &
echo "vision proxy started pid $!"
