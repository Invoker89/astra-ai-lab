#!/data/data/com.termux/files/usr/bin/bash
# Ежедневный локальный бэкап конфигов Hermes (no-agent cron, 09:05 МСК).
# Секреты (.env, api_server_key.txt, hf_token.txt, dashboard_token.txt) НЕ включаются.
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
if [ -z "$BACKUP_NO_NOTIFY" ]; then
  timeout 25 hermes send -t telegram "🗄️ Автобэкап Hermes: начал формирование бэкапа ($(date '+%d.%m %H:%M'))." >/dev/null 2>&1 || true
fi
cd "$HOME" || exit 1
if tar czf "$F" \
  --exclude='.hermes/models' --exclude='.hermes/vision' --exclude='.hermes/llama-cpu' \
  --exclude='.hermes/sd' --exclude='.hermes/cache' --exclude='.hermes/images' \
  --exclude='.hermes/logs' --exclude='.hermes/backups' --exclude='.hermes/skills-library' \
  --exclude='*.bak' --exclude='*.bak-*' --exclude='*.pyc' --exclude='__pycache__' --exclude='.curator_*' \
  .hermes/scripts .hermes/skills .hermes/plugins .hermes/memories .hermes/config.yaml \
  .hermes/model_labels.json .hermes/cron/jobs.json .hermes/boot-runner.sh \
  .hermes/npu-active.conf .hermes/SOUL.md 2>/dev/null; then
  chmod 600 "$F"
  echo "$(date '+%F %T') backup ok $(stat -c%s "$F") bytes $F (secrets excluded)" >> "$LOG"
  ls -t "$D"/hermes-cfg-*.tar.gz 2>/dev/null | tail -n +8 | xargs -r rm -f
else
  rm -f "$F"
  echo "$(date '+%F %T') backup FAILED" >> "$LOG"
  echo "⚠️ Astra Lab: ежедневный бэкап не удался ($(date '+%H:%M'))"
fi
