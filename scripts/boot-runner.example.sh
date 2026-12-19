#!/data/data/com.termux/files/usr/bin/bash
# Пример ~/.hermes/boot-runner.sh для Astra AI Lab.
# Запускается из /data/adb/service.d/99-hermes-autostart.sh от имени Termux после загрузки.
# Адаптируйте пути/команды под свою конфигурацию; скрипт идемпотентен (не запускает дубли).
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export TMPDIR="$PREFIX/tmp"
export PATH="$PREFIX/bin:$PREFIX/bin/applets:$PATH"

mkdir -p "$TMPDIR" "$HOME/.hermes/logs"
LOG="$HOME/.hermes/logs/boot-runner.log"
exec >> "$LOG" 2>&1
echo "=== boot-runner $(date) ==="

# 0) Не даём Android заморозить Termux
termux-wake-lock 2>/dev/null || true

# 1) NPU llama-server по /data/local/tmp/npu-active.conf (нужен root)
if ! curl -s -m 3 http://127.0.0.1:8080/health | grep -q '"ok"'; then
  echo "starting NPU llama-server..."
  su -c 'sh /data/local/tmp/hex-server-generic.sh' >/dev/null 2>&1 || true
  sleep 5
fi

# 2) npu-helper (9120)
if ! pgrep -f 'hermes/scripts/npu-helper.py' >/dev/null 2>&1; then
  setsid nohup python "$HOME/.hermes/scripts/npu-helper.py" >> "$HOME/.hermes/logs/npu-helper.log" 2>&1 < /dev/null &
  sleep 2
fi

# 3) vision-proxy (8083) — если файл есть
if [ -f "$HOME/.hermes/scripts/vision-proxy.py" ] && ! pgrep -f 'hermes/scripts/vision-proxy.py' >/dev/null 2>&1; then
  setsid nohup python "$HOME/.hermes/scripts/vision-proxy.py" >> "$HOME/.hermes/logs/vision-proxy.log" 2>&1 < /dev/null &
fi

# 4) Hermes gateway (8642, Telegram polling, cron)
if ! pgrep -f 'gateway run' >/dev/null 2>&1; then
  setsid nohup hermes gateway run >> "$HOME/.hermes/logs/gateway.log" 2>&1 < /dev/null &
fi

echo "boot-runner done $(date)"
