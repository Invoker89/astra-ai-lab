# 10. Monitoring, diagnostics और backup

## "सब कुछ ज़िंदा है या नहीं" की तुरंत जाँच (`adb forward` के बाद PC से)

| जाँच | Command | अपेक्षित |
|---|---|---|
| helper 9120 | `curl -s http://127.0.0.1:19120/status` | `"ok": true`, `active.alias`, `gateway: 200`, `npu_health: true` |
| LLM NPU 8080 | `curl -s http://127.0.0.1:18080/health` | `{"status":"ok"}` |
| Hermes API 8642 | `curl -s http://127.0.0.1:18642/health` | `200` |
| vision-proxy 8083 | `curl -s http://127.0.0.1:18083/v1/models` | models की list, `qwen3-vl-2b-instruct` |
| SD helper | `curl -s http://127.0.0.1:19120/sd/status` | `ready: true`, `models[].ready` |
| VPN के ज़रिए Telegram API | `adb shell "curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/"` | `302 ~0.3s` |
| Tunnel / `tun0` | `adb shell "ip -o addr show tun0"` | `tun0` वाली line |

एक ही command: `python scripts/extra/healthcheck.py` (tablet पर Termux में) या `python scripts/extra/healthcheck.py --pc` (PC पर `adb forward` के बाद) — `[OK]/[FAIL]/[WARN]` checklist छापता है और code 0/1 लौटाता है (helper/NPU/gateway, SD models, vision-proxy, Telegram API, `tun0`, backup की ताज़गी, cron jobs)।

Port forwarding:

```sh
adb forward tcp:19120 tcp:9120
adb forward tcp:18080 tcp:8080
adb forward tcp:18642 tcp:8642
adb forward tcp:18083 tcp:8083
adb forward tcp:18084 tcp:8084
```

> adb server/PC restart के बाद forwarding reset हो जाती है — इन्हें autostart में जोड़ें या monitoring से पहले दोबारा चलाएँ।

## Logs

| File (Termux में `~/.hermes/logs/`) | अंदर क्या है |
|---|---|
| `gateway.log` | Hermes का start/restart, Telegram polling, replies (`response ready: ... time=... api_calls=...`), cron, errors |
| `npu-helper.log` | models deploy, switches, vision acquire/release, SD tasks |
| `vision-proxy.log` | `vlm not running -> helper /vision/acquire`, `acquire done in ...s`, `vlm request done in ...s`, `release ok=True in ...s` |
| `model-switch.log` | planned/completed model switches |
| `sd-gen-*.log` | किसी खास generation का `sd-cli-vkhex` log (errors `[E]`, device lost आदि) |
| `errors.log`, `agent.log` | tool/agent errors |

Device पर (root):
- Shadow Link का diagnostic log: `/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt` (देखें [09](09-shadow-link-and-network.md));
- NPU server के logs: `/data/local/tmp/hexserver.log` (main LLM), `/data/local/tmp/vision-npu.log` (VLM)।

याद रखें: `gateway.log` में समय local है, Shadow Link के diagnostic log में UTC।

## Background tunnel और gateway monitor: `watch_tunnel.py`

[`scripts/watch_tunnel.py`](../../scripts/watch_tunnel.py) PC पर चलता है। हर 25 s में helper (`http://127.0.0.1:19120/status`) को poll करता है, device पर `tun0` जाँचता है और बदलाव `tunnel_watch.log` में लिखता है। `gateway != 200` या `tun0` गायब होने पर Shadow Link के diagnostic log की copy (`nova_diag_<дата>.txt`) script के पास save करता है।

चलाने से पहले:

```sh
adb forward tcp:19120 tcp:9120
# при необходимости:
# $env:ADB_SERIAL = "..."   (Windows PowerShell)  /  export ADB_SERIAL=... (bash)
python scripts/watch_tunnel.py
```

Environment variables: `ADB_PATH`, `ADB_SERIAL`, `HELPER_STATUS_URL`, `SHADOW_LINK_DIAG`, `WATCH_LOG`, `WATCH_HOURS` (default 4 घंटे; `0` = बिना रुके हमेशा)। Log line का उदाहरण:

