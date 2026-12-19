# 05. Telegram-बॉट: शून्य से सेटअप

हाँ, नए यूज़र के लिए (या टैबलेट रीसेट होने के बाद) Telegram-बॉट **अलग से सेट करना पड़ता है**। हमारे काम करते टैबलेट पर यह पहले से सेट और चालू है; नीचे बताया है कि दरअसल क्या करना होता है और निर्देश में क्या-क्या शामिल है।

## क्या चाहिए

1. Telegram अकाउंट और **आपका numeric user id** (`@userinfobot` या ऐसे ही किसी बॉट से पता करें)।
2. **@BotFather** से बॉट टोकन।
3. Termux में चालू Hermes Agent ([04-hermes-agent.md](04-hermes-agent.md))।
4. `api.telegram.org` तक नेटवर्क। अगर प्रोवाइडर उसे IP से ब्लॉक करता है (जैसे हमारे यहाँ), तो LinkNET/WARP मोड में Shadow Link या कोई दूसरा VPN/प्रॉक्सी चाहिए — देखें [09-shadow-link-and-network.md](09-shadow-link-and-network.md)।

> बॉट टोकन एक सीक्रेट है। इसे चैट में न भेजें, git में कमिट न करें, लॉग में न दिखाएँ। लीक होने पर तुरंत @BotFather में `/revoke` करें।

## स्टेप 1. @BotFather में बॉट बनाना

1. Telegram में **@BotFather** खोलें → `/newbot`।
2. नाम (display name) और `bot` पर ख़त्म होने वाला username तय करें।
3. `123456789:AA...` जैसा टोकन कॉपी करें।

चाहें तो विवरण, अवतार, कमांड (`/setcommands`) भी सेट कर सकते हैं। Hermes स्टार्ट होते समय कमांड मेन्यू खुद रजिस्टर करता है (लॉग में: `set_my_commands OK`)।

## स्टेप 2. `~/.hermes/.env` में सीक्रेट लिखना

```sh
cat > ~/.hermes/.env <<'EOF'
API_SERVER_KEY=<длинная случайная строка>
TELEGRAM_BOT_TOKEN=<токен из BotFather>
TELEGRAM_ALLOWED_USERS=<ваш numeric user id>
TELEGRAM_HOME_CHANNEL=<ваш numeric user id (ЛС с ботом)>
EOF
chmod 600 ~/.hermes/.env
```

- `TELEGRAM_ALLOWED_USERS` — अनुमत user id की कोमा से अलग सूची; दूसरों के मैसेज अनदेखे रहते हैं। **एक्सेस ज़रूर सीमित करें।**
- `TELEGRAM_HOME_CHANNEL` — cron/नोटिफिकेशन की डिलीवरी के लिए chat_id; निजी मैसेज के लिए यह आपका numeric user id है। ग्रुप के लिए — ग्रुप का id (आम तौर पर नेगेटिव, जैसे `-100...`)।
- `API_SERVER_KEY` — Hermes के लोकल API की की (`api_server_key.txt` में भी इस्तेमाल होती है)।

टेम्पलेट: [`configs/env.example`](../../configs/env.example)।

## स्टेप 3. `config.yaml` में प्लेटफ़ॉर्म चालू करना

`~/.hermes/config.yaml` में:

```yaml
platforms:
  api_server:
    enabled: true
    host: 127.0.0.1
    port: 8642
  telegram:
    enabled: true
```

## स्टेप 4. Hermes venv में Telegram की डिपेंडेंसी

Hermes `/data/data/com.termux/files/usr/lib/hermes-agent/venv` के Python का इस्तेमाल करता है। ये पैकेज चाहिए:

- `python-telegram-bot` **22.8**
- `aiolimiter` **1.2.1**
- `apscheduler` **3.11.3**
- `cachetools` **7.3.6**
- `tzlocal` **5.4.5**
- `tornado` **6.6.2** (शुद्ध Python पैकेज, क्योंकि बिल्ड को Rust न मिल सकता है)

हमारे बिल्ड में प्लेटफ़ॉर्म की ऑटो-इंस्टॉलेशन फ़ेल हो रही थी: `uv`/git से `psutil` का बिल्ड `git` नहीं ढूँढ पाता था। इसलिए पैकेज venv (Hermes के `site-packages`) में हाथ से इंस्टॉल किए गए। अगर gateway स्टार्ट होते समय लॉग में `ModuleNotFoundError: telegram` / `apscheduler` / `aiolimiter` आए — तो उन्हें Hermes venv में इंस्टॉल करें:

```sh
VENV=/data/data/com.termux/files/usr/lib/hermes-agent/venv
# если в venv есть pip / uv:
# $VENV/bin/python -m pip install "python-telegram-bot==22.8" aiolimiter==1.2.1 apscheduler==3.11.3 cachetools==7.3.6 tzlocal==5.4.5 tornado==6.6.2
# либо через uv:
# uv pip install --python "$VENV/bin/python" ...
# либо колесами (whl, cp314/aarch64) вручную в $VENV/lib/python3.14/site-packages
```

इम्पोर्ट की जाँच:

