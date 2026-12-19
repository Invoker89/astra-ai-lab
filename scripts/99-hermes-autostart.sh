#!/system/bin/sh
# Hermes/Termux autostart после холодной загрузки (Magisk service.d, root).
# Ждём boot_completed и первую разблокировку (CE storage), затем поднимаем Termux и boot-runner.
(
  PATH=/system/bin:/system/xbin:$PATH
  LOG=/data/local/tmp/hermes-boot-service.log
  echo "=== hermes-boot-service started $(date) ===" > "$LOG"
  i=0
  while [ "$(getprop sys.boot_completed)" != "1" ] && [ $i -lt 300 ]; do sleep 2; i=$((i+1)); done
  echo "boot_completed=1 after ~$((i*2))s" >> "$LOG"
  i=0
  while [ $i -lt 900 ]; do
    if /system/bin/run-as com.termux ls /data/data/com.termux/files/home/.hermes >/dev/null 2>&1; then break; fi
    sleep 2; i=$((i+1))
  done
  echo "CE available (waited ~$((i*2))s)" >> "$LOG"
  sleep 4
  # Termux должен быть запущен (иначе AutoLaunch блокирует старт сервисов Termux)
  if ! /system/bin/pidof com.termux >/dev/null 2>&1; then
    /system/bin/monkey -p com.termux -c android.intent.category.LAUNCHER 1 >> "$LOG" 2>&1
    sleep 4
  fi
  echo "termux pid: $(/system/bin/pidof com.termux)" >> "$LOG"
  # Запускаем boot-runner от имени Termux
  /system/bin/run-as com.termux /data/data/com.termux/files/usr/bin/bash /data/data/com.termux/files/home/.hermes/boot-runner.sh >> "$LOG" 2>&1
  sleep 2
  # Возвращаем домашний экран (убираем Termux из фокуса)
  /system/bin/input keyevent KEYCODE_HOME >> "$LOG" 2>&1
  echo "=== hermes-boot-service done $(date) ===" >> "$LOG"
) &
exit 0
