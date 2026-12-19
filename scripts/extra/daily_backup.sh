#!/data/data/com.termux/files/usr/bin/bash
# Ежедневный локальный бэкап конфигов Hermes (no-agent cron, 09:00 МСК).
# Молчит при успехе; при ошибке печатает предупреждение (уйдёт в Telegram).
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:/system/bin:$PATH"
D="$HOME/.hermes/backups"
LOG="$HOME/.hermes/logs/backup.log"
mkdir -p "$D" "$(dirname "$LOG")"
chmod 700 "$D"
F="$D/hermes-cfg-$(date +%Y%m%d-%H%M%S).tar.gz"
# Мгновенное уведомление о старте (cron stdout доставляется только после завершения скрипта)
timeout 25 hermes send -t telegram "🗄️ Автобэкап Hermes: начал формирование бэкапа ($(date '+%d.%m %H:%M'))." >/dev/null 2>&1 || true
cd "$HOME" || exit 1
if tar czf "$F" \
  --exclude='.hermes/models' --exclude='.hermes/vision' --exclude='.hermes/llama-cpu' \
  --exclude='.hermes/sd' --exclude='.hermes/cache' --exclude='.hermes/images' \
  --exclude='.hermes/logs' --exclude='.hermes/backups' \
  .hermes/scripts .hermes/skills .hermes/plugins .hermes/config.yaml .hermes/.env \
  .hermes/model_labels.json .hermes/cron/jobs.json .hermes/boot-runner.sh \
  .hermes/api_server_key.txt .hermes/npu-active.conf .hermes/SOUL.md 2>/dev/null; then
  chmod 600 "$F"
  echo "$(date '+%F %T') backup ok $(stat -c%s "$F") bytes $F" >> "$LOG"
  ls -t "$D"/hermes-cfg-*.tar.gz 2>/dev/null | tail -n +8 | xargs -r rm -f
else
  echo "$(date '+%F %T') backup FAILED" >> "$LOG"
  echo "⚠️ Astra Lab: ежедневный бэкап не удался ($(date '+%H:%M'))"
fi