```sh
$VENV/bin/python -c "import telegram, aiolimiter, apscheduler, cachetools, tzlocal, tornado; print('ok', telegram.__version__)"
```

> अगर `git` इंस्टॉल करके `hermes`/`uv` से डिपेंडेंसी दोबारा बनाना चाहें — तो फ़ालतू भारी पैकेज न लगाएँ; Termux में सिर्फ़ `git` होने से «Git executable not found» एरर ठीक हो जाता है।

## स्टेप 5. नेटवर्क: `api.telegram.org` तक एक्सेस

टैबलेट से जाँचें (VPN/Shadow Link चालू होने पर):

```sh
curl -sS -m 6 -o /dev/null -w '%{http_code} %{time_total}s\n' https://api.telegram.org/
```

अपेक्षित: ~0.2–0.5 सेकंड में `302`। अगर timeout/`000` आए — तो देखें [09](09-shadow-link-and-network.md)।

हमारा अनुभव:
- बिना VPN सीधा एक्सेस — timeout (प्रोवाइडर की तरफ़ IP स्तर पर ब्लॉकिंग);
- **Shadow Link → LinkNET/WARP (RU या AUTO)** — काम करता है;
- ByeDPI का Proxy मोड (SOCKS5 `127.0.0.1:1080`) — Bot API की ब्लॉकिंग नहीं पार करता;
- Shadow Link में **TG WS** — सिर्फ़ क्लाइंट Telegram के लिए MTProto, **Bot API को प्रॉक्सी नहीं करता** और Hermes की मदद नहीं करता;
- अगर आपके पास पहले से बाहरी SOCKS/HTTP-प्रॉक्सी/VPS है — तो VPN की जगह `.env` में `HTTPS_PROXY` सेट कर सकते हैं।

## स्टेप 6. चलाना और जाँच

```sh
setsid nohup hermes gateway run >> ~/.hermes/logs/gateway.log 2>&1 < /dev/null &
```

लॉग में यह दिखना चाहिए:

```
[Telegram] Connecting to Telegram ...
[Telegram] Telegram polling confirmed healthy: getUpdates progressing (generation 1)
[Telegram] Connected to Telegram (polling mode)
[Telegram] set_my_commands OK ...
```

बॉट को निजी मैसेज में «नमस्ते» लिखें। पहले जवाब में GPT-OSS-20B को 1.5–4 मिनट लग सकते हैं (जब तक मॉडल लोड/सोच रहा हो); लॉग में `response ready: ... time=... api_calls=...` आएगा।

LLM के बिना डिलीवरी की जाँच (तुरंत):

```sh
echo "Тест уведомления из Termux" | hermes send -t telegram
# вывод: Sent to telegram home channel (chat_id: ...)
```

## स्टेप 7. बदलावों के बाद रीस्टार्ट

`.env`/`config.yaml` बदलने के बाद gateway रीस्टार्ट करें ([`scripts/restart_gateway.py`](../../scripts/restart_gateway.py)):

```sh
python /data/local/tmp/restart_gateway.py
```

पुराना gateway ~3–30 सेकंड में बंद होता है (पोर्ट 8642 का इंतज़ार), नया ~20–60 सेकंड में उठता है, Telegram polling अगले ~10–20 सेकंड में जुड़ जाता है। मॉडल स्विच करते समय (स्लॉट बदलना) gateway भी रीस्टार्ट होता है — यह सामान्य है, बॉट वापस आने पर मैसेज पकड़ लेता है।

## आम समस्याएँ

| लक्षण | कारण / समाधान |
|---|---|
| लॉग में `Telegram network error` / `ReadError` / `RECORD_LAYER_FAILURE` | टनल/नेटवर्क गायब हो गया। `tun0`, `curl api.telegram.org`, Shadow Link, बैटरी जाँचें। नेटवर्क लौटने पर gateway खुद दोबारा जुड़ जाता है |
| `ConnectError('All connection attempts failed')` | `api.telegram.org` तक एक्सेस नहीं है (VPN बंद/गलत मोड) |
| बॉट चुप है, पर polling healthy है | मॉडल धीमा/व्यस्त है (देखें `gateway.log`, `response ready`), या आप `TELEGRAM_ALLOWED_USERS` में नहीं हैं, या बॉट उस चैट में नहीं है |
| `ModuleNotFoundError: telegram` | Hermes venv में डिपेंडेंसी इंस्टॉल नहीं हैं (स्टेप 4) |
| `[OUT-OF-BAND USER MESSAGE ...]` या कच्चा JSON `{"tool":...}` वाले जवाब | कमज़ोर मॉडल «Универсал 14B» सक्रिय है। `model_control.py` से «Умный универсал» (GPT-OSS-20B) पर स्विच करें |
| `set_my_commands` 60 कमांड की सीमा पर शिकायत करता है | सामान्य है: Hermes लिखता है «60 commands registered, 5 hidden (over 60 limit)» |
| मुझे रिमाइंडर/नोटिफिकेशन चाहिए | देखें [06-cron-and-notifications.md](06-cron-and-notifications.md); साधारण मैसेज के लिए `hermes send -t telegram` या no-agent cron इस्तेमाल करें |