```
[2026-12-19 13:33:57] state gw=200 npu=False active=qwen3-... job=waiting tun=True mem=6.99GB
[2026-12-19 13:34:47] state gw=200 npu=True active=gpt-oss-20b-mxfp4 job=gateway tun=True mem=5.24GB
[2026-12-19 13:41:30] state gw=0 npu=True active=gpt-oss-20b-mxfp4 job=gateway tun=True mem=5.42GB
[2026-12-19 13:41:30] diagnostic snapshot saved: ...\nova_diag_134130.txt
```

Model बदलते समय/gateway restart होते समय थोड़ी देर का `gw=0` normal है। असली signal है `tun=False` या `gw=0` जो 1–2 मिनट में वापस न आए।

**PC पर स्थायी monitor:** launcher का उदाहरण — [`scripts/extra/run_watch_tunnel.example.cmd`](../../scripts/extra/run_watch_tunnel.example.cmd) (`watch_tunnel.py` के पास copy करें, जैसे `monitor` folder में; `WATCH_HOURS=0`, `adb forward tcp:19120 tcp:9120`, और `pythonw.exe` बिना console window)। Windows Task Scheduler में task **`AstraAILabTunnelWatch`** बनाया गया है (trigger "at logon", hidden, execution time limit नहीं, failure पर restart) — यह `watch_tunnel.py` को लगातार चलाए रखता है और `monitor\tunnel_watch.log` लिखता है। 19.12.2026 को जाँचा: task `Running`, `pythonw.exe` ज़िंदा, पहली entries `monitor started` / `state gw=200 npu=True active=gpt-oss-20b-mxfp4 job=None tun=True mem=5.52GB`।

## Boot-loop से सुरक्षा: `bootloop_guard.py`

जोखिम भरे model/context बदलाव से पहले:

```sh
python scripts/bootloop_guard.py --safe-conf safe_npu_active.conf --safe-mark Qwen3-30B-A3B-Instruct-2507
```

देखें [03](03-models-and-npu-helper.md)। safe config (GPT-OSS-20B या Qwen3-30B) और ADB से अंदर जाने का तरीका पास रखें।

## Backup

### क्या ज़रूर backup करें

- `~/.hermes/scripts/` — `npu-helper.py`, `vision-proxy.py`, `autostart.sh`, `boot-runner.sh` आदि;
- `~/.hermes/skills/model-control/`, `~/.hermes/plugins/image_gen/local-sd/`;
- `~/.hermes/config.yaml` और `.env` — **secret** (सिर्फ़ सुरक्षित जगह/encrypted archive में रखें; public git में नहीं);
- `~/.hermes/cron/jobs.json` (schedules), चाहें तो `model_labels.json`, `api_server_key.txt`;
- PC पर `scripts/*` और `/data/local/tmp/npu-active.conf`, `hex-server-generic.sh`, `start/stop-vlm-npu.sh`, `99-hermes-autostart.sh`;
- Shadow Link APK/Hermes app की builds (अगर इस्तेमाल करते हैं); keystore — अलग से और सुरक्षित जगह पर।

### जो आम तौर पर बार-बार के backup से छोड़ देते हैं (बड़ा/दोबारा हासिल हो सकने वाला)

`~/.hermes/models/` (GGUF), `~/.hermes/vision/` (VLM), `~/.hermes/llama-cpu/`, `~/.hermes/sd/` (safetensors, RealESRGAN, binaries), `~/.hermes/cache/`, `~/.hermes/images/`, `~/.hermes/logs/`, `~/.termux` (अगर ज़रूरत हो तो settings को छोड़कर)।

### Archive का उदाहरण (Termux)

```sh
cd ~
tar czf ~/storage/downloads/hermes-cfg-$(date +%Y%m%d-%H%M).tar.gz \
  .hermes/scripts .hermes/skills .hermes/plugins .hermes/config.yaml .hermes/.env \
  .hermes/model_labels.json .hermes/cron/jobs.json .hermes/boot-runner.sh \
  .hermes/api_server_key.txt 2>/dev/null
```

पूरा «post-root» backup (`post-root-backup.tar.gz` जैसा): बड़ी directories के बिना `.hermes` + `.termux` (चाहें तो) — कुछ दर्जन MB। Archive के अंदर `.env`/`config.yaml`/keys को secret मानें। नीचे वाला रोज़ का auto-backup secrets को जानबूझकर **शामिल नहीं** करता (`.env`, `*_key.txt`, `*_token.txt`) — इन्हें अलग रखें (password manager या encrypted archive)।

