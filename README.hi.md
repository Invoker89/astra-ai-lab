# Astra AI Lab

🌐 [Русский](README.md) | [English](README.en.md) | **हिन्दी**

**संस्करण: v1.0.9** (21.12.2026) · [Changelog](CHANGELOG.md)

Android टैबलेट पर एक लोकल AI-लैब: **Termux + Hermes Agent + Hexagon NPU पर लोकल LLM + Telegram-बॉट + Vision + इमेज जनरेशन + cron/नोटिफिकेशन**।

यह प्रोजेक्ट **RedMagic Astra (nubia NP05J, Snapdragon 8 Elite, Adreno 830, Android 16)** टैबलेट की काम करती कॉन्फ़िगरेशन पर बनाया गया है — root (Magisk) और **Shadow Link** ऐप के साथ, ताकि इंटरनेट प्रोवाइडर द्वारा Telegram Bot API की ब्लॉकिंग से बचा जा सके।

> ⚠️ **कोई सीक्रेट नहीं।** रिपॉज़िटरी में कोई टोकन, पासवर्ड, साइनिंग की, निजी ID या मॉडल वेट्स नहीं हैं। सभी संवेदनशील वैल्यू केवल `~/.hermes/.env`, `config.yaml` (dashboard सेक्शन) में और git से बाहर रहती हैं। अपनी कॉन्फ़िग पब्लिश करने से पहले उसे सीक्रेट के लिए ज़रूर जाँचें।

## लैब क्या-क्या कर सकती है

- **Hermes Agent** (NousResearch, v0.23.6 canary) Termux में: टूल्स वाला एजेंट (`terminal`, `file`, `browser`, `web`, `code_execution`, `cronjob`, `vision`, `image_gen`, `tts`, `delegation` आदि), `127.0.0.1:8642` पर API-सर्वर और `127.0.0.1:9119` पर dashboard। प्रॉम्प्ट में सिर्फ़ लोकल स्किल्स लोड होते हैं (20 cybersecurity, `model-control`, `fetch-page-title`); टोकन बचाने के लिए 44 अनुपयोगी bundled स्किल्स `hermes skills opt-out --remove --yes` से बंद कर दिए गए हैं।
- **Hexagon NPU पर लोकल LLM**, `llama.cpp` के ज़रिए (b12977 बिल्ड, HTP0:0–3): 8 GGUF मॉडल, स्लॉट («Умный универсал» GPT-OSS-20B MXFP4, «Быстрый универсал» Qwen3-30B-A3B, «Мега кодер», «Кибербез», «Универсал 14B», «Агент-резерв», «Быстрый резерв», «Тест 0.5B»), 64K कॉन्टेक्स्ट, और `npu-helper.py` के ज़रिए स्विचिंग व टूल प्रोफ़ाइल।
- **Telegram-बॉट** (`@BotFather`): निजी मैसेज सिर्फ़ अनुमति वाले यूज़र्स को, `api.telegram.org` के ज़रिए long polling (ट्रैफ़िक Shadow Link LinkNET/WARP से जाता है, क्योंकि प्रोवाइडर ने सीधा एक्सेस ब्लॉक किया हुआ है)। बनाई गई files को `telegram_send_file` tool के ज़रिए attachment के रूप में भेजता है (plugin `scripts/plugin-telegram-send/`, `telegram-send` के रूप में enabled): agent असली absolute paths देता है, tool खुद documents भेजता है और असली delivery status लौटाता है; secrets (`.env`, keys, keystore) refuse होते हैं।
- **Cron, मॉनिटरिंग और नोटिफिकेशन**: gateway के अंदर शेड्यूलर — `health-watchdog` हर 15 मिनट, सुबह का digest 09:00 पर (मॉडल/RAM/SD/गैलरी/Vision/Telegram/VPN, battery/charge/तापमान और cooling mode, USD/EUR→RUB दरें, चाहें तो मौसम, backup की ताज़गी), ऑटो-बैकअप 09:05 पर (बिना सीक्रेट), `vpn-keeper` हर 5 मिनट (tun0 + Telegram API जाँचता है और बंद होने पर Shadow Link दोबारा जोड़ता है), `resource-watchdog` हर 5 मिनट (battery/skin/SoC तापमान, charge, खाली RAM और active model — overheating/कम memory/कम battery पर alert, दोबारा alert घंटे में अधिकतम एक बार, ठीक होने पर सूचना; ≥40 °C पर system «Cooling fan» ऐप `cn.nubia.fan` को «Fast cooling» मोड में बदलता है और ठंडा होने पर «Balanced heat dissipation» पर वापस लौटाता है); Telegram पर डिलीवरी (no-agent स्क्रिप्ट और रिमाइंडर भी शामिल)।
- **Vision**: Hexagon NPU पर Qwen3-VL-2B (पोर्ट 8084) + स्मार्ट `vision-proxy.py` (पोर्ट 8083), जो ज़रूरत पड़ने पर मुख्य LLM का on-demand स्वैप करता है।
- **इमेज जनरेशन**: Adreno GPU पर SD-Turbo / SDXL-Turbo (Vulkan turnip) + Real-ESRGAN ×4 अपस्केल (HQ), helper API `/sd/*` और Hermes प्लगइन `image_gen/local-sd` (टूल `image_generate`)।
- **Shadow Link 3.7.16** (अलग Android ऐप, versionCode 107): LinkNET/DPI-बायपास, एडैप्टिव AUTO, network profiles + tunnel में switching, stealth preset, DPI traffic log, डायग्नोस्टिक लॉग। **सुरक्षा:** टैबलेट पर ADB TCP 5555 सभी non-loopback interfaces के लिए `iptables`/`ip6tables` से बंद है (`autostart.sh` लगाता है); helper `127.0.0.1:5555` से काम करता रहता है।

