# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/); versions follow [SemVer](https://semver.org/).

## [v1.0.10] — 2026-12-26

Ускорение движка на Hexagon NPU (b13721 + KV K f16/V q8_0 + ngram-mod), ускорение и починка Hermes-агента (title off, tool_search off, streaming, терминал без background-промоушена), защита от ложных алертов watchdog и обучение бота работе с файлами.

### Changed
- Движок: официальный prebuilt **llama.cpp b13721** (`1.2.0-dev`, commit 9835ebd03, Snapdragon Android arm64, ~77 МБ) вместо b12977 (`/data/local/tmp/llama-b13721`; старый `llama-b12977` оставлен для VLM/fallback). `scripts/hex-server-generic.sh`: `D=/data/local/tmp/llama-b13721`, `GGML_HEXAGON_POWER_MODE=burst` явно (`performance` в билде неизвестен и падал в burst), KV `-ctk f16 -ctv q8_0`.
- `configs/npu-active.example.conf`: `EXTRA_ARGS='--spec-type ngram-mod --spec-ngram-mod-n-match 16 --spec-ngram-mod-n-min 24 --spec-ngram-mod-n-max 64'`.
- Hermes (`configs/config.example.yaml`): `auxiliary.title_generation.enabled: false` (+`model_upgrade_enabled`), Telegram-профиль 8 тулсетов (`terminal, file, skills, web, vision, image_gen, telegram_send, cronjob`), `tools.tool_search.enabled: "off"`, `streaming.enabled: true`, `kanban.dispatch_in_gateway: false`/`notify_in_gateway: false`.
- `scripts/extra/autostart.sh`, `scripts/npu-helper.py`, `scripts/restart_gateway.py`: `TERMINAL_MAX_FOREGROUND_TIMEOUT=2400` — `terminal.timeout=2000` больше не превращает команду в background-процесс с `process_manage poll`.
- `configs/SOUL.example.md` (и `SOUL.md`): блок «Terminal and Android storage rules» — не указывать таймаут (≤120), `/sdcard`/`/storage/emulated/0` только через `su -c`, точные имена файлов/отправка похожих при отсутствии, не отвечать на системные уведомления, выполнять а не пересказывать; плюс «Tool economy».
- `scripts/plugin-telegram-send/__init__.py`: при `file not found` возвращает `similar_files` (до 6 похожих файлов в папке) и `hint`; описание инструмента дополнено.
- `scripts/extra/health_watchdog.sh`: окно обслуживания `~/.hermes/.maintenance` и пропуск ложного алерта helper/gateway/npu в первые 150 с после перезапуска llama-server (по mtime `hexserver.log`).
- Docs RU/EN/HI: `docs/03` (b13721, параметры лаунчера, таблица ускорения), `docs/04` (настройки скорости Hermes и поведение), `docs/11` (новые записи: файл не найден/`similar_files`, timeout 2000/background, `/sdcard` через su), `docs/01`, `docs/02`, `docs/10`, `docs/12` (переход на b13721); README v1.0.10.

### Verified (26.12.2026)
- Сервер (GPT-OSS-20B MXFP4, ~500 ток. промпт, temp=0): b12977+K q8_0 — continue 552.6/16.48 tok/s, code 80.6/17.07; KV K f16/V q8_0 +25% prefill; b13721 + KV mix + ngram mid — continue 733–744/17.5, code 86.6/18.1, copy400 166 tok/s (3.1 с). Длинный промпт 845/2457/4849/9659 → 764/912/878/801 tok/s.
- Проверено и отклонено: `f16/f16` KV (ломает copy — баг FA Hexagon), `q4_0` KV (краш на старте), EAGLE-3-драфт (2–4× медленнее: 1.6–9.8 tok/s), `--n-cpu-moe 2/4/8` (prefill 229/140/78 tok/s), `-ub 256` (−19% prefill), `-b`, `-tb`, `-np 2` (одиночный), `--cache-reuse`, `MM_SELECT=2`, `OPPOLL=1`, `NHVX`, `-t 4/8`, CPU-affinity, `prio` — без выигрыша; Adreno OpenCL 111.5/3.3 tok/s, CPU-only 30.8/10.4.
- Бот после `/new` (15:36): `terminal ls -1` без timeout, 0.2 с, без background; холодный ответ 15.7 с (9103 токена промпта), второй 8.7 с (99 ток., кэш 98%); `telegram_send_file` с несуществующим `install.log` вернул 5 `similar_files`; 3 реальных install-лога доставлены (`ok: true`).
- `health_watchdog.sh`: синтаксис ok, при простое молчит, с флагом `.maintenance` — 0 байт; gateway перезапущен, kanban-тик отключён.

