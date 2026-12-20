# 09. Shadow Link और Telegram के लिए network

## समस्या

हमारे provider पर `api.telegram.org` (और कुछ अन्य resources) IP level पर block हैं: tablet से सीधा `curl https://api.telegram.org/` timeout में चला जाता है (`149.154.166.110:443`, `149.154.167.220:443`)। Hermes Telegram bot **Bot API** इस्तेमाल करता है (`api.telegram.org` के ज़रिए HTTPS long polling), इसलिए उसे इस host तक काम करने वाला route चाहिए।

## क्या-क्या जाँचा गया

| विकल्प | नतीजा |
|---|---|
| सीधा बिना VPN | timeout — काम नहीं करता |
| ByeDPI Proxy mode (SOCKS5 `127.0.0.1:1080`, `byedpi_mode=proxy`) | मदद नहीं की: SOCKS5 Telegram API IP तक connection नहीं बनाता |
| Shadow Link में TG WS (`127.0.0.1:1082`) | सिर्फ़ client Telegram के लिए **MTProto**; **Bot API proxy नहीं करता**; Hermes के लिए बेकार |
| **Shadow Link → LinkNET/WARP (RU)** | `api.telegram.org` ~0.25–0.34 s में `302` देता है — **काम करने वाला विकल्प** |
| बाहरी SOCKS/HTTP proxy या VPS | अगर उपलब्ध हो तो विकल्प; gateway के environment में `HTTPS_PROXY`/`ALL_PROXY` से set करें |

## Shadow Link (v3.7.x)

