# 09. Shadow Link и сеть для Telegram

## Проблема

У нашего провайдера `api.telegram.org` (и часть других ресурсов) блокируется на уровне IP: прямой `curl https://api.telegram.org/` с планшета падает в таймаут (`149.154.166.110:443`, `149.154.167.220:443`). Hermes Telegram-бот использует **Bot API** (HTTPS long polling через `api.telegram.org`), поэтому ему нужен рабочий маршрут до этого хоста.

## Что проверялось

| Вариант | Результат |
|---|---|
| Напрямую без VPN | таймаут — не работает |
| ByeDPI Proxy-режим (SOCKS5 `127.0.0.1:1080`, `byedpi_mode=proxy`) | не помог: SOCKS5 не устанавливает соединение до Telegram API IP |
| TG WS (`127.0.0.1:1082`) в Shadow Link | только **MTProto** для клиентского Telegram; **не проксирует Bot API**; для Hermes бесполезен |
| **Shadow Link → LinkNET/WARP (RU)** | `api.telegram.org` отвечает `302` за ~0.25–0.34 с — **рабочий вариант** |
| Внешний SOCKS/HTTP-прокси или VPS | альтернатива, если есть; задаётся через `HTTPS_PROXY`/`ALL_PROXY` в окружении gateway |

## Shadow Link (v3.7.x)