## आर्किटेक्चर और पोर्ट

```
┌──────────────────────────── Планшет (Android 16, Termux) ────────────────────────────┐
│                                                                                      │
│  Hermes Gateway ── 127.0.0.1:8642 (OpenAI-совместимый API + Telegram + cron)          │
│    │  │  │                                                                           │
│    │  │  └─ image_generate → плагин local-sd ─┐                                      │
│    │  └──── vision_analyze → vision-proxy 127.0.0.1:8083                              │
│    │                              │                                                  │
│    │                              ├─ VLM Qwen3-VL-2B на NPU: 127.0.0.1:8084          │
│    │                              └─ npu-helper 127.0.0.1:9120 (/vision/acquire|release)│
│    └──── chat/completions → llama-server на NPU: 127.0.0.1:8080 (активная GGUF)      │
│                                                                                      │
│  npu-helper.py: 127.0.0.1:9120  (/status, /deploy, /labels, /hf/*, /sd/*, /vision/*)  │
│  vision-proxy.py: 127.0.0.1:8083                                                     │
│  dashboard: 127.0.0.1:9119                                                           │
│  Shadow Link (VPN/LinkNET) → выход в интернет → api.telegram.org                     │
└──────────────────────────────────────────────────────────────────────────────────────┘
                    ▲ adb (USB)                         ▲ adb forward с ПК
                    │                                   │ 19120→9120, 18080→8080,
               ПК (Windows): скрипты, мониторинг, бэкапы 18642→8642, 18083→8083
```

| पोर्ट (टैबलेट पर) | सेवा |
|---|---|
| 8080 | `llama-server` — Hexagon NPU पर सक्रिय LLM (OpenAI `/v1`) |
| 8084 | `llama-server` — NPU पर VLM Qwen3-VL-2B (ज़रूरत पड़ने पर लॉन्च होता है) |
| 8083 | `vision-proxy.py` — ऑटोमैटिक मॉडल स्वैप वाला Vision प्रॉक्सी |
| 8642 | Hermes API-सर्वर (OpenAI-संगत, की `.env`/`api_server_key.txt` से) |
| 9119 | Hermes dashboard (लोकल) |
| 9120 | `npu-helper.py` — मॉडल प्रबंधन, HF डाउनलोड, इमेज, Vision स्वैप |
| 5555 | `adbd` — सिर्फ़ loopback (`127.0.0.1`); दूसरे interfaces से inbound connections `iptables`/`ip6tables` से drop होते हैं |

## डॉक्युमेंटेशन

