# 06. Cron, रिमाइंडर और नोटिफिकेशन

Hermes का scheduler **gateway के अंदर** चलता है (`hermes gateway run`), अलग daemon की ज़रूरत नहीं है। डेटा `~/.hermes/cron/` में रहता है (`jobs.json`, `executions.db`, `output/`)।

## स्थिति की जाँच

```sh
hermes cron status
hermes cron list
hermes cron doctor
```

`hermes cron status` को `Gateway is running — cron jobs will fire automatically` और ताज़ा `Ticker heartbeat` दिखाना चाहिए। Scheduler का tick लगभग हर मिनट होता है; जिन tasks का समय आ गया है, वे ~1 मिनट के अंदर शुरू हो जाते हैं।

## बिना LLM तुरंत डिलीवरी

```sh
echo "Привет из Termux $(date +%H:%M)" | hermes send -t telegram
# или:
hermes send -t telegram -f /path/to/text.txt
```

`hermes send` `.env` से token और `config.yaml` से platform लेता है, LLM शामिल नहीं होता — डिलीवरी तुरंत होती है। आसान notifications के लिए यह सबसे अच्छा तरीका है।

## No-agent cron (रिमाइंडर/अलर्ट के लिए recommended)

Script को `~/.hermes/scripts/` में रखा जाता है; इसका **stdout एक message के रूप में deliver होता है** (खाली output = कुछ न भेजें)। यह तुरंत काम करता है और NPU नहीं घेरता।

`~/.hermes/scripts/reminder.sh` का उदाहरण:

```sh
#!/bin/sh
echo "Напоминание: проверить бэкап Hermes"
```

```sh
chmod +x ~/.hermes/scripts/reminder.sh
hermes cron create "5m" "ignored" --name reminder-backup \
  --script reminder.sh --no-agent --deliver telegram --repeat 1
```

- `"5m"` — 5 मिनट बाद एक बार run; `every 2h`, cron expressions जैसे `0 9 * * *` आदि supported हैं।
- `--repeat 1` — एक बार की task; पूरी होने के बाद यह `hermes cron list` से गायब हो जाती है।
- `--deliver telegram` — `TELEGRAM_HOME_CHANNEL` में; `telegram:<chat_id>` या `local` भी दे सकते हैं।
- History/results देखने के लिए: `hermes cron runs <job_id>` या `sqlite3 ~/.hermes/cron/executions.db "select job_id,status,delivery_outcome,started_at,finished_at from executions order by rowid desc limit 5"` (sqlite3 न हो तो Python `sqlite3` इस्तेमाल करें)।

व्यवहार में जाँचा हुआ no-agent उदाहरण — [`scripts/extra/health_watchdog.sh`](../../scripts/extra/health_watchdog.sh) (सब ठीक हो तो चुप रहता है)। हमारे test में no-agent task <1 s में पूरी हुई, `status=completed`, `delivery_outcome=delivered`।

## Agent वाली cron task

अगर task को agent (tools वाले LLM) से करवाना हो:

```sh
hermes cron create "2m" "Напиши в чат ровно одну строку: Проверка cron-агента прошла." \
  --name cron-agent-test --deliver telegram --repeat 1
```

- हमारे test में ऐसी task **~107 s** में पूरी हुई (GPT-OSS-20B), `completed`, `delivered`।
- Model/provider fix कर सकते हैं: `--model`, `--provider`, `--reasoning-effort`; speed के लिए हल्का model/कम context — पर tool quality का ध्यान रखें।
- Agent हमेशा simple prompt नहीं मानता: दूसरे test में («2 मिनट बाद reminder बनाओ» की request पर) GPT-OSS ने 314 s और 18 API calls में बेकार नाम वाली task बनाई, फिर गलत command `hermes telegram send` (सही है — `hermes send -t telegram`) के साथ `telegram-reminder` skill बनाने की कोशिश की। नतीजा: **reminders के लिए no-agent cron या `hermes send` इस्तेमाल करें, agent नहीं**।

## उपयोगी उदाहरण

- **रोज़ 9:00 बजे daily summary/reminder**:

```sh
hermes cron create "0 9 * * *" "ignored" --name morning-reminder \
  --script morning.sh --no-agent --deliver telegram
```

- **हर घंटे जाँचें कि gateway/tunnel ज़िंदा है** (no-agent script `curl -m 3 http://127.0.0.1:9120/status` check करता है और सब ठीक हो तो चुप रहता है):