Приложение **Shadow Link** (`io.github.ewenloy.byedpixtg`) — отдельный Android-проект автора (исходники и релизы в приватном GitHub-репозитории `Invoker89/shadow-link`; в этом публичном репозитории его кода нет). В лаборатории используется версия **3.7.16** (versionCode 107, build #63; обновлено 20.12.2026 с 3.6.5). Резервная копия APK 3.6.5 — в бэкапе ПК.

Что важно в 3.7.x:

- **LinkNET/WARP** — основной режим для Telegram Bot API. Выберите режим «Туннель · LinkNET» и выход **WARP (RU)** (или другой доступный). В 3.6.6+ добавлены профили сети LinkNET и переключение профиля в фоне прямо в туннеле (без разрыва VPN), зашифрованный полный бэкап, авто-MTU, перепроверка/статус DoH.
- **Новое в 3.7.x:** пак стратегий Zapret2 + QUIC-проба, классификатор/автотюн Blockcheck2, доменные профили hostlist; stealth-пресет (VLESS Reality/MASQUE, ротация SNI, генерация AWG-обфускации); экран **журнала трафика DPI** (OPEN/FIRST/FLOW/STALL/RETRY/CLOSE, хост, байты, TTFB, скорость, ошибки; share/clear) и включение DPI-лога в сохраняемые логи; гибридная плитка быстрых настроек/ярлык «YouTube через LinkNET» (переключить режим → поднять туннель → открыть YouTube); исправления DNS/DoH, IPv6 и QUIC/UDP, закрытие зависших мелких googlevideo-соединений, параллельный опрос InnerTube-клиентов в 3.7.16. Для Telegram Bot API по-прежнему достаточно «Туннель · LinkNET» + WARP RU/AUTO; stealth-пресет — отдельный режим для обхода DPI на других сервисах.
- **AUTO (адаптивный)** — помнит последний успешный выход в `files/exit_region.json` (`{"region":"auto","auto_preferred_exit":"ru"}`) и при подключении пробует его первым; при неудаче перебирает остальные режимы (MASQUE → WARP AWG и т.д.). На нашей сети WARP RU стабильно поднимается; MASQUE-попытки могут падать по таймауту — это нормально, AUTO уходит на WARP.
- **Исключение из оптимизации батареи** запрашивается при открытии приложения: разрешите (в `dumpsys deviceidle whitelist` должен появиться `io.github.ewenloy.byedpixtg`). Без этого Android может усыплять VPN в фоне.
- **Диагностический журнал**: включите отладочный лог (в приложении/через настройки). Файл настроек на устройстве:
  `/data/data/io.github.ewenloy.byedpixtg/files/diagnostic_log_settings.json` = `{"enabled":true,"level":"debug"}`;
  журнал: `/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt` (хранится ~48 ч, до 2 МБ). **Время в журнале — UTC** (МСК = UTC+3).
- `android:allowBackup="false"`; подпись APK должна оставаться прежней (ключ хранится в GitHub Actions Secrets, не в репозитории).
- **Proxy-режим ByeDPI** (`byedpi_mode=proxy`) для Telegram Bot API не подходит — оставляйте `byedpi_mode=vpn`.

## Настройка сети для Telegram (пошагово)

1. Установите Shadow Link APK (актуальная рекомендация — **3.7.16**, versionCode 107; для планшета берите `arm64-v8a`; при обновлении `adb install -r` настройки сохраняются).
2. Откройте приложение, разрешите VPN-подключение Android.
3. В настройках:
   - Режим: **Туннель (VPN)** (`byedpi_mode=vpn`);
   - Тип: **LinkNET** (не ByeDPI/Proxy);
   - Выход: **WARP RU** (или **AUTO**);
   - Батарея: «Без ограничений» / разрешить запрос исключения из оптимизации.
4. Подключитесь (кнопка/переключатель). Должно появиться «ПОДКЛЮЧЕНО» и `tun0` на устройстве.
5. Проверьте с планшета (Termux) или через `adb shell`:

```sh
curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/
# ожидается: 302 ~0.3s
```

6. После этого запускайте/перезапускайте Hermes gateway — Telegram polling подключится сам. В `gateway.log`:

```
[Telegram] Telegram polling confirmed healthy: getUpdates progressing (generation 1)
[Telegram] Connected to Telegram (polling mode)
```

## Автоподключение после перезагрузки

- В `autostart.sh` (запускается из `boot-runner.sh` после загрузки) встроена проверка: если `tun0` нет, вызывается `shadow_auto_connect.sh` — открывает Shadow Link, при необходимости нажимает «Подключить» и ждёт `tun0` + ответ `302` от `api.telegram.org`.
- Дополнительно пакет `io.github.ewenloy.byedpixtg` добавлен в AutoLaunch whitelist ZTE (`/data/system/autoLaunch.db`, `/data/system/autolaunch_cache`), но на ZTE фоновый `LinkNetBootReceiver` может блокироваться AutoLaunch — UI-фолбэк в `autostart.sh` надёжнее.
- Проверено холодной перезагрузкой 19.12.2026: `tun0` поднялся, `api.telegram.org` → `302`, Telegram polling восстановился автоматически (`Connected to Telegram (polling mode)`).

## VPN keeper (поддержание туннеля на планшете)

- No-agent cron **vpn-keeper** (`id 440724478d57`, `*/5 * * * *`, скрипт [`scripts/extra/vpn_keeper.sh`](../scripts/extra/vpn_keeper.sh)) каждые 5 минут проверяет `tun0` и `https://api.telegram.org/` (ожидается `302`). При норме молчит и не занимает NPU.
- При сбое пишет в `~/.hermes/logs/vpn_keeper.log` и ставит флаг `~/.hermes/.vpn_keeper_down`; если экран активен (`mWakefulness=Awake`), запускает `shadow_auto_connect.sh` (открывает Shadow Link и нажимает «Подключить»). На заблокированном экране UI не трогает и ждёт авто-восстановления.
- После восстановления (`tun0` + `302`) удаляет флаг и отправляет в Telegram одно сообщение «✅ VPN/Telegram API снова в норме (ЧЧ:ММ)». Важно: пока VPN лежит, сообщения с планшета в Telegram не уходят — падение фиксирует ПК-монитор [`watch_tunnel.py`](../scripts/watch_tunnel.py) (локальный лог и снимок диагностики Shadow Link), а планшет сообщает о восстановлении.

## Безопасность: ADB TCP 5555 только на loopback

- На планшете `adbd` слушает TCP 5555 (`service.adb.tcp.port=5555`); helper использует `127.0.0.1:5555` для локальных `adb shell`-операций. Без фильтра порт был бы доступен из Wi-Fi и с других интерфейсов.
- `autostart.sh` (при наличии root) добавляет правила, отбрасывающие входящие подключения к 5555 не с `lo`:
  ```sh
  iptables  -C INPUT ! -i lo -p tcp --dport 5555 -j DROP || iptables  -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP
  ip6tables -C INPUT ! -i lo -p tcp --dport 5555 -j DROP || ip6tables -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP
  ```
  При этом `127.0.0.1:5555` (helper, `adb forward` с ПК по USB) продолжает работать.
- Проверка: `su -c '/system/bin/iptables -S INPUT | grep 5555'` → правило `! -i lo ... --dport 5555 -j DROP` (аналогично `ip6tables -S INPUT`). Правила не сохраняются между перезагрузками — их заново ставит `autostart.sh` при каждом старте.
- USB-отладка (`adb` по кабелю) не затрагивается. Не снимайте правило, пока helper'у нужен локальный ADB; для ПК используйте USB `adb forward`, а не сетевой ADB.

## Если хочется без Shadow Link

Подойдёт любой способ, дающий стабильный HTTPS-доступ к `api.telegram.org` из Termux:
- внешний SOCKS5/HTTP-прокси или VPS (WireGuard/OpenVPN на уровне Android или прокси в Termux);
- системный VPN на планшете;
- НЕ подходит: TG WS (только MTProto), ByeDPI Proxy-режим (SOCKS5 1080), «DNS»-трюки.

## Диагностика обрывов

- При обрыве VPN/сети Telegram polling в `gateway.log` пишет ошибки (`httpx.ReadError`, `ConnectError`, `RECORD_LAYER_FAILURE`) и сам переподключается, когда сеть возвращается; после восстановления туннеля polling догоняет очередь сообщений (`Cold boot: preserving Telegram updates queued while offline`).
- При отключённом туннеле проверьте: есть ли `tun0` (`ip -o addr show tun0`), жив ли процесс приложения, есть ли он в battery whitelist, что в `nova_diagnostic_log.txt`.
- Наш случай: ночные обрывы WARP при погашенном экране; включён диагностический журнал, AUTO с сохранением предпочтительного выхода, исключение батареи; мониторинг — [`watch_tunnel.py`](../scripts/watch_tunnel.py), см. [10](10-monitoring-and-backup.md).
- Включите отладочный лог Shadow Link **до** следующего обрыва, чтобы поймать причину.

## Публикация и секреты

- Не публикуйте keystore, пароли подписи, release-APK с личными подписями и GitHub Actions secrets.
- В этом репозитории нет APK Shadow Link и его исходников; инструкция описывает только настройку сети.
