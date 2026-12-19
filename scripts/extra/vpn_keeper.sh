#!/data/data/com.termux/files/usr/bin/bash
# VPN keeper: проверяет tun0 + api.telegram.org; при сбое (если экран активен) пытается
# переподключить Shadow Link через shadow_auto_connect.sh. Молчит при норме.
# После восстановления печатает короткое уведомление (уйдёт в Telegram).
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:/system/bin:$PATH"
LOG="$HOME/.hermes/logs/vpn_keeper.log"
FLAG="$HOME/.hermes/.vpn_keeper_down"
mkdir -p "$(dirname "$LOG")"
log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
code=""

tun_ok() {
  su -c 'ip -o addr show tun0 2>/dev/null | grep -q tun0' 2>/dev/null
}
api_code() {
  curl -s -m 8 --retry 1 --retry-delay 2 -o /dev/null -w '%{http_code}' https://api.telegram.org/ 2>/dev/null
}
check_ok() {
  tun_ok || return 1
  code=$(api_code)
  [ "$code" = "302" ] || return 1
  return 0
}

if check_ok; then
  if [ -f "$FLAG" ]; then
    since=$(cat "$FLAG" 2>/dev/null)
    rm -f "$FLAG"
    log "recovered (was down since $since)"
    echo "✅ VPN/Telegram API снова в норме ($(date '+%H:%M'))."
  fi
  exit 0
fi

log "unhealthy: tun0=$(tun_ok && echo yes || echo no) api=${code:-000}"
if [ ! -f "$FLAG" ]; then date '+%F %T' > "$FLAG" 2>/dev/null || true; fi
awake=$(su -c 'dumpsys power 2>/dev/null' 2>/dev/null | grep -E 'mWakefulness=Awake|mScreenOn=true' | head -1)
if [ -n "$awake" ] && [ -x "$HOME/.hermes/scripts/shadow_auto_connect.sh" ]; then
  log "attempting UI reconnect (screen awake)"
  timeout 75 bash "$HOME/.hermes/scripts/shadow_auto_connect.sh" >> "$LOG" 2>&1
  if check_ok; then
    rm -f "$FLAG"
    log "reconnected via shadow_auto_connect"
    echo "🔄 VPN был отключён — автоматически переподключил Shadow Link ($(date '+%H:%M'))."
  else
    log "UI reconnect finished but still unhealthy"
  fi
else
  log "screen locked/asleep — wait for Shadow Link auto-reconnect"
fi
exit 0
