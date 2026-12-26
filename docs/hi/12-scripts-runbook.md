# 12. Scripts की install, run और use का order (runbook)

यह document एक ही जगह सारी जानकारी देने वाला cheat-sheet है: **कौन सा script कहाँ रखना है, किसकी तरफ़ से चलाना है, किस order में चलाना है और कैसे check करना है**। हर component की details संबंधित chapters में हैं।

## 0. कौन कहाँ काम करता है

| कहाँ | कौन | क्या चलाता है |
|---|---|---|
| Tablet, Termux (u0_a486) | Termux user | `npu-helper.py` (9120), `vision-proxy.py` (8083), Hermes (`hermes gateway run`, 8642/Telegram/cron), `model_control.py`, `restart_gateway.py`, `chat_api.py`, `hermes send` |
| Tablet, `su` (root) / `/data/local/tmp` | root/shell | `hex-server-generic.sh` (8080 पर LLM), `start-vlm-npu.sh` / `stop-vlm-npu.sh` (8084 पर VLM), `/data/local/tmp/sd-hex/run-job.sh` (NPU पर experimental SD), `99-hermes-autostart.sh` (Magisk service.d) |
| PC | PC user + `adb` | `watch_tunnel.py`, `bootloop_guard.py`, `t_sd_api.py`, `restart_gateway.py` (tablet पर copy होता है), `adb forward` tunnel |

`scripts/` के scripts tablet पर "सीधे repository से" नहीं चलते: इन्हें एक बार बताई गई जगहों पर copy करना पड़ता है (`adb push` + `su -c cp/chown/chmod` या Termux में `cp`)।

## 1. पहली बार install — steps का order

### Step 1. Tablet की तैयारी (scripts के बिना)
Root/Magisk, F-Droid/GitHub से Termux, packages, battery, Shadow Link (LinkNET/WARP) — देखें [02](02-tablet-and-termux.md), [09](09-shadow-link-and-network.md)।

### Step 2. Hermes Agent
```sh
bash scripts/hermes-install.sh          # выполнить в Termux (или скопировать на планшет и запустить оттуда)
hermes --version                         # ожидаем 0.23.x
```
इसके बाद `hermes setup` / `~/.hermes/config.yaml` और `~/.hermes/.env` — देखें [04](04-hermes-agent.md), [05](05-telegram-bot.md)। **Gateway अभी शुरू न करें** (पहले NPU/helper), या शुरू करें और बाद में `restart_gateway.py` से restart करें।

### Step 3. NPU engine और model (root)
1. `/data/local/tmp/llama-b13721/` और libraries (libcdsprpc, OpenCL) deploy करें — [03](03-models-and-npu-helper.md)।
2. Active model की config रखें:
   ```sh
   adb push configs/npu-active.example.conf /data/local/tmp/npu-active.conf
   adb shell su -c 'chmod 644 /data/local/tmp/npu-active.conf'
   ```
   (`MODEL` को `~/.hermes/models/` में असली `.gguf` path से बदलें)।
3. Launcher और VLM scripts copy करें:
   ```sh
   adb push scripts/hex-server-generic.sh scripts/start-vlm-npu.sh scripts/stop-vlm-npu.sh /data/local/tmp/
   adb shell su -c 'chmod 755 /data/local/tmp/hex-server-generic.sh /data/local/tmp/start-vlm-npu.sh /data/local/tmp/stop-vlm-npu.sh'
   ```
4. LLM शुरू करके check करें:
   ```sh
   adb shell su -c 'sh /data/local/tmp/hex-server-generic.sh'
   adb shell 'curl -s http://127.0.0.1:8080/health'   # {"status":"ok"}
   ```
   Log: `/data/local/tmp/hexserver.log`.

### Step 4. npu-helper और model-control skill (Termux)
1. Helper copy करें:
   ```sh
   # с ПК:
   adb push scripts/npu-helper.py /data/local/tmp/npu-helper.py
   # на планшете в Termux:
   cp /data/local/tmp/npu-helper.py ~/.hermes/scripts/npu-helper.py
   chmod 700 ~/.hermes/scripts/npu-helper.py
   ```
2. Skill copy करें:
   ```sh
   mkdir -p ~/.hermes/skills/model-control
   cp /data/local/tmp/model_control.py /data/local/tmp/SKILL.md ~/.hermes/skills/model-control/  # файлы предварительно push-нуть с ПК
   ```
3. Helper शुरू करें (Termux):
   ```sh
   setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &
   curl -s http://127.0.0.1:9120/status        # ok:true, gateway/npu/gateway поля
   ```
   PC से: `adb forward tcp:19120 tcp:9120` → `curl -s http://127.0.0.1:19120/status`.