```sh
#!/bin/sh
# ~/.hermes/scripts/watchdog.sh
curl -s -m 4 http://127.0.0.1:9120/status | grep -q '"gateway": 200' || echo "Hermes helper/gateway недоступен $(date +%H:%M)"
```

```sh
hermes cron create "every 15m" "ignored" --name watchdog --script watchdog.sh --no-agent --deliver telegram
```

- **हटाना/pause करना**:

```sh
hermes cron pause <job_id>
hermes cron resume <job_id>
hermes cron cancel <job_id>    # остановить текущий запуск
hermes cron remove <job_id>
```

## हमारी चालू cron jobs (19–20.12.2026 को लगाई गईं)

Scripts `~/.hermes/scripts/` में रहते हैं; नमूना copies `scripts/extra/` में हैं (`health_watchdog.sh`, `morning_digest.sh`, `daily_backup.sh`, `vpn_keeper.sh`):

- **health-watchdog** (`id 289d7574f340`, `every 15m`, no-agent): helper 9120 (`gateway=200`, `npu_health`, कोई deploy न चल रहा हो), `/sd/status` (`ready`), vision-proxy 8083 (`"proxy": true`) और `https://api.telegram.org/` (302 अपेक्षित; fail पर दो बार retry, ताकि WARP का छोटा drop झूठा alarm न बनाए) जाँचता है। सब ठीक हो तो चुप रहता है; दिक्कत पर Telegram में `⚠️ Astra Lab watchdog HH:MM: ...` भेजता है।
- **morning-digest** (`id f1c21b969e97`, `0 9 * * *`, no-agent): सुबह की summary — active model और ctx, gateway/NPU, खाली RAM, SD models की readiness, gallery में images की संख्या, vision proxy, Telegram API की पहुँच, `tun0` की स्थिति, **battery/charge** (`su -c 'dumpsys battery'`: प्रतिशत, charging/discharging/full status, तापमान, charge हो रहा है या नहीं) और **cooling mode** (`settings get system fan_state_of_mode`: fast/balanced), USD/EUR→RUB rate (open.er-api.com), मौसम (अगर `~/.hermes/digest_city.txt` में शहर दिया हो, जैसे `Москва`; open-meteo.com, बिना key), और आख़िरी backup की ताज़गी (26 घंटे से पुराना हो तो warning)। 09:00 (MSK) पर Telegram में delivery। Termux से `/sys/class/power_supply` सीधा पढ़ना root के बिना denied है — इसलिए `su -c dumpsys battery` इस्तेमाल होता है।
- **daily-backup** (`id af38376cd2d6`, `5 9 * * *`, no-agent): local archive `~/.hermes/backups/hermes-cfg-YYYYMMDD-HHMMSS.tar.gz` (scripts, skills, plugins, `config.yaml`, `memories`, `model_labels.json`, `cron/jobs.json`, `boot-runner.sh`, `npu-active.conf`, `SOUL.md`; mode 600; models/logs/images के बिना), आख़िरी 7 archives रखता है। **Secrets archive में नहीं जाते:** `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt` excluded हैं (साथ ही `*.bak*`, `__pycache__`, `.curator_*`) — इन्हें अलग से रखें (password manager/encrypted archive)। शुरू होते ही Telegram पर notification «🗄️ Автобэкап Hermes: начал формирование бэкапа…» भेजता है; सफल होने पर फिर चुप रहता है, fail पर Telegram और `~/.hermes/logs/backup.log` में लिखता है।
- **vpn-keeper** (`id 440724478d57`, `*/5 * * * *`, no-agent): `tun0` और `https://api.telegram.org/` (302) जाँचता है; fail पर, अगर screen awake है, `shadow_auto_connect.sh` (UI fallback) से Shadow Link दोबारा connect करने की कोशिश करता है, `~/.hermes/logs/vpn_keeper.log` में लिखता है, और ठीक होने पर Telegram में एक छोटा message भेजता है। VPN बंद रहने तक tablet से Telegram alerts जाना संभव नहीं — recovery message tunnel लौटने पर आता है।
- **resource-watchdog** (`id a00e4d823ff5`, `*/5 * * * *`, no-agent, script [`scripts/extra/resource_watchdog.sh`](../../scripts/extra/resource_watchdog.sh)): load के समय resources पर नज़र — battery तापमान (`dumpsys battery`, सीमा 40.0 °C), skin (`skin-msm-therm`, 40.0 °C), max SoC (cpu/gpuss/aoss/ddr zones, 75.0 °C), खाली RAM (<400 MB) और charge (≤15% और charge न हो रहा हो)। सीमा पार होने पर Telegram में alert भेजता है — कारण, battery/तापमान/RAM/active model और सलाह; दोबारा alert एक घंटे में अधिकतम एक बार (`RES_COOLDOWN=3600`), सामान्य होने पर एक message «✅ ресурсы в норме»। सब ठीक हो तो चुप। Thresholds env से बदल सकते हैं (`RES_TEMP_WARN`, `RES_SKIN_WARN`, `RES_SOC_WARN`, `RES_MEM_WARN_MB`, `RES_BATTERY_LOW`, `RES_STATE_FILE`)। 20.12 को जाँचा: «Мега кодер» पर RAM 251–313 MB होने पर alert delivered (`delivery_outcome=delivered`), state `~/.hermes/.resource_watchdog_state` में।
  - **तापमान पर auto-cooling:** अगर कारण temperature है (battery ≥40.0 °C, skin ≥40.0 °C या SoC ≥75.0 °C), तो watchdog (`RES_FAN_LAUNCH=1`, default) screen wake करता है, system cooling fan app `cn.nubia.fan` खोलता है (`am start -a cn.nubia.fan.action.FAN_MODE_CHOOSE_ACTIVITY`), `uiautomator dump` से «Быстрое охлаждение» / «Fast cooling» row ढूँढकर tap करता है, `checked=true` जाँचता है और HOME पर लौटता है; alert में «Охлаждение: …» line आती है। Fan actions 1-घंटे के alert cooldown से स्वतंत्र हैं: अगर cooldown सक्रिय हो (जैसे RAM alert के बाद) और temperature सीमा पार करे, तो watchdog तुरंत «Fast cooling» चालू करता है और छोटा temperature notice भेजता है। Default `RES_FAN_RESTORE=1`: temperature सामान्य होते ही (battery/skin <40 °C और SoC <75 °C) watchdog «Сбалансированное рассеяние тепла» / «Balanced heat dissipation» पर लौटाता है — भले RAM अभी भी सीमा से नीचे हो; `RES_FAN_RESTORE=0` auto-restore बंद करता है। Manual test: `RES_FAN_TEST=fast|balanced bash ~/.hermes/scripts/resource_watchdog.sh`. ध्यान दें: root (`su`) और unlocked screen चाहिए (PIN/password lock हो तो UI switch नहीं होगा — alert failure reason के साथ फिर भी आएगा); 20.12 को जाँचा: `RES_FAN_TEST=fast` → `fan_state_of_mode=0`, `balanced` → `fan_state_of_mode=1`।