PC से `adb exec-out su -c 'tar ...' > backup.tar.gz` से ले सकते हैं या `adb pull` से copy कर सकते हैं।

### Reset/reinstall के बाद restore का क्रम

1. Termux (F-Droid/GitHub) + packages + battery permissions; चाहें तो NPU/autostart के लिए root (Magisk)।
2. Hermes Agent install करें ([04](04-hermes-agent.md)); `hermes --version` जाँचें।
3. `llama.cpp` b13721, `npu-active.conf`, start scripts deploy करें; GGUF models download करें।
4. `~/.hermes` restore करें (scripts, config, .env, skills, plugins, cron); permissions set करें `chmod 600 ~/.hermes/.env`.
5. Helper dependencies install करें: Hermes venv के Python packages (telegram आदि — देखें [05](05-telegram-bot.md)), `vision-proxy.py`, ज़रूरत हो तो Vision ([07](07-vision.md)) और SD ([08](08-image-generation.md)) models।
6. Images इस्तेमाल करते हैं तो `image_gen/local-sd` plugin enable करें; gateway restart करें।
7. `api.telegram.org` के लिए Shadow Link/LinkNET (VPN) setup करें, `curl` → `302` जाँचें।
8. Services चलाएँ (helper 9120 → vision-proxy 8083 → gateway) और इस document की शुरुआत वाली checklist जाँचें। Autostart के लिए — `99-hermes-autostart.sh` + `boot-runner.sh`।

### Cron से automatic backup (वैकल्पिक)

Hermes में no-agent task उदाहरण के लिए रोज़ एक बार configs को `~/storage/downloads/` में रख सकती है; या Termux में schedule पर simple shell script। Secrets वाले archives बिना encryption के public chats/clouds में न भेजें।

### हमारा चालू ऑटो-बैकअप (tablet + PC + OneDrive)

- **Tablet:** cron `daily-backup` (`id af38376cd2d6`) रोज़ **09:05 MSK** पर `~/.hermes/scripts/daily_backup.sh` चलाता है। शुरू में यह तुरंत Telegram पर «🗄️ Автобэкап Hermes: начал формирование бэкапа (DD.MM HH:MM)» भेजता है, फिर `~/.hermes/backups/hermes-cfg-YYYYMMDD-HHMMSS.tar.gz` बनाता है (mode 600; scripts, skills, plugins, `memories`, `config.yaml`, `model_labels.json`, `cron/jobs.json`, `boot-runner.sh`, `npu-active.conf`, `SOUL.md`; models/logs/images और `*.bak*`/`__pycache__` के बिना), आख़िरी 7 archives रखता है। **Secrets शामिल नहीं:** `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt` archive में कभी नहीं जाते (archiving से पहले ownership Termux user पर set होती है)। सफल होने पर चुप; fail पर Telegram और `~/.hermes/logs/backup.log` में लिखता है।
- **PC:** [`scripts/extra/backup_pull.py`](../../scripts/extra/backup_pull.py) ADB से tablet की नई archives `backup-20261217-post-root/tablet-autobackups/` (OneDrive folder) में खींचता है और आख़िरी archive की जाँच करता है (`tarfile`: `config.yaml`, `scripts/npu-helper.py`, `cron/jobs.json`, `SOUL.md`, non-zero data size, और secret files `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt` की **अनुपस्थिति**; leak मिलने पर `SECRETS FOUND` और exit code 1)। tablet connected न हो तो चुपचाप code 0 से बाहर आ जाता है।
- Windows Task Scheduler में task **`AstraAILabPullBackups`** रोज़ **10:00** पर (tablet backup के बाद) `backup_pull.py --dest ".../backup-20261217-post-root/tablet-autobackups"` चलाता है। हाथ से: `python scripts/extra/backup_pull.py --dest "<folder>"`.
- 19–20.12.2026 को जाँचा: `.env` वाले पुराने archives हटा दिए गए; नया archive `hermes-cfg-20261219-235149.tar.gz` (1,125,597 B, 621 members, ~3.62 MB uncompressed) `backup_pull.py` में पास हुआ — `verify: ... OK`, अंदर कोई secret नहीं; साफ़ directory में restore भी जाँचा गया (ज़रूरी files मौजूद, `.env` गायब) — देखें [12](12-scripts-runbook.md)।