4. Slot control check करें:
   ```sh
   $PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py slots
   $PREFIX/bin/python ~/.hermes/skills/model-control/model_control.py status
   ```
   Switch सिर्फ़ `switch "<slot>"` से करें (45 s का delay, फिर NPU और gateway का restart)। Risky model से पहले — `bootloop_guard.py` (नीचे देखें)।

### Step 5. Vision (optional)
1. VLM models `~/.hermes/vision/` में download करें — [07](07-vision.md)।
2. Proxy शुरू करें (Termux, helper के बाद):
   ```sh
   setsid nohup python ~/.hermes/scripts/vision-proxy.py >> ~/.hermes/logs/vision-proxy.log 2>&1 < /dev/null &
   curl -s http://127.0.0.1:8083/v1/models
   ```
3. Tool से check करें: `python /data/local/tmp/test_vision_tool.py` (Hermes venv के ज़रिए) — देखें [07](07-vision.md)।

### Step 6. Image generation (optional)
1. `~/.hermes/sd/` deploy करें (binary, models, Real-ESRGAN, `vk/`) — [08](08-image-generation.md)।
2. Helper restart करें (`sd/` बदलने के बाद): `pkill -f npu-helper.py`, फिर दोबारा शुरू करें (जैसे Step 4 में)।
3. Plugin install करें:
   ```sh
   # скопировать scripts/plugin-local-sd/{plugin.yaml,__init__.py} в ~/.hermes/plugins/image_gen/local-sd/
   hermes config set image_gen.provider local-sd
   # добавить "image_gen/local-sd" в plugins.enabled в config.yaml (вручную/через ruamel, если hermes plugins enable падает на git)
   ```
4. Gateway restart करें (Step 7 देखें) और check करें:
   ```sh
   curl -s http://127.0.0.1:9120/sd/status     # ready:true
   hermes plugins list | grep -A1 local-sd       # enabled
   # тест инструмента Hermes:
   $PREFIX/lib/hermes-agent/venv/bin/python /data/local/tmp/test_image_tool.py "red apple, studio light" square
   ```

### Step 7. Hermes gateway (Termux)
```sh
setsid nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 < /dev/null &
# проверка:
curl -s http://127.0.0.1:8642/health
grep -a 'Connected to Telegram' ~/.hermes/logs/gateway.log | tail -n 1
echo "Тест" | hermes send -t telegram
```
`.env`/`config.yaml`/plugins में किसी भी बदलाव के बाद [`restart_gateway.py`](../../scripts/restart_gateway.py) इस्तेमाल करें: इसे tablet पर copy करें (`adb push scripts/restart_gateway.py /data/local/tmp/`) और Termux में `python /data/local/tmp/restart_gateway.py` चलाएँ — यह पुराने gateway के बंद होने का इंतज़ार करेगा, नया शुरू करेगा और health दिखाएगा (लगभग 20–60 s में 200 की उम्मीद है)।

### Step 8. Reboot के बाद autostart (root)
1. `boot-runner`: [`scripts/boot-runner.example.sh`](../../scripts/boot-runner.example.sh) को `~/.hermes/boot-runner.sh` में copy करें (Termux, chmod 755) — यह NPU server, helper, vision-proxy और gateway शुरू करता है।
2. `99-hermes-autostart.sh`: इसे `/data/adb/service.d/` में copy करें (root, chmod 755) — देखें [02](02-tablet-and-termux.md)।
3. Reboot के बाद logs check करें: `/data/local/tmp/hermes-boot-service.log`, `~/.hermes/logs/boot-runner.log`, `~/.hermes/logs/autostart.log`।

## 2. Reboot के बाद start होने का order

1. Android boot हुआ → Shadow Link ने VPN शुरू किया (LinkNET/WARP; `tun0` check करें)।
2. Magisk service.d → `99-hermes-autostart.sh` → `boot-runner.sh`:
   1) `termux-wake-lock`;
   2) (optional) `su -c 'sh /data/local/tmp/hex-server-generic.sh'` → `8080/health` का इंतज़ार;
   3) `npu-helper.py` (9120);
   4) `vision-proxy.py` (8083);
   5) `hermes gateway run` (8642; Telegram + cron).
3. Check: `curl 127.0.0.1:9120/status` → `ok`, `gateway: 200`, `npu_health: true`; `grep 'Connected to Telegram' gateway.log` ताज़ा हो।

## 3. रोज़ाना के scenarios