> ⚠️ **Line endings:** `~/.hermes/scripts/` की shell scripts में **LF** होना चाहिए, CRLF नहीं। अगर script CRLF working copy से tablet पर पहुँचे (जैसे Windows से edit की file का `adb push`), तो cron code 2 से fail होता है: `health_watchdog.sh: строка 7: $'\r': команда не найдена`. उपाय: `sed -i 's/\r$//' ~/.hermes/scripts/*.sh`, फिर `bash -n ~/.hermes/scripts/*.sh` और `hermes cron run <job_id>`। Repo में LF `.gitattributes` से लागू है, और `install_termux_files.sh` copy करते समय CR हटा देता है।

देखें/बदलें: `hermes cron list`, `hermes cron runs <id>`, `hermes cron pause|resume|remove <id>`। Scripts हाथ से भी चला सकते हैं: `bash ~/.hermes/scripts/health_watchdog.sh` आदि। इस build में `--timezone Europe/Moscow` उपलब्ध नहीं हो सकता (zoneinfo में tzdata नहीं) — system timezone (UTC+3) इस्तेमाल होता है।

## सीमाएँ

- Scheduler gateway के अंदर रहता है: अगर gateway बंद है/क्रैश हो गया है, तो tasks तब तक नहीं चलेंगे जब तक वह फिर से शुरू न हो। `cron.catch_up_missed`/`--catch-up` तय करते हैं कि लौटने पर miss हुए runs के साथ क्या होगा।
- Timezone system का होता है (हमारी configuration में UTC+3, Europe/Moscow); `--timezone` से set कर सकते हैं।
- `gateway.log` और `executions.db` में समय local है; Shadow Link के diagnostic log में UTC।
