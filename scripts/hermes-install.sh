#!/data/data/com.termux/files/usr/bin/bash
# Установка Hermes Agent (NousResearch) в Termux через официальный APT-репозиторий.
# ВАЖНО: Termux-пакет сейчас в статусе canary (стабильного релиза нет,
# см. https://hermes-agent.nousresearch.com/docs/getting-started/termux).
# Запуск: bash ~/hermes-install.sh  (или флаг --hermes у install.sh)
set -e
export PREFIX=/data/data/com.termux/files/usr
export PATH="$PREFIX/bin:$PREFIX/bin/applets:$PATH"
export HOME=/data/data/com.termux/files/home

KEY_URL="https://hermes-assets.nousresearch.com/releases/termux/canary/key.asc"
KEY_FP="C572B5FDD1A29CCFA9A912B6840B0848E139156D"

say() { echo "  $1"; }

say "Hermes Agent: установка (canary)"
if command -v hermes >/dev/null 2>&1; then
  say "hermes уже установлен: $(hermes --version 2>&1 | head -1)"
  exit 0
fi

yes | pkg install -y curl gnupg >/dev/null 2>&1 || true

mkdir -p "$PREFIX/etc/apt/keyrings"
say "скачивание ключа репозитория..."
curl -fsSL --retry 8 "$KEY_URL" -o "$PREFIX/etc/apt/keyrings/hermes-agent.asc"

FP=$(gpg --show-keys --with-fingerprint "$PREFIX/etc/apt/keyrings/hermes-agent.asc" 2>/dev/null \
     | tr -s ' ' | grep -oE '([0-9A-F]{4} ){9}[0-9A-F]{4}' | head -1)
say "отпечаток ключа: $FP"
if [ "$(echo "$FP" | tr -d ' ')" != "$KEY_FP" ]; then
  echo "ОШИБКА: отпечаток ключа не совпадает с официальным ($KEY_FP). Останавливаюсь."
  exit 1
fi

printf '%s\n' \
  "deb [signed-by=$PREFIX/etc/apt/keyrings/hermes-agent.asc] https://hermes-assets.nousresearch.com/releases/termux/canary hermes-canary main" \
  > "$PREFIX/etc/apt/sources.list.d/hermes-agent.list"

say "обновление списков пакетов..."
pkg update -y 2>&1 | tail -1 || true
say "установка hermes-agent (пакет большой, несколько минут)..."
if ! pkg install -y hermes-agent 2>&1 | tail -3; then
  echo "ОШИБКА: установка hermes-agent не удалась (canary-репозиторий может быть недоступен)."
  echo "Повторите позже: bash ~/hermes-install.sh"
  exit 1
fi

command -v hermes >/dev/null 2>&1 && say "установлено: $(hermes --version 2>&1 | head -1)"
say ""
say "Дальше:"
say "  hermes setup          — провайдер: свой llama-server (http://127.0.0.1:8080/v1)"
say "  hermes --tui          — интерфейс в терминале"
say "  hermes gateway setup  — Telegram-бот (токен от @BotFather)"
say "  hermes gateway run    — запустить бота (см. фон ниже)"
say ""
say "Фон после перезагрузки телефона:"
say "  termux-wake-lock"
say "  mkdir -p ~/.hermes/logs"
say "  nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 &"
say "ВНИМАНИЕ: Android может усыплять фоновые процессы —"
say "отключите оптимизацию батареи для Termux."