| Scenario | क्या करें |
|---|---|
| Model बदलना | `model_control.py switch "<slot>"` → 45 s + 1–2 min इंतज़ार करें (NPU + gateway restart होते हैं) → `/status` और log में Telegram polling check करें। Risky model — `bootloop_guard.py` के नीचे |
| सिर्फ़ gateway restart करना | `python /data/local/tmp/restart_gateway.py` (Termux) |
| Helper restart करना | `pkill -f '/npu-helper.py'; setsid nohup python ~/.hermes/scripts/npu-helper.py >> ~/.hermes/logs/npu-helper.log 2>&1 < /dev/null &` |
| NPU-LLM restart करना | `su -c 'sh /data/local/tmp/hex-server-generic.sh'`; check `curl 127.0.0.1:8080/health` |
| Reminder/notification | `echo "текст" \| hermes send -t telegram` या no-agent cron (`hermes cron create ... --script ... --no-agent --deliver telegram`) — देखें [06](06-cron-and-notifications.md) |
| Image generation check करना | `curl 127.0.0.1:9120/sd/status`; PC से `python scripts/extra/t_sd_api.py 512 512 "prompt"`; error पर — `~/.hermes/logs/sd-gen-*.log` |
| Vision check करना | `curl 127.0.0.1:8083/v1/models`; test `test_vision_tool.py` (Hermes venv में) |
| Tunnel monitoring (PC) | `adb forward tcp:19120 tcp:9120`, फिर `python scripts/watch_tunnel.py` (log `tunnel_watch.log`, failure पर diagnostic snapshots; `WATCH_HOURS=0` — लगातार, task `AstraAILabTunnelWatch`) |
| एक command में healthcheck | टैबलेट पर: `python scripts/extra/healthcheck.py`; PC पर `adb forward` के बाद: `python scripts/extra/healthcheck.py --pc` |
| VPN keeper हाथ से | `bash ~/.hermes/scripts/vpn_keeper.sh; echo rc=$?` (सब ठीक हो तो चुप, log `~/.hermes/logs/vpn_keeper.log`; cron `vpn-keeper` हर 5 मिनट) |
| Dial-over/Hermes API test | `python /data/local/tmp/chat_api.py "привет"` (या prompt वाली file का path) |

## 4. Helper scripts और उनकी जगह

| Script | कहाँ रखें | कौन/किससे चलाता है | कब |
|---|---|---|---|
| [`scripts/hermes-install.sh`](../../scripts/hermes-install.sh) | कोई भी Termux directory | `bash hermes-install.sh` (Termux) | Hermes install करते समय एक बार |
| [`scripts/hex-server-generic.sh`](../../scripts/hex-server-generic.sh) | `/data/local/tmp/` | `su -c 'sh ...'` या boot-runner | NPU (8080) पर LLM का start/restart |
| [`scripts/npu-helper.py`](../../scripts/npu-helper.py) | `~/.hermes/scripts/` | `python ...` (Termux, background में) | NPU server के बाद; हमेशा |
| [`scripts/model-control/model_control.py`](../../scripts/model-control/model_control.py) + `SKILL.md` | `~/.hermes/skills/model-control/` | `$PREFIX/bin/python ... slots/status/switch` या agent का skill | model बदलना, slots देखना |
| [`scripts/start-vlm-npu.sh`](../../scripts/start-vlm-npu.sh) / [`stop-vlm-npu.sh`](../../scripts/stop-vlm-npu.sh) | `/data/local/tmp/` | helper/vision-proxy अपने आप; हाथ से `su -c 'sh ...'` | NPU (8084) पर Vision; debugging के लिए हाथ से |
| [`scripts/vision-proxy.py`](../../scripts/vision-proxy.py) | `~/.hermes/scripts/` | `python ...` (Termux, background में) | helper के बाद; Vision के दौरान हमेशा |
| [`scripts/plugin-local-sd/`](../../scripts/plugin-local-sd/) | `~/.hermes/plugins/image_gen/local-sd/` | Hermes खुद load करता है (plugin) | SD models install करने के बाद; config में enable होता है |
| [`scripts/restart_gateway.py`](../../scripts/restart_gateway.py) | `/data/local/tmp/` या `~/.hermes/scripts/` | `python ...` (Termux) | config/.env/plugins में बदलाव के बाद |
| [`scripts/boot-runner.example.sh`](../../scripts/boot-runner.example.sh) | `~/.hermes/boot-runner.sh` | `99-hermes-autostart.sh` (root → run-as Termux) | हर boot पर |
| [`scripts/99-hermes-autostart.sh`](../../scripts/99-hermes-autostart.sh) | `/data/adb/service.d/` | Magisk service.d (root) | हर boot पर |
| [`scripts/watch_tunnel.py`](../../scripts/watch_tunnel.py) | PC | `python scripts/watch_tunnel.py` | background monitoring (चाहें तो) |
| [`scripts/bootloop_guard.py`](../../scripts/bootloop_guard.py) | PC | `python scripts/bootloop_guard.py --safe-conf ... --safe-mark ...` | risky model switch से पहले |
| [`scripts/extra/t_sd_api.py`](../../scripts/extra/t_sd_api.py) | PC (`adb forward 19120→9120` होने पर) | `python scripts/extra/t_sd_api.py W H "prompt"` | `/sd/generate` की जाँच |
| [`scripts/extra/chat_api.py`](../../scripts/extra/chat_api.py) | `/data/local/tmp/` | `python /data/local/tmp/chat_api.py ...` (Termux) | बिना Telegram Hermes API 8642 की जाँच |
| [`scripts/extra/test_vision_tool.py`](../../scripts/extra/test_vision_tool.py) | `/data/local/tmp/` | Hermes venv Python | `vision_analyze` की जाँच |
| [`scripts/extra/test_image_tool.py`](../../scripts/extra/test_image_tool.py) | `/data/local/tmp/` | Hermes venv Python | `image_generate`/local-sd plugin की जाँच |
| [`scripts/extra/shadow_auto_connect.sh`](../../scripts/extra/shadow_auto_connect.sh) | `~/.hermes/scripts/` | `autostart.sh` (Termux, UI/tun0 के लिए `su`) | reboot के बाद Shadow Link VPN auto-connect |
| [`scripts/extra/pack-vk.sh`](../../scripts/extra/pack-vk.sh) | Termux (एक बार) | `bash pack-vk.sh` | SD के लिए turnip-bundle `vk/` pack करना |
| [`scripts/extra/run-job.sh`](../../scripts/extra/run-job.sh) | `/data/local/tmp/sd-hex/` | admin/helper द्वारा | सिर्फ़ NPU पर experimental SD के लिए |
| [`scripts/extra/healthcheck.py`](../../scripts/extra/healthcheck.py) | Termux या PC | `python healthcheck.py` / `python healthcheck.py --pc` | पूरे stack की झटपट जाँच |
| [`scripts/extra/vpn_keeper.sh`](../../scripts/extra/vpn_keeper.sh) | `~/.hermes/scripts/` | no-agent cron `vpn-keeper` (`*/5 * * * *`) | `tun0` + Telegram API की निगरानी, VPN दोबारा जोड़ना |
| [`scripts/extra/run_watch_tunnel.example.cmd`](../../scripts/extra/run_watch_tunnel.example.cmd) | PC (`watch_tunnel.py` के पास) | Windows Task Scheduler / हाथ से | लगातार tunnel monitor (उदाहरण launcher) |

