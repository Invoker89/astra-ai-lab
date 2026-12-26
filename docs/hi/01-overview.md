# 01. अवलोकन और ज़रूरी शर्तें

## यह क्या है

Android टैबलेट पर एक पूरी तरह लोकल AI-लैब: मॉडल क्लाउड पर नहीं जाते (सिर्फ़ Telegram-बॉट को छोड़कर, जो Telegram Bot API के ज़रिए मैसेज लेता है और `api.telegram.org` से बात करता है)। बाक़ी सब कुछ — LLM, Vision, इमेज जनरेशन, एजेंट टूल्स, cron — उसी टैबलेट पर चलता है।

कंपोनेंट:

| लेयर | कंपोनेंट | कहाँ | पोर्ट |
|---|---|---|---|
| LLM-इंजन | `llama.cpp` b13721 (Snapdragon build, Hexagon HTP) | `/data/local/tmp/llama-b13721` | 8080 |
| मॉडल प्रबंधन | `npu-helper.py` (Termux, Python) | `~/.hermes/scripts/` | 9120 |
| एजेंट | Hermes Agent v0.23.6 canary (Termux, venv Python 3.14) | `$PREFIX/lib/hermes-agent` | 8642 (API), 9119 (dashboard) |
| बॉट | Hermes Telegram platform (`python-telegram-bot`) | Hermes के अंदर | — |
| शेड्यूलर | Hermes cron scheduler (gateway के अंदर) | `~/.hermes/cron/` | — |
| Vision | NPU पर Qwen3-VL-2B-Instruct (GGUF Q4_K_M + mmproj Q8) + प्रॉक्सी | `~/.hermes/vision/` | 8084 / 8083 |
| इमेज | stable-diffusion.cpp `sd-cli-vkhex` (Vulkan turnip + Hexagon), SD-Turbo/SDXL-Turbo, Real-ESRGAN ×4 | `~/.hermes/sd/`, `/data/local/tmp/sd-hex/` | helper 9120 के ज़रिए (`/sd/*`) |
| Telegram के लिए नेटवर्क | Shadow Link (LinkNET/WARP) | Android ऐप | VPN |

## ज़रूरी शर्तें

**टैबलेट:**
- Android 16 (SDK 36), arm64-v8a; nubia NP05J / RedMagic Astra (Snapdragon 8 Elite, Adreno 830, Hexagon HTP v79) पर जाँचा गया।
- RAM 24 GB («Extended RAM» +12 GB swap चालू कॉन्फ़िगरेशन में)। 12–16 GB पर 20B/30B मॉडल 64K ctx के साथ शायद फ़िट न हो।
- Root (Magisk 31.1) — `/data/local/tmp` से NPU-इंजन चलाने, root पाथ से Termux द्वारा मॉडल पढ़ने और `service.d` के ज़रिए ऑटोस्टार्ट के लिए ज़रूरी है।
- Termux F-Droid/GitHub से (Play Store से नहीं)।
- खाली जगह: मॉडल के लिए ~25–40 GB (LLM ~30+ GB, Vision ~1.6 GB, इमेज ~12.5 GB दोनों मॉडल के साथ)।
- Telegram के लिए: `api.telegram.org` तक एक्सेस। हमारे नेटवर्क में सीधा एक्सेस प्रोवाइडर ने ब्लॉक किया है — LinkNET/WARP मोड में Shadow Link चाहिए (देखें [09-shadow-link-and-network.md](09-shadow-link-and-network.md))।

**PC (Windows/Linux/macOS) — सलाह है:**
- `adb` (Android platform-tools) पोर्ट फ़ॉरवर्डिंग, helper स्क्रिप्ट इंस्टॉल, मॉनिटरिंग और बैकअप के लिए।
- सहायक स्क्रिप्ट्स के लिए Python 3.10+ (`watch_tunnel.py`, `bootloop_guard.py`, `restart_gateway.py` आदि)।

## बाहर से क्या डाउनलोड होता है (रिपॉज़िटरी में नहीं है)

