#!/data/data/com.termux/files/usr/bin/bash
# Полуавтоматическая установка файлов из репозитория Astra AI Lab в Termux.
# Запускать В TERMUX из каталога с репозиторием (git clone ...):
#   bash scripts/install_termux_files.sh
# Скрипт не трогает config.yaml/.env/models — только копирует скрипты/плагин/скилл
# (существующие файлы сохраняет в .bak-<дата>).
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"
export HOME="${HOME:-/data/data/com.termux/files/home}"
export PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
H="$HOME/.hermes"
TS="$(date +%Y%m%d-%H%M%S)"

need() { [ -f "$HERE/$1" ] || { echo "missing $HERE/$1 — run from repo checkout"; exit 1; }; }
copy_file() {
  src="$HERE/$1"; dst="$2"
  [ -f "$src" ] || { echo "skip missing $1"; return 0; }
  mkdir -p "$(dirname "$dst")"
  [ -f "$dst" ] && cp -f "$dst" "$dst.bak-$TS"
  cp -f "$src" "$dst"
  sed -i 's/\r$//' "$dst" 2>/dev/null || true
}

copy_file scripts/npu-helper.py "$H/.hermes/scripts/npu-helper.py" 2>/dev/null || copy_file scripts/npu-helper.py "$H/scripts/npu-helper.py"
copy_file scripts/vision-proxy.py "$H/scripts/vision-proxy.py"
chmod 755 "$H/scripts/vision-proxy.py" 2>/dev/null || true
chmod 700 "$H/scripts/npu-helper.py" 2>/dev/null || true
copy_file scripts/extra/autostart.sh "$H/scripts/autostart.sh"
copy_file scripts/extra/shadow_auto_connect.sh "$H/scripts/shadow_auto_connect.sh"
copy_file scripts/extra/vision-server.sh "$H/scripts/vision-server.sh"
copy_file scripts/extra/health_watchdog.sh "$H/scripts/health_watchdog.sh"
copy_file scripts/extra/morning_digest.sh "$H/scripts/morning_digest.sh"
copy_file scripts/extra/daily_backup.sh "$H/scripts/daily_backup.sh"
copy_file scripts/extra/vpn_keeper.sh "$H/scripts/vpn_keeper.sh"
copy_file scripts/extra/resource_watchdog.sh "$H/scripts/resource_watchdog.sh"
chmod 755 "$H/scripts/autostart.sh" "$H/scripts/shadow_auto_connect.sh" "$H/scripts/vision-server.sh" "$H/scripts/health_watchdog.sh" "$H/scripts/morning_digest.sh" "$H/scripts/daily_backup.sh" "$H/scripts/vpn_keeper.sh" "$H/scripts/resource_watchdog.sh" 2>/dev/null || true
copy_file scripts/model-control/model_control.py "$H/skills/model-control/model_control.py"
copy_file scripts/model-control/SKILL.md "$H/skills/model-control/SKILL.md"
copy_file scripts/plugin-local-sd/plugin.yaml "$H/plugins/image_gen/local-sd/plugin.yaml"
copy_file scripts/plugin-local-sd/__init__.py "$H/plugins/image_gen/local-sd/__init__.py"
copy_file scripts/plugin-telegram-send/plugin.yaml "$H/plugins/telegram-send/plugin.yaml"
copy_file scripts/plugin-telegram-send/__init__.py "$H/plugins/telegram-send/__init__.py"
for f in "$H/scripts/"*.sh; do [ -f "$f" ] && chmod 755 "$f" 2>/dev/null || true; done

echo "Готово: скрипты/скилл/плагин скопированы в $H."
echo "Дальше:"
echo "  1) проверьте ~/.hermes/config.yaml и ~/.hermes/.env (примеры в configs/); для отправки файлов добавьте 'telegram-send' в plugins.enabled"
echo "  2) при необходимости: hermes cron create ... (см. docs/06-cron-and-notifications.md)"
echo "  3) перезапуск gateway: python /data/local/tmp/restart_gateway.py (или перезагрузка)"