1. [अवलोकन और ज़रूरी शर्तें](docs/hi/01-overview.md)
2. [टैबलेट, root, Termux, ऑटोस्टार्ट](docs/hi/02-tablet-and-termux.md)
3. [GGUF मॉडल, NPU-इंजन और npu-helper](docs/hi/03-models-and-npu-helper.md)
4. [Hermes Agent की इंस्टॉलेशन और सेटअप](docs/hi/04-hermes-agent.md)
5. [Telegram-बॉट: शून्य से सेटअप](docs/hi/05-telegram-bot.md)
6. [Cron, रिमाइंडर और नोटिफिकेशन](docs/hi/06-cron-and-notifications.md)
7. [Vision: NPU पर Qwen3-VL-2B + प्रॉक्सी स्वैप](docs/hi/07-vision.md)
8. [इमेज जनरेशन: SD-Turbo / SDXL + Real-ESRGAN](docs/hi/08-image-generation.md)
9. [Shadow Link और Telegram के लिए नेटवर्क](docs/hi/09-shadow-link-and-network.md)
10. [मॉनिटरिंग, डायग्नोस्टिक्स और बैकअप](docs/hi/10-monitoring-and-backup.md)
11. [Troubleshooting / आम समस्याएँ](docs/hi/11-troubleshooting.md)
12. [स्क्रिप्ट उपयोग क्रम और रनबुक](docs/hi/12-scripts-runbook.md)

## स्क्रिप्ट्स और कॉन्फ़िग उदाहरण

- [`configs/config.example.yaml`](configs/config.example.yaml) — सैनिटाइज़ किया गया `~/.hermes/config.yaml`।
- [`configs/env.example`](configs/env.example) — `~/.hermes/.env` का टेम्पलेट।
- [`configs/npu-active.example.conf`](configs/npu-active.example.conf) — `/data/local/tmp/npu-active.conf` का उदाहरण।
- [`scripts/npu-helper.py`](scripts/npu-helper.py) — मॉडल/NPU/Vision/इमेज प्रबंधन helper (पोर्ट 9120)।
- [`scripts/vision-proxy.py`](scripts/vision-proxy.py) — 8083 पर Vision प्रॉक्सी।
- [`scripts/start-vlm-npu.sh`](scripts/start-vlm-npu.sh), [`scripts/stop-vlm-npu.sh`](scripts/stop-vlm-npu.sh) — Hexagon NPU पर VLM को शुरू/बंद करना।
- [`scripts/hex-server-generic.sh`](scripts/hex-server-generic.sh) — `npu-active.conf` के आधार पर NPU पर `llama-server` का लॉन्चर।
- [`scripts/model-control/`](scripts/model-control/) — एजेंट स्किल `model-control` (`model_control.py` + `SKILL.md`): स्लॉट, स्टेटस, 45 सेकंड की देरी से स्विचिंग।
- [`scripts/plugin-local-sd/`](scripts/plugin-local-sd/) — Hermes प्लगइन `image_gen/local-sd` (helper 9120 के ज़रिए लोकल इमेज)।
- [`scripts/hermes-install.sh`](scripts/hermes-install.sh) — NousResearch के APT-रिपॉज़िटरी से Hermes Agent की इंस्टॉलेशन (Termux canary)।
- [`scripts/99-hermes-autostart.sh`](scripts/99-hermes-autostart.sh) — बूट के बाद Termux का ऑटोस्टार्ट (Magisk `service.d`)।
- [`scripts/boot-runner.example.sh`](scripts/boot-runner.example.sh) — उदाहरण `~/.hermes/boot-runner.sh`: बूट के बाद NPU server, helper, vision-proxy और gateway शुरू करता है।
- [`scripts/restart_gateway.py`](scripts/restart_gateway.py) — health का इंतज़ार करते हुए Hermes gateway का साफ़-सुथरा रीस्टार्ट।
- [`scripts/watch_tunnel.py`](scripts/watch_tunnel.py) — PC से टनल/gateway का बैकग्राउंड मॉनिटर (फ़ेल होने पर डायग्नोस्टिक्स इकट्ठा करता है; `WATCH_HOURS=0` — लगातार, उदाहरण launcher [`scripts/extra/run_watch_tunnel.example.cmd`](scripts/extra/run_watch_tunnel.example.cmd), Task Scheduler task `AstraAILabTunnelWatch`)।
- [`scripts/bootloop_guard.py`](scripts/bootloop_guard.py) — जोखिम भरे मॉडल बदलाव पर boot-loop से सुरक्षा (सुरक्षित `npu-active.conf` वापस लौटाता है)।
- [`scripts/extra/healthcheck.py`](scripts/extra/healthcheck.py) — एक ही command में healthcheck: टैबलेट पर (`python healthcheck.py`) या PC से (`--pc`, `adb forward` के बाद)।
- [`scripts/extra/vpn_keeper.sh`](scripts/extra/vpn_keeper.sh) — no-agent cron `vpn-keeper` (`*/5 * * * *`) के लिए VPN keeper।
- [`scripts/extra/resource_watchdog.sh`](scripts/extra/resource_watchdog.sh) — load के समय तापमान (battery/skin/SoC), charge और खाली RAM की निगरानी (no-agent cron `resource-watchdog`, `*/5 * * * *`)।
- [`scripts/plugin-telegram-send/`](scripts/plugin-telegram-send/) — Hermes plugin `telegram-send`: Telegram में attachments deterministic रूप से भेजने के लिए `telegram_send_file` tool (path checks, 50 MB limit, secrets refuse, असली delivery status)।
- [`CHANGELOG.md`](CHANGELOG.md) — संस्करण इतिहास; [`scripts/extra/`](scripts/extra/) — सहायक स्क्रिप्ट्स (`chat_api.py`, `run-job.sh`, `pack-vk.sh`, `test_vision_tool.py`, `test_image_tool.py`, `check_docs.py` आदि)।