**Shadow Link** app (`io.github.ewenloy.byedpixtg`) लेखक का अलग Android project है (source और releases private GitHub repo `Invoker89/shadow-link` में; इस public repo में उसका code नहीं है)। Lab में version **3.7.16** (versionCode 107, build #63; 20.12.2026 को 3.6.5 से updated) इस्तेमाल होता है। 3.6.5 APK का backup PC backup में रखा है।

3.7.x में क्या ज़रूरी है:

- **LinkNET/WARP** — Telegram Bot API के लिए main mode। «Туннель · LinkNET» mode चुनें और exit **WARP (RU)** (या दूसरा उपलब्ध)। 3.6.6+ में LinkNET network profiles और tunnel में background switching (VPN बिना drop), encrypted full backup, auto-MTU, DoH recheck/status जोड़े गए।
- **3.7.x में नया:** Zapret2 strategy pack + QUIC probe, Blockcheck2 classifier/autotune, hostlist domain profiles; stealth preset (VLESS Reality/MASQUE, rotating SNI, generated AWG obfuscation); **DPI traffic log** screen (OPEN/FIRST/FLOW/STALL/RETRY/CLOSE, host, bytes, TTFB, rate, errors; share/clear) और saved logs में DPI log; hybrid quick-settings tile / «YouTube via LinkNET» shortcut (mode switch → tunnel start → YouTube open); DNS/DoH, IPv6 और QUIC/UDP fixes, stalled छोटे googlevideo connections की cleanup, 3.7.16 में parallel InnerTube client queries. Telegram Bot API के लिए «Туннель · LinkNET» + WARP RU/AUTO ही काफ़ी है; stealth preset दूसरे services के DPI bypass के लिए अलग mode है।
- **AUTO (adaptive)** — आख़िरी successful exit को `files/exit_region.json` में याद रखता है (`{"region":"auto","auto_preferred_exit":"ru"}`) और connect होते समय पहले उसे try करता है; fail होने पर बाकी modes (MASQUE → WARP AWG आदि) आज़माता है। हमारे network पर WARP RU स्थिर रूप से उठता है; MASQUE की कोशिशें timeout से fail हो सकती हैं — यह normal है, AUTO WARP पर चला जाता है।
- **Battery optimization से exception** app खोलते समय माँगा जाता है: allow करें (`dumpsys deviceidle whitelist` में `io.github.ewenloy.byedpixtg` दिखना चाहिए)। इसके बिना Android background में VPN को सुला सकता है।
- **Diagnostic log**: debug log चालू करें (app में/या settings से)। Device पर settings file:
  `/data/data/io.github.ewenloy.byedpixtg/files/diagnostic_log_settings.json` = `{"enabled":true,"level":"debug"}`;
  log: `/data/data/io.github.ewenloy.byedpixtg/files/nova_diagnostic_log.txt` (~48 h तक रहता है, 2 MB तक)। **Log में समय UTC है** (MSK = UTC+3)।
- `android:allowBackup="false"`; APK का signature पहले जैसा ही रहना चाहिए (key GitHub Actions Secrets में है, repo में नहीं)।
- **ByeDPI का Proxy mode** (`byedpi_mode=proxy`) Telegram Bot API के लिए ठीक नहीं — `byedpi_mode=vpn` ही रखें।

## Telegram के लिए network setup (step by step)

1. Shadow Link APK install करें (current recommendation — **3.7.16**, versionCode 107; टैबलेट के लिए `arm64-v8a`; update पर `adb install -r` settings सुरक्षित रखता है)।
2. App खोलें, Android की VPN connection allow करें।
3. Settings में:
   - Mode: **Туннель (VPN)** (`byedpi_mode=vpn`)।
   - Type: **LinkNET** (ByeDPI/Proxy नहीं);
   - Exit: **WARP RU** (या **AUTO**);
   - Battery: «Без ограничений» / battery optimization exception की request allow करें।
4. Connect करें (button/toggle)। «ПОДКЛЮЧЕНО» दिखना चाहिए और device पर `tun0` होना चाहिए।
5. Tablet (Termux) से या `adb shell` के ज़रिए जाँचें:

```sh
curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/
# ожидается: 302 ~0.3s
```

6. इसके बाद Hermes gateway चलाएँ/restart करें — Telegram polling खुद connect हो जाएगा। `gateway.log` में:

```
[Telegram] Telegram polling confirmed healthy: getUpdates progressing (generation 1)
[Telegram] Connected to Telegram (polling mode)
```

## Reboot के बाद auto-connect

- `autostart.sh` (boot के बाद `boot-runner.sh` से चलता है) `tun0` जाँचता है; tunnel न हो तो `shadow_auto_connect.sh` बुलाता है — Shadow Link खोलता है, «Подключить» button दिखे तो दबाता है, और `tun0` + `api.telegram.org` से `302` का इंतज़ार करता है।
- साथ ही पैकेज `io.github.ewenloy.byedpixtg` ZTE AutoLaunch whitelist (`/data/system/autoLaunch.db`, `/data/system/autolaunch_cache`) में जोड़ा गया है, पर ZTE पर background `LinkNetBootReceiver` को AutoLaunch block कर सकता है — `autostart.sh` का UI fallback ज़्यादा भरोसेमंद है।
- 19.12.2026 की cold reboot से verified: `tun0` उठा, `api.telegram.org` → `302`, और Telegram polling अपने आप ठीक हो गया (`Connected to Telegram (polling mode)`)।

## VPN keeper (tablet पर tunnel बनाए रखना)

- No-agent cron **vpn-keeper** (`id 440724478d57`, `*/5 * * * *`, script [`scripts/extra/vpn_keeper.sh`](../../scripts/extra/vpn_keeper.sh)) हर 5 मिनट में `tun0` और `https://api.telegram.org/` (302 अपेक्षित) जाँचता है। सब ठीक हो तो चुप रहता है और NPU नहीं घेरता।
- Fail होने पर `~/.hermes/logs/vpn_keeper.log` में लिखता है और `~/.hermes/.vpn_keeper_down` flag बनाता है; अगर screen awake है (`mWakefulness=Awake`), तो `shadow_auto_connect.sh` चलाता है (Shadow Link खोलकर «Подключить» दबाता है)। Screen locked हो तो UI को छूता नहीं और auto-recovery का इंतज़ार करता है।
- ठीक होने पर (`tun0` + `302`) flag हटाकर Telegram में एक message भेजता है «✅ VPN/Telegram API снова в норме (HH:MM)»। ध्यान दें: VPN बंद रहने तक tablet से Telegram पर कुछ नहीं भेजा जा सकता — outage को PC monitor [`watch_tunnel.py`](../../scripts/watch_tunnel.py) locally record करता है (log + Shadow Link diagnostic snapshot), और recovery की सूचना tablet भेजता है।

## सुरक्षा: ADB TCP 5555 सिर्फ़ loopback पर

- Tablet पर `adbd` TCP 5555 पर सुनता है (`service.adb.tcp.port=5555`); helper local `adb shell` operations के लिए `127.0.0.1:5555` इस्तेमाल करता है। बिना filter के यह port Wi-Fi और दूसरे interfaces से reachable होता।
- `autostart.sh` (root होने पर) ऐसे rules जोड़ता है जो `lo` के अलावा किसी भी interface से inbound 5555 connections drop करते हैं:
  ```sh
  iptables  -C INPUT ! -i lo -p tcp --dport 5555 -j DROP || iptables  -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP
  ip6tables -C INPUT ! -i lo -p tcp --dport 5555 -j DROP || ip6tables -I INPUT 1 ! -i lo -p tcp --dport 5555 -j DROP
  ```
  `127.0.0.1:5555` (helper, PC से USB `adb forward`) काम करता रहता है।
- जाँच: `su -c '/system/bin/iptables -S INPUT | grep 5555'` → rule `! -i lo ... --dport 5555 -j DROP` (वैसे ही `ip6tables -S INPUT`)। Reboot के बाद rules अपने आप नहीं रहते — हर boot पर `autostart.sh` इन्हें दोबारा लगाता है।
- USB debugging (`adb` via cable) पर असर नहीं पड़ता। जब तक helper को local ADB चाहिए, rule न हटाएँ; PC से USB `adb forward` इस्तेमाल करें, network ADB नहीं।

## अगर Shadow Link के बिना चाहते हैं

कोई भी तरीका ठीक है जो Termux से `api.telegram.org` तक स्थिर HTTPS access दे:
- बाहरी SOCKS5/HTTP proxy या VPS (Android level पर WireGuard/OpenVPN या Termux में proxy);
- tablet पर system VPN;
- ठीक नहीं: TG WS (सिर्फ़ MTProto), ByeDPI Proxy mode (SOCKS5 1080), «DNS» tricks।

## कनेक्शन टूटने की जाँच

- VPN/network टूटने पर `gateway.log` में Telegram polling errors लिखता है (`httpx.ReadError`, `ConnectError`, `RECORD_LAYER_FAILURE`) और network लौटने पर खुद reconnect हो जाता है; tunnel बहाल होने के बाद polling messages के queue को पकड़ लेता है (`Cold boot: preserving Telegram updates queued while offline`)।
- Tunnel बंद होने पर जाँचें: `tun0` है या नहीं (`ip -o addr show tun0`), app का process ज़िंदा है या नहीं, वह battery whitelist में है या नहीं, और `nova_diagnostic_log.txt` में क्या है।
- हमारा मामला: screen बंद होने पर रात में WARP के disconnections; diagnostic log चालू, preferred exit याद रखने वाला AUTO, battery exception; monitoring — [`watch_tunnel.py`](../../scripts/watch_tunnel.py), देखें [10](10-monitoring-and-backup.md)।
- अगली बार disconnect होने से **पहले** Shadow Link का debug log चालू करें ताकि कारण पकड़ सकें।

## Publication और secrets

- keystore, signing passwords, personal signatures वाले release-APK और GitHub Actions secrets publish न करें।
- इस repo में Shadow Link का APK और उसके sources नहीं हैं; यह instruction सिर्फ़ network setup बताती है।