- Hermes Agent — NousResearch की APT-रिपॉज़िटरी (`hermes-install.sh`)।
- `llama.cpp` b13721 Snapdragon बिल्ड (GitHub release, ~77 MB आर्काइव)।
- GGUF मॉडल (HuggingFace): GPT-OSS-20B MXFP4, Qwen3-30B-A3B-Instruct-2507 Q2_K, Qwen3-Coder-30B-A3B abliterated Q2_K, WhiteRabbitNeo/Cyber 9B Q4, Qwen3-14B abliterated Q4, Hermes-4-14B Q4, DeepSeek-Coder-V2-Lite Q2_K, Qwen2.5-0.5B smoke — देखें [03](03-models-and-npu-helper.md)।
- Qwen3-VL-2B-Instruct Q4_K_M + mmproj Q8_0 (Vision) — देखें [07](07-vision.md)।
- `stable-diffusion.cpp` (`sd-cli-vkhex` बिल्ड), turnip लाइब्रेरी (Mesa), SD-Turbo (`sd_turbo.safetensors`, 5.21 GB), SDXL-Turbo (`sd_xl_turbo_1.0_fp16.safetensors`, 6.94 GB), Real-ESRGAN x4plus (67 MB) — देखें [08](08-image-generation.md)।
- Shadow Link APK — लेखक की प्राइवेट रिपॉज़िटरी; सार्वजनिक निर्देश में कोई भी ऐसा उपाय चलेगा जो `api.telegram.org` तक एक्सेस दे (देखें [09](09-shadow-link-and-network.md))।

## सुरक्षा और प्राइवेसी

- **कभी कमिट न करें:** `~/.hermes/.env`, असली `~/.hermes/config.yaml` (`dashboard` में जनरेट किए गए सीक्रेट रहते हैं), `api_server_key.txt`, `release.keystore`, टोकन; डिवाइस की `exit_region.json` गंभीर नहीं है, पर निजी ID पब्लिश न करना ही बेहतर है।
- रिपॉज़िटरी में सभी सीक्रेट प्लेसहोल्डर से बदले हुए हैं (`configs/env.example`)।
- Termux में `.env` पर `600` अधिकार होने चाहिए: `chmod 600 ~/.hermes/.env`।
- Telegram-बॉट टोकन लीक हो जाए तो @BotFather में `/revoke` करें और `.env` अपडेट करें।
- लोकल लैब में `approvals.mode: "off"` है — एजेंट टूल्स बिना पुष्टि के चलाता है; इसे सिर्फ़ अपने डिवाइस पर और अनुमति वाली Telegram यूज़र लिस्ट के साथ इस्तेमाल करें।
- Shadow Link: APK की साइनिंग की GitHub Actions Secrets में रहती हैं, रिपॉज़िटरी में नहीं; keystore/पासवर्ड पब्लिश न करें।

## व्यवहार में जाँची गई सीमाएँ

- एजेंट पर GPT-OSS-20B धीरे जवाब देता है: एक Telegram जवाब में 80–210 सेकंड लग सकते हैं; एजेंट वाला cron टास्क ~100 सेकंड; एजेंट से «शून्य से» रिमाइंडर बनाना — 314 सेकंड और 18 कॉल (ऐसा न करें, no-agent cron इस्तेमाल करें)।
- 14B abliterated (`huihui-ai_Qwen3-14B-abliterated-Q4_K_M.gguf`) टूल्स ठीक से कॉल नहीं करता: `[OUT-OF-BAND USER MESSAGE ...]` दोहराता है, कच्चा JSON `{"tool":"web_search",...}` प्रिंट करता है। इसे Telegram/एजेंट पर न लगाएँ।
- GPT-OSS-20B सक्रिय होने पर Vision-रिक्वेस्ट में ~58 सेकंड लगते हैं (इनमें से ~30 सेकंड NPU स्वैप के बाद मुख्य मॉडल के वापस आने में); रिक्वेस्ट के समय मुख्य LLM उपलब्ध नहीं रहती।
- Vulkan turnip पर सीधा SDXL/SD-Turbo 1024×1024 अस्थिर है (`device lost`); भरोसेमंद रास्ता — 512–768 और Real-ESRGAN ×4 + रीसाइज़ (helper का HQ मोड)।
- Adreno 830/turnip पर Qwen-Image 2.1 बहुत भारी है — हम इस्तेमाल नहीं करते।

## आगे कहाँ जाएँ

- टैबलेट की शुरुआती सेटअप: [02-tablet-and-termux.md](02-tablet-and-termux.md)
- मॉडल और helper: [03-models-and-npu-helper.md](03-models-and-npu-helper.md)
- Hermes: [04-hermes-agent.md](04-hermes-agent.md)