## 5. ज़रूरी warnings

- **Secrets** (`.env`, keys, keystore) को `/data/local/tmp` में copy न करें (यह shell user के लिए accessible है) और न ही commit करें।
- `su` के नीचे वाले scripts (`hex-server-generic.sh`, `start-vlm-npu.sh`, `run-job.sh`) सिर्फ़ trusted sources से चलाएँ; बदलाव के बाद `chmod 755` / owner check करें।
- `bootloop_guard.py` के लिए पहले से तैयार `safe_npu_active.conf` (जैसे GPT-OSS-20B के साथ) और चालू ADB चाहिए; experiments से पहले इसे पास में रखें।
- दो model switches एक साथ न करें, और न ही SD generation + SDXL एक साथ Vision swap के साथ चलाएँ: NPU एक ही है, race conditions और OOM हो सकते हैं।
- Android reboot के बाद screen unlock किए बिना Termux का CE storage उपलब्ध नहीं हो सकता — `99-hermes-autostart.sh` unlock का इंतज़ार करता है; `/data/local/tmp/hermes-boot-service.log` check करें।

## 6. Auto-backup की जाँच और उससे restore

Archive `~/.hermes/backups/hermes-cfg-*.tar.gz` में कोई secret नहीं होता (`.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt`)। साफ़ directory में restore की जाँच (Termux):

```sh
F=$(ls -t ~/.hermes/backups/hermes-cfg-*.tar.gz | head -1)
T=$(mktemp -d)
tar xzf "$F" -C "$T"
ls "$T/.hermes/config.yaml" "$T/.hermes/SOUL.md" "$T/.hermes/scripts/npu-helper.py" "$T/.hermes/cron/jobs.json"
find "$T/.hermes" -maxdepth 2 \( -name '.env' -o -name 'api_server_key.txt' -o -name 'hf_token.txt' -o -name 'dashboard_token.txt' \)   # खाली होना चाहिए
rm -rf "$T"
```

PC पर: `python scripts/extra/backup_pull.py --dest "<folder>"` नए archives खींचता है और `verify: <archive> members=... bytes=... OK` छापता है (या `SECRETS FOUND` / `MISSING=...` और exit code 1)। Archive से configs restore करने के बाद `.env`/keys सुरक्षित storage से हाथ से वापस रखें। 20.12.2026 को `hermes-cfg-20261219-235149.tar.gz` पर जाँचा (621 members, ~3.62 MB uncompressed, कोई secret नहीं, ज़रूरी files मौजूद)।