## त्वरित शुरुआत (संक्षेप में)

1. टैबलेट तैयार करें: root (Magisk), Termux (Play Store से नहीं), पैकेज, OTA बंद करना, बैटरी अनुमतियाँ। → [docs/02](docs/hi/02-tablet-and-termux.md)
2. Termux में Hermes Agent इंस्टॉल करें और `hermes gateway run` चलाएँ। → [docs/04](docs/hi/04-hermes-agent.md)
3. NPU-इंजन `llama.cpp` और helper 9120 तैयार करें, GGUF मॉडल डाउनलोड करें। → [docs/03](docs/hi/03-models-and-npu-helper.md)
4. Telegram-बॉट सेट करें (BotFather, `.env`, डिपेंडेंसी, Shadow Link के ज़रिए नेटवर्क)। → [docs/05](docs/hi/05-telegram-bot.md), [docs/09](docs/hi/09-shadow-link-and-network.md)
5. Vision और/या इमेज जनरेशन जोड़ें। → [docs/07](docs/hi/07-vision.md), [docs/08](docs/hi/08-image-generation.md)
6. cron/रिमाइंडर और बैकअप सेट करें। → [docs/06](docs/hi/06-cron-and-notifications.md), [docs/10](docs/hi/10-monitoring-and-backup.md)
7. सब कुछ एक command से जाँचें: `python scripts/extra/healthcheck.py` (टैबलेट पर Termux में) या `python scripts/extra/healthcheck.py --pc` (PC से `adb forward` के बाद)।

## स्थिति और सीमाएँ