## [v1.0.9] — 2026-12-21

Battery and cooling mode in the morning digest; the bot learns how to read battery status with root.

### Changed
- `scripts/extra/morning_digest.sh`: adds `• Батарея: N% (charging|discharging|full|not charging), T °C; зарядка: да/нет` (via `su -c 'dumpsys battery'`) and `• Охлаждение: «Быстрое охлаждение»|«Сбалансированное рассеяние тепла»` (`su -c 'settings get system fan_state_of_mode'`).
- `SOUL.md` / `configs/SOUL.example.md`: new "Device status" rule — direct `/sys/class/power_supply` is denied in Termux, use `terminal` with `su -c 'dumpsys battery'` for battery level/status/temperature; thermal zones `/sys/class/thermal/thermal_zone*/temp` are readable; fan mode via `settings get system fan_state_of_mode`; morning digest is the no-agent cron script `~/.hermes/scripts/morning_digest.sh`. Existing Telegram sessions need `/new`.
- Docs RU/EN/HI: `docs/06` digest contents; `docs/11` troubleshooting entry "Бот не может узнать заряд батареи (Permission denied к /sys/class/power_supply)"; READMEs updated (v1.0.9).

### Verified
- Deployed on the tablet 2026-12-21 13:22 MSK: `morning_digest.sh` md5 `1a758ce511912985671d4257353b67bb`, backup `morning_digest.sh.bak-before-battery-20261221`; `SOUL.md` 3902 B md5 `12d83e71d30be93090cb9d49385b3c8d`, backup `SOUL.md.bak-before-battery-tip-20261221` (3210 B md5 `9ab92334…`). Existing Telegram sessions need `/new` to load the "Device status" rule.
- Manual digest run 21.12 13:22: `• Батарея: 40% (charging), 25.0 °C; зарядка: да` and `• Охлаждение: «Сбалансированное рассеяние тепла»` printed (raw `dumpsys battery`: level 40, status 2, temperature 250, voltage 3844; `fan_state_of_mode=1`). Today's 09:00 digest (before the update) ran ok; next 09:00 (22.12) will include battery/cooling.
- Today's cron: `morning-digest` ok 09:00:21, `daily-backup` ok 09:05:35 (archive `hermes-cfg-20261221-090519.tar.gz`, 341 014 B), `health-watchdog`/`vpn-keeper`/`resource-watchdog` ok.
- PC: ADB forwards restored; manual `backup_pull.py` pulled `hermes-cfg-20261221-090519.tar.gz`: `verify: … members=280 bytes=1117839 OK`; PC healthcheck 6 OK / 0 FAIL (active GPT-OSS-20B, free RAM 4.21 GB); tunnel monitor resumed `state gw=200 npu=True active=gpt-oss-20b-mxfp4 tun=True mem=4.20GB`.
- `check_docs.py` OK (42 md); `secret_scan.py` 0 hits; `bash -n morning_digest.sh` OK.

## [v1.0.8] — 2026-12-20

Shadow Link updated on the tablet from 3.6.5 to **3.7.16**.