- ये निर्देश उस कॉन्फ़िगरेशन के लिए हैं जो **RedMagic Astra (NP05J), Android 16, फ़र्मवेयर 11.0.8MR1, Magisk 31.1** पर जाँचा गया है (OTA अपडेट जानबूझकर बंद हैं)।
- NPU वाला हिस्सा **Hexagon HTP v79 (Snapdragon 8 Elite)** और `llama.cpp` b12977 बिल्ड के लिए बना है; दूसरे SoC पर NPU/`libggml-htp-v79.so` वाले रास्ते काम न करें (CPU/GPU रह जाएगा, पर उसे जाँचा नहीं गया है)।
- इमेज जनरेशन Adreno 830 पर **Vulkan turnip** के ज़रिए जाँची गई है; सीधा 1024×1024 अस्थिर है (≤768 इस्तेमाल करें और Real-ESRGAN से अपस्केल करें)।
- Vision 2B मॉडल पर तस्वीर से जुड़े सरल सवालों का जवाब देता है; जब मुख्य LLM भारी हो (GPT-OSS-20B/Qwen3-30B), तो Vision-रिक्वेस्ट के दौरान मुख्य मॉडल रुकता है और फिर लौट आता है।
- Telegram-बॉट long polling पर काम करता है; एजेंट पर GPT-OSS-20B का जवाब देने में 1.5–4 मिनट लग सकते हैं (एजेंट पर मॉडल धीमा है, पर 14B abliterated से «समझदार» और ज़्यादा स्थिर है)। bundled स्किल्स बंद करने और टेस्ट सेशन साफ़ करने से सिस्टम प्रॉम्प्ट छोटा होता है (`hermes prompt-size --platform telegram` देखें), पर मॉडल की अपनी रफ़्तार नहीं बदलती। 20.12 से `agent.reasoning_effort: low` और `GGML_HEXAGON_POWER_MODE=performance` चालू हैं: गर्म «ок» जवाब 2.0 s, tool-call test 5.7 s (बेसलाइन 33 और 75.7 s), पर gateway/llama-server restart के बाद पहला request ~25 s लेता है (8853 tokens का ठंडा prefill), और जटिल multi-step tasks अब भी मिनटों ले सकते हैं। विवरण और वापसी — [docs/11](docs/hi/11-troubleshooting.md)।
- **«Универсал 14B» (huihui-ai Qwen3-14B-abliterated) को एजेंट/Telegram के लिए इस्तेमाल न करें** — यह मॉडल टूल्स ठीक से कॉल नहीं करता। सिर्फ़ साधारण चैट के लिए।
- **बिना सीक्रेट वाले बैकअप:** रोज़ का Hermes ऑटो-बैकअप जानबूझकर `.env`, `api_server_key.txt`, `hf_token.txt`, `dashboard_token.txt` शामिल नहीं करता; इन्हें अलग रखें (password manager या encrypted archive)। सीक्रेट वाले पुराने archives हटा दिए गए हैं।
- **VPN बंद होने पर Telegram:** जब तक `tun0`/VPN काम नहीं करता, टैबलेट Telegram पर message नहीं भेज सकता — outage `vpn_keeper.log` और PC monitor log `watch_tunnel.py` में दर्ज होता है, और recovery सूचना tunnel लौटने पर आती है। लगातार चलने वाले PC monitor के लिए PC चालू और टैबलेट ADB से जुड़ा होना ज़रूरी है।
- **Line endings:** repo और टैबलेट की shell scripts LF में ही रहें (`.gitattributes`; `install_termux_files.sh` copy करते समय CR हटाता है); `~/.hermes/scripts/` में CRLF copy cron को `$'\r': команда не найдена` से तोड़ देती है।
- **नेटवर्क:** Telegram Bot API सिर्फ़ Shadow Link LinkNET/WARP के ज़रिए उपलब्ध है (सीधा एक्सेस ISP ने ब्लॉक किया है); ADB TCP 5555 सिर्फ़ loopback के लिए सुनता है, दूसरे interfaces से inbound connections `iptables`/`ip6tables` से drop होते हैं।

## उदाहरण

| पतझड़ की पत्तियों में लोमड़ी (SD-Turbo HQ 1024×768, Telegram) | सर्दियों के जंगल में झोपड़ी (SD-Turbo HQ 1024×1024) |
|---|---|
| ![पतझड़ की पत्तियों में लोमड़ी](docs/examples/fox-autumn.jpg) | ![सर्दियों के जंगल में झोपड़ी](docs/examples/cabin-hq.jpg) |

## लाइसेंस

MIT (देखें [LICENSE](LICENSE))। थर्ड-पार्टी कंपोनेंट (Hermes Agent, llama.cpp, stable-diffusion.cpp, Qwen3-VL, SD-Turbo, SDXL-Turbo, Real-ESRGAN, Shadow Link आदि) अपने-अपने लाइसेंस के तहत आते हैं; मॉडल वेट्स रिपॉज़िटरी का हिस्सा नहीं हैं।