### Changed
- Installed `shadow-link-3.7.16-arm64-v8a.apk` on the tablet via `adb install -r` (versionCode 107, build #63; package `io.github.ewenloy.byedpixtg`, settings preserved). Downloaded from the private `Invoker89/shadow-link` release; SHA-256 of the APK matches the release digest (`6f804c7a…664e`). The previous 3.6.5 APK (42,510,374 B) and the new 3.7.16 APK were archived in the PC backup `backup-20261217-post-root/shadow-link/`.
- Docs RU/EN/HI `docs/09-shadow-link-and-network.md` updated to v3.7.x: new features (LinkNET profiles/background switch, encrypted backup, DoH status, Zapret2/QUIC probe, Blockcheck2, hostlist profiles, stealth preset, DPI traffic log screen, YouTube quick tile/shortcut, DNS/DoH/IPv6/QUIC fixes, parallel InnerTube clients in 3.7.16), install recommendation 3.7.16; READMEs updated (v1.0.8).

### Verified
- `adb install -r` → `Success`; `dumpsys package` → `versionName=3.7.16`, `versionCode=107`; processes `io.github.ewenloy.byedpixtg` and `:vpn` are running.
- After the update the tunnel went down (expected); `shadow_auto_connect.sh` opened the new UI, tapped `ПОДКЛЮЧИТЬ` (744,646) → `tun0` up, Telegram API 302 after 1 s. Shortly after reconnect DNS/curl was transiently unavailable (8 s timeouts at 20:11:40); once the new tunnel stabilized (`nova_diagnostic_log` 20:12:03 MSK: "Туннель стабилен … backend=WARP"), DNS and API returned.
- Final checks at 20:13 MSK: 3× `curl https://api.telegram.org/` → 302 in 0.34–0.37 s; `healthcheck.py` tablet → 8 OK / 0 FAIL (helper/NPU/gateway, SD 4/4, vision-proxy, API 200, Telegram API 302, tun0 up, backup, cron jobs); gateway `Telegram polling recovered: getUpdates progressing (generation 3)` at 20:11:15; PC healthcheck 6 OK / 0 FAIL.
- `check_docs.py` OK; `secret_scan.py` 0 hits.

## [v1.0.7] — 2026-12-20

Auto-restore of the balanced cooling mode after recovery.

### Changed
- `resource_watchdog.sh`: `RES_FAN_RESTORE` now defaults to **1** (was 0). When temperature returns to normal after a fast-cooling trigger, the watchdog switches `cn.nubia.fan` back to "Сбалансированное рассеяние тепла" / "Balanced heat dissipation" (same UI automation: wake → FanModeChooseActivity → tap row → verify → HOME) and reports it; `RES_FAN_RESTORE=0` disables auto-restore. Docs RU/EN/HI and READMEs updated (v1.0.7).
- Fan actions are now independent of the 1-hour alert cooldown: if temperature crosses the threshold while an alert cooldown is active (e.g. the 15:03 RAM alert), the watchdog still switches to fast cooling immediately and sends a short temperature notice; restore happens as soon as temperature is normal again, even if RAM is still below its threshold (e.g. «Мега кодер» keeps MemAvailable low).

### Verified
- `RES_FAN_TEST=fast` → `fan_mode fast: ok`, `fan_state_of_mode=0`; simulated temp-normal restore with state `{"active": true, "fan_fast": true}` and relaxed thresholds → recovery message with "Охлаждение: возвращён сбалансированный режим (ok)", `fan_state_of_mode=1`.
- Live run at 15:25 on the device: SoC 89.9 °C (cpu-1-1-1) ≥ 75.0 °C, RAM 126 MB, model «Мега кодер» → alert-cooldown active, but watchdog immediately switched the fan to "Быстрое охлаждение" (`fan_state_of_mode=0`) and wrote `fan_fast: true` to state. State was then reset so the next cron tick delivers the full temperature alert to Telegram.
- `bash -n` OK; `check_docs.py` OK; `secret_scan.py` 0 hits.

## [v1.0.6] — 2026-12-20

Auto-cooling: resource-watchdog switches the system cooling fan app to fast cooling on high temperature.

### Added
- `resource_watchdog.sh` now performs a best-effort fan action when the alert reason is temperature (battery ≥40.0 °C, skin ≥40.0 °C or SoC ≥75.0 °C), controlled by `RES_FAN_LAUNCH=1` (default on; `0` disables): wakes screen (`KEYCODE_WAKEUP`), dismisses keyguard, opens `cn.nubia.fan/.components.FanModeChooseActivity` (`am start -a cn.nubia.fan.action.FAN_MODE_CHOOSE_ACTIVITY`), dumps UI via `uiautomator dump`, finds the row titled "Быстрое охлаждение" / "Fast cooling", taps it, verifies `checked=true`, and returns HOME; the alert includes a "Cooling: …" line (or failure reason). `RES_FAN_RESTORE=1` (default off) switches back to "Сбалансированное рассеяние тепла" / "Balanced heat dissipation" on recovery. Manual test hook: `RES_FAN_TEST=fast|balanced bash ~/.hermes/scripts/resource_watchdog.sh`.
- Docs RU/EN/HI (`docs/06-cron-and-notifications.md`), READMEs updated (v1.0.6).

### Verified
- Device package `cn.nubia.fan` (system priv-app NBFan) has activities `FanModeChooseActivity`, `GameFanSettingsActivity`, `LiquidCoolingSettingActivity`, service `FanService`; UI "Схема питания" offers "Сбалансированное рассеяние тепла" (checked originally) and "Быстрое охлаждение".
- `RES_FAN_TEST=fast` → `fan_mode fast: ok`, `fan_state_of_mode=0`; `RES_FAN_TEST=balanced` → `fan_mode balanced: ok`, `fan_state_of_mode=1` (original balanced mode restored after tests). `RES_FAN_TEST` requires an unlocked screen and root (`su`); with a secure PIN lock the UI step fails gracefully and the alert still reports the reason.
- `bash -n` OK; `check_docs.py` OK; `secret_scan.py` 0 hits.

## [v1.0.5] — 2026-12-20

Resource watchdog for temperature, battery charge and free memory under load.

### Added
- `scripts/extra/resource_watchdog.sh` + no-agent cron **`resource-watchdog`** (`id a00e4d823ff5`, `*/5 * * * *`, deliver telegram): reads battery via `su -c dumpsys battery` (level/status/temperature), thermal zones (`skin-msm-therm` and max of cpu/cpuss/gpuss/aoss/ddr/nsph*/mdmss/video zones), `/proc/meminfo` (MemAvailable, SwapFree) and helper `/status` (active model, job stage, NPU). Defaults: battery ≥40.0 °C, skin ≥40.0 °C, SoC ≥75.0 °C, MemAvailable <400 MB, battery ≤15% and not charging. Alert includes reason, battery/temps/RAM/model and a recommendation; repeat alert at most once per hour (`RES_COOLDOWN=3600`); one recovery message when normal again; silent otherwise. Thresholds overridable via env (`RES_TEMP_WARN`, `RES_SKIN_WARN`, `RES_SOC_WARN`, `RES_MEM_WARN_MB`, `RES_BATTERY_LOW`, `RES_STATE_FILE`); state in `~/.hermes/.resource_watchdog_state`.
- `scripts/install_termux_files.sh` copies the new script; docs RU/EN/HI (`docs/06-cron-and-notifications.md`) and READMEs updated.

### Verified
- Recovery path tested with a separate state file and relaxed thresholds → prints the "✅ ресурсы в норме" message and removes the state.
- Live run at 15:03 with the active «Мега кодер» model: MemAvailable 251–313 MB (swap free ~6.9 GB), battery 100% (full) 30.5 °C, skin 31.2 °C, max SoC ~37 °C → alert produced; `hermes cron run a00e4d823ff5` → `Ran now: succeeded`, `executions.db`: `completed`, `delivery_outcome=delivered`; state file created. Next run 15:05 (silent during the 1-hour cooldown); recovery notice will be sent automatically once RAM/temperature/battery return to normal.
- `check_docs.py` OK; `secret_scan.py` 0 hits; `bash -n` OK.

## [v1.0.4] — 2026-12-20

Deterministic Telegram file delivery: tool `telegram_send_file`.

### Why
- The v1.0.3 SOUL-only rule was not reliable: after `/new` the model (Qwen3-Coder-30B «Мега кодер») emitted `MEDIA:` lines with invented names (`first.txt`, `second.txt`, `third.txt` — gateway logged `Skipping MEDIA directive path (not found on this host)` and dropped the response), then pasted file contents and claimed "files sent" without any `MEDIA:` tag. GPT-OSS-20B with `reasoning_effort: low` had also ignored the hint earlier.

### Added
- Hermes plugin `scripts/plugin-telegram-send/` (`plugin.yaml`, `__init__.py`) → `~/.hermes/plugins/telegram-send/`, enabled as `telegram-send` in `plugins.enabled`. Registers tool **`telegram_send_file`** (toolset `telegram_send`): accepts `paths` (array of absolute paths) or `path` plus optional `caption`, validates files (exists, non-empty, ≤50 MB), refuses secrets (`.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`, `*.key/*.pem/*.keystore/*.jks/*.p12/*.pfx`, `id_rsa*`), sends real attachments via `hermes send -t telegram "MEDIA:<path>"`, and returns the actual `{"ok": true, "sent": [...], "failed": [...]}`. `telegram_send` added to `platform_toolsets.api_server` (tool works on all platforms; on Telegram it is auto-enabled).
- `SOUL.md` (and `configs/SOUL.example.md`) now requires: on file requests first locate exact paths (`ls`), then call `telegram_send_file` with `paths` (use `tool_search`/`tool_describe` if not listed), report success only on `ok: true`, never invent names or paste contents; `MEDIA:` lines are only a fallback. Existing sessions need `/new`.
- `scripts/install_termux_files.sh` copies the plugin; `configs/config.example.yaml` includes `telegram-send` and `telegram_send`; docs RU/EN/HI (`docs/11-troubleshooting.md`) rewritten for the tool-based fix.

### Verified
- Direct handler test: `{"ok": true, "count": 1, ...}` for `hermes_file_send_test.txt`; secret test `.env` → `refused: secret/key files cannot be sent to chat`.
- End-to-end via gateway API agent: `tool_search` → `tool_describe` → `telegram_send_file({"paths": [...], "caption": ...})` → result `{"ok": true, ...}` (113-byte test file delivered), then `ls` check; response reported real size.
- Real files delivered: `README.md` (953 B), `cve_2026_25262_exploit.py` (764 B), `frp_flag_injection.py` (701 B) — all `ok: true`.
- Gateway restarted (pid 11685), `hermes plugins list` shows `telegram-send enabled`, `hermes tools list --platform telegram|api_server` shows `telegram_send enabled`, Telegram polling connected.
- Morning cron check (2026-12-20): `morning-digest` last ok 09:00:37, `daily-backup` last ok 09:05:53 (archive `hermes-cfg-20261220-090536.tar.gz`, 335 538 B, no secrets), `health-watchdog` and `vpn-keeper` ok; PC pull at 10:00 was skipped because the PC had rebooted and the tablet was not connected by USB — pulled manually at 14:34: `verify: ... members=276 bytes=1097983 OK`.
- `check_docs.py` OK, `secret_scan.py` 0 hits.

## [v1.0.3] — 2026-12-20

Sending created files through Telegram.

### Added
- "File delivery" rule in `~/.hermes/SOUL.md` (and `configs/SOUL.example.md`): when the user asks for a file or the agent created/downloaded files, the final reply must attach them as `MEDIA:/absolute/path/to/file` lines (one per file) instead of pasting contents or only printing the path; secrets (`.env`, keys, keystore) must never be attached. Existing Telegram sessions need `/new` to pick up the new SOUL.
- `docs/11-troubleshooting.md` RU/EN/HI: new section "Бот не присылает созданные файлы" — root cause (model ignores the transport's MEDIA hint), manual `hermes send -t telegram "MEDIA:/abs/path"` check, `/new` requirement, 50 MB bot document limit, API server does not inline non-image MEDIA.

### Verified
- `hermes send -t telegram "… MEDIA:/data/data/com.termux/files/home/.hermes/tmp/hermes_file_send_test.txt"` → `Sent to telegram home channel`, exit code 0 (test file delivered).
- Device `~/.hermes/SOUL.md` 2794 B (md5 `b478f2f3…`), backup `SOUL.md.bak-before-media-rule-20261220` (2092 B, md5 `1b6fa9b7…`).
- `check_docs.py`: 42 markdown files OK.

## [v1.0.2] — 2026-12-20

Speed tuning for Hermes/GPT-OSS-20B (measured A/B on the tablet).

### Changed
- `agent.reasoning_effort: low` added to `~/.hermes/config.yaml` (example in `configs/config.example.yaml`): hidden reasoning tokens on a simple "ок" reply dropped from 336 to 17–38; the `echo tool_ok_123` gateway tool-call test (correct answer) improved from **75.7 s → 41.0 s** on `balanced`. Revert: `hermes config unset agent.reasoning_effort` + gateway restart. Trade-off: complex multi-step tool tasks may reason less; raise to `medium` if quality drops.
- `scripts/hex-server-generic.sh`: `GGML_HEXAGON_POWER_MODE=balanced` → `performance` on the device launcher. Measured on the same GPT-OSS-20B: decode **10.9 tok/s vs 6–8**, cold prefill **409 vs 357 tok/s**, battery 31.3 °C and thermal zone ~42.8 °C after a short test run. Revert to `balanced`/`power_saver` for lower heat/battery use (restart NPU server after editing `/data/local/tmp/hex-server-generic.sh`).
- Warm API timings after both changes: `ок` 2.0 s warm (25.3 s cold first request after restart due to prefill of 8853 prompt tokens); tool-call test 5.7 s warm (41.0 s on `balanced` + `low`, 75.7 s baseline `medium` + `balanced`). The first request after a gateway/llama-server restart is always slower because the KV cache is cold.
- Docs RU/EN/HI: troubleshooting section on slow replies now documents both knobs, measured numbers and rollbacks; README known limitations updated.

## [v1.0.1] — 2026-12-20

Improvement release after the stable v1.0.0 photo-generation stack was restored (experimental photo-editing code was rolled back and is not part of the repo).

### Added
- **VPN keeper** `scripts/extra/vpn_keeper.sh` (no-agent cron `vpn-keeper`, `*/5 * * * *`): checks `tun0` and `https://api.telegram.org/` (`302`); when the tunnel is down and the screen is awake, tries `shadow_auto_connect.sh`, logs to `~/.hermes/logs/vpn_keeper.log`, and reports recovery to Telegram. Stays silent when healthy.
- **Persistent PC tunnel monitor**: `watch_tunnel.py` now accepts `WATCH_HOURS=0` (run forever) and logs even when the console is detached. Example launcher `run_watch_tunnel.cmd` + Task Scheduler task `AstraAILabTunnelWatch` (at logon, `pythonw.exe`).
- **Healthcheck script** `scripts/extra/healthcheck.py`: one-command checklist for tablet (`python healthcheck.py`) or PC after `adb forward` (`python healthcheck.py --pc`); checks helper/NPU/gateway, SD models, vision-proxy, Telegram API, `tun0`, backup freshness and cron jobs.
- **Extended morning digest** (`morning_digest.sh`): VPN `tun0` status, USD/EUR→RUB rates (open.er-api.com), optional weather via `~/.hermes/digest_city.txt` (open-meteo.com, no API key), and backup archive freshness (warning if older than 26 h).
- **Security hardening**:
  - `autostart.sh` installs iptables/ip6tables rules dropping inbound TCP 5555 (ADB) on all non-loopback interfaces, so the helper can still use `127.0.0.1:5555` while Wi-Fi clients cannot reach ADB.
  - `daily_backup.sh` **excludes secrets** (`.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`) plus `*.bak*`, `__pycache__`, `.curator_*`; backup member ownership/permissions fixed before archiving.
  - `backup_pull.py` verification checks the expected files are present and that no secret files leaked into the archive.
- **Cron reliability fix**: shell scripts must keep LF line endings; CRLF caused `$'\r': command not found` in cron. Added `.gitattributes` (`*.sh`, `*.py`, `*.yaml`, `*.yml`, `*.md` = LF), and `install_termux_files.sh` strips CR after copying (`sed -i 's/\r$//'`).
- **Speed / cleanup**: bundled unused Hermes skills disabled and removed (`hermes skills opt-out --remove --yes`, `.no-bundled-skills` marker; 44 skills removed, 22 local skills kept), test junk cleared from `~/.hermes/memories/USER.md`, old test `api_server`/`oneshot`/`tui` sessions pruned from `state.db`.
- `CHANGELOG.md`, trilingual docs updated (RU master, EN, HI).

### Changed
- `daily_backup.sh`: old archives containing secrets deleted; new archives are created without `.env`/keys and verified by `backup_pull.py`.
- `morning_digest.sh`: fixed `tun0` detection on Termux (netlink requires `su -c ip ...`).
- `health_watchdog.sh`: Telegram API check retries twice before alerting; normalized to LF.
- Docs: production cron table, VPN keeper, ADB firewall, backup secrets policy, healthcheck, known limitations.

### Known limitations
- See "Статус и ограничения" / "Status and limitations" in the READMEs. In short: GPT-OSS-20B on the agent is slow (1.5–4 min per Telegram reply); Telegram alerts from the tablet cannot be delivered while the VPN tunnel is down (the watchdog/keeper reports recovery after the tunnel returns); backup archives no longer contain secrets, so `.env`/keys must be stored separately (password manager / encrypted archive); the persistent PC tunnel monitor requires the PC to be on and the tablet connected by ADB.

## [v1.0.0] — 2026-12-19

- Initial public release: tablet guide, GGUF/NPU helper, Hermes Agent setup, Telegram bot via Shadow Link, Vision (Qwen3-VL-2B + proxy swap), local image generation (SD-Turbo/SDXL-Turbo + Real-ESRGAN HQ), cron watchdog/digest/backup, PC backup pull, trilingual docs (RU/EN/HI), docs CI.
