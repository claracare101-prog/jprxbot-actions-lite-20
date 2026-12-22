#!/usr/bin/env python3
"""@JprxBot rumah cadangan 20 (terakhir) — GitHub Actions, polling lite.

Rumah utama: bot lengkap polling di VM Muse. Cadangan webhook:
1+2 Cloudflare, 3 Netlify, 4 Vercel, 5 Supabase, dst. Rumah ini beda
sendiri: bukan webhook, tapi job GitHub Actions yang di-Run manual
(workflow_dispatch) lalu polling getUpdates maks ~5,5 jam. Itu tombol
daruratnya: mesin mati + rumah webhook ikut bermasalah -> Run workflow.

Telegram: webhook dan getUpdates saling eksklusif, dan dua polling
bersamaan = 409 Conflict. Jadi script ini:
- cek getWebhookInfo dulu; webhook rumah lain aktif -> log + exit,
  kecuali FORCE=1 (input force di Run workflow) yang menghapus webhook
  dulu lalu ambil alih polling;
- getUpdates kena 409 (bot utama / polling lain hidup) -> log + exit,
  tidak melawan;
- tombol Kembali ke Rumah Utama = deleteWebhook + exit job (supaya bot
  utama bisa polling tanpa conflict);
- tombol Pindah Cadangan 1/2/3/4 = setWebhook ke rumah tujuan + exit job.

Secret HANYA dari env (GitHub Actions Secrets): BOT_TOKEN,
RUMAH1_WEBHOOK_SECRET, RUMAH2_WEBHOOK_SECRET, RUMAH3_WEBHOOK_SECRET,
RUMAH4_WEBHOOK_SECRET. Tidak ada secret di kode/repo/log: log tidak
pernah mencetak token, secret, atau URL webhook (URL webhook memuat
secret rumah tujuan). Repo ini publik supaya menit Actions gratis
tanpa batas; yang publik cuma kode lite + URL rumah (terlindungi
secret webhook masing-masing), bukan kredensial apa pun.

Stdlib saja, tanpa pip. Hanya user 6552817781 yang dilayani.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ALLOWED_USER_ID = int(os.environ.get("ALLOWED_USER_ID", "6552817781"))
# Maks ~5,5 jam; workflow timeout 350 menit jadi pagar luarnya.
MAX_RUNTIME_SECONDS = int(os.environ.get("MAX_RUNTIME_SECONDS", str(5 * 3600 + 1800)))
POLL_TIMEOUT = 25  # long-poll getUpdates (detik)

MENU = ("🚨 Mode darurat @JprxBot (rumah cadangan 20, GitHub Actions)\n"
        "Bot utama di mesin Jprx lagi offline, ini versi lite polling "
        "darurat (jalan maks ~5,5 jam per Run workflow).\n\n"
        "/cuaca [kota] — cuaca (default Jakarta)\n"
        "/crypto — harga BTC/ETH/SOL\n"
        "/kurs — USD ke IDR\n"
        "/gambar <deskripsi> — buat gambar langsung\n"
        "/status — status cadangan\n"
        "🎮 /games — 12 game kita https://jprx-games.jprx.workers.dev/\n"
        "🏠 Ganti Rumah — pindah rumah pakai tombol\n"
        "Chat bebas dijawab 47 AI gratis rumah utama (kunci via secret AI_KEYS_JSON).\n"
        "Fitur lengkap balik sendiri saat mesin Jprx hidup lagi.")
BUTTONS = {"inline_keyboard": [
    [{"text": "🖼 Buat Gambar", "callback_data": "gambar"},
     {"text": "🏠 Ganti Rumah", "callback_data": "rumah"}],
    [{"text": "🌦 Cuaca", "callback_data": "cuaca"},
     {"text": "🪙 Crypto", "callback_data": "crypto"}],
    [{"text": "💱 Kurs", "callback_data": "kurs"},
     {"text": "🎮 Games", "url": "https://jprx-games.jprx.workers.dev/"}],
    [{"text": "❓ Bantuan", "callback_data": "bantuan"}],
]}
RUMAH_BUTTONS = {"inline_keyboard": [
    [{"text": "🏠 Kembali ke Rumah Utama", "callback_data": "rumah_utama"}],
    [{"text": "☁️ Pindah ke Cadangan 1 Cloudflare", "callback_data": "rumah_cadangan1"}],
    [{"text": "☁️ Pindah ke Cadangan 2 Cloudflare", "callback_data": "rumah_cadangan2"}],
    [{"text": "🌐 Pindah ke Cadangan 3 Netlify", "callback_data": "rumah_cadangan3"}],
    [{"text": "▲ Pindah ke Cadangan 4 Vercel", "callback_data": "rumah_cadangan4"}],
    [{"text": "📍 Status Rumah Aktif", "callback_data": "rumah_status"}],
    [{"text": "⬅️ Kembali", "callback_data": "bantuan"}],
]}
# Tujuan tombol pindah: nama tampil + base URL + nama secret di env rumah ini.
# URL rumah bukan secret (webhook-nya dilindungi secret masing-masing).
RUMAH_TUJUAN = {
    "rumah_cadangan1": ("Cadangan 1 Cloudflare",
                        "https://jprxbot-lite.jprx.workers.dev",
                        "RUMAH1_WEBHOOK_SECRET"),
    "rumah_cadangan2": ("Cadangan 2 Cloudflare",
                        "https://jprxbot-lite-2.jprx.workers.dev",
                        "RUMAH2_WEBHOOK_SECRET"),
    "rumah_cadangan3": ("Cadangan 3 Netlify",
                        "https://jprxbot-lite-3.netlify.app",
                        "RUMAH3_WEBHOOK_SECRET"),
    "rumah_cadangan4": ("Cadangan 4 Vercel",
                        "https://jprxbot-lite-4.vercel.app",
                        "RUMAH4_WEBHOOK_SECRET"),
}
EXIT = "exit"  # sinyal handle_update: berhenti polling, akhiri job


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- HTTP ----
def http_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "JprxBot-Lite/20.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def http_get_json(url, timeout=25):
    return json.loads(http_get(url, timeout)[2].decode("utf-8", "replace"))


def telegram(method, params, token=None, timeout=30):
    """Panggil Bot API. Tidak pernah me-log URL (memuat token)."""
    token = token if token is not None else os.environ.get("BOT_TOKEN", "")
    if not token:
        return {"ok": False, "description": "BOT_TOKEN belum diisi di Actions Secrets"}
    data = json.dumps(params).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}", data=data,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"ok": False, "error_code": e.code,
                    "description": f"HTTP {e.code}"}
    except Exception as e:  # jangan log URL/pesan yang bisa memuat token
        return {"ok": False, "description": type(e).__name__}


def send(chat_id, text, extra=None, token=None):
    params = {"chat_id": chat_id, "text": str(text)[:4000]}
    if extra:
        params.update(extra)
    return telegram("sendMessage", params, token=token)


def send_photo_bytes(chat_id, img, caption, token=None):
    token = token if token is not None else os.environ.get("BOT_TOKEN", "")
    if not token:
        return {"ok": False, "description": "BOT_TOKEN belum diisi"}
    boundary = "----jprx" + uuid.uuid4().hex
    body = b""
    for name, value in (("chat_id", str(chat_id)), ("caption", caption[:1000])):
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f'name="{name}"\r\n\r\n{value}\r\n').encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; "
             'name="photo"; filename="gambar.jpg"\r\n'
             "Content-Type: image/jpeg\r\n\r\n").encode() + img
    body += f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendPhoto", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        return {"ok": False, "description": type(e).__name__}


# ------------------------------------------------------------- perintah ----
def cmd_cuaca(arg):
    kota = arg.strip() or "Jakarta"
    geo = http_get_json("https://geocoding-api.open-meteo.com/v1/search?"
                        + urllib.parse.urlencode(
                            {"name": kota, "count": 1, "language": "id"}))
    if not geo.get("results"):
        return f"Kota {kota} tidak ketemu."
    g = geo["results"][0]
    fc = http_get_json("https://api.open-meteo.com/v1/forecast?"
                       + urllib.parse.urlencode({
                           "latitude": g["latitude"], "longitude": g["longitude"],
                           "current": "temperature_2m,relative_humidity_2m,weather_code",
                           "daily": "temperature_2m_max,temperature_2m_min,"
                                    "precipitation_probability_max",
                           "timezone": "auto", "forecast_days": 1}))
    c, d = fc["current"], fc["daily"]
    return (f"🌦 {g['name']}: {c['temperature_2m']}°C, lembap "
            f"{c['relative_humidity_2m']}%\n"
            f"Hari ini {d['temperature_2m_min'][0]}–{d['temperature_2m_max'][0]}°C, "
            f"peluang hujan maks {d['precipitation_probability_max'][0]}%.")


def cmd_crypto():
    data = http_get_json(
        "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum,solana"
        "&vs_currencies=usd&include_24hr_change=true")
    lines = ["🪙 Harga crypto (CoinGecko)"]
    for coin, sym in [("bitcoin", "BTC"), ("ethereum", "ETH"), ("solana", "SOL")]:
        v = data[coin]
        lines.append(f"{sym}: ${v['usd']:,} ({v['usd_24h_change']:+.2f}% 24 jam)")
    return "\n".join(lines)


def cmd_kurs():
    try:
        data = http_get_json("https://open.er-api.com/v6/latest/USD")
        idr = data["rates"]["IDR"]
        tanggal = (data.get("time_last_update_utc") or "")[:16]
        return f"💱 1 USD = Rp{idr:,.0f} (kurs {tanggal}, open.er-api)"
    except Exception:
        data = http_get_json("https://api.frankfurter.app/latest?from=USD&to=IDR")
        return f"💱 1 USD = Rp{data['rates']['IDR']:,.0f} (kurs {data['date']}, Frankfurter)"


def chat_rate_limited(status, out):
    return status in (402, 429) or bool(
        re.search(r"free limit reached|rate limit|too many requests",
                  out or "", re.I))


# 43 AI berkunci rumah utama (47 total; kunci HANYA dari secret
# AI_KEYS_JSON GitHub Actions, repo ini publik jadi tidak ditanam).
AI_ROWS = [{'id': 'vaaya', 'nama': 'Vaaya — openai/gpt-oss-120b:free', 'model': 'openai/gpt-oss-120b:free', 'base': 'https://vaaya.ai/api/llm/v1', 'berkunci': True}, {'id': 'tokenrouter', 'nama': 'TokenRouter — deepseek/deepseek-v4.1-flash-1017-free', 'model': 'deepseek/deepseek-v4.1-flash-1017-free', 'base': 'https://api.tokenrouter.com/v1', 'berkunci': True}, {'id': 'dlnew', 'nama': 'dl.new — deepseek/deepseek-v4.1-flash-1017', 'model': 'deepseek/deepseek-v4.1-flash-1017', 'base': 'https://api.dl.new/v1', 'berkunci': True}, {'id': 'ciora', 'nama': 'Ciora — ciora-ai-free', 'model': 'ciora-ai-free', 'base': 'https://ciora.id/v1', 'berkunci': True}, {'id': 'inferway', 'nama': 'Inferway — inferway/qwen3.8-27b-uncensored', 'model': 'inferway/qwen3.8-27b-uncensored', 'base': 'https://api.inferway.ai/v1', 'berkunci': True}, {'id': 'yapi', 'nama': 'Y-API — deepseek/deepseek-v4-flash', 'model': 'deepseek/deepseek-v4-flash', 'base': 'https://api.y-api.bestvirtualgoods.com/v1', 'berkunci': True}, {'id': 'neosantara', 'nama': 'Neosantara — solar-mini-4.5-free', 'model': 'solar-mini-4.5-free', 'base': 'https://api.neosantara.xyz/v1', 'berkunci': True}, {'id': 'bharatrouter', 'nama': 'BharatRouter — gpt-oss-120b', 'model': 'gpt-oss-120b', 'base': 'https://api.bharatrouter.com/v1', 'berkunci': True}, {'id': 'broadnet', 'nama': 'BroadNet — broadnet/gemma-4-26b-a4b', 'model': 'broadnet/gemma-4-26b-a4b', 'base': 'https://inference.broadnet.ai/v1', 'berkunci': True}, {'id': 'publicai', 'nama': 'Public AI — swiss-ai/apertus-8b-instruct', 'model': 'swiss-ai/apertus-8b-instruct', 'base': 'https://api.publicai.co/v1', 'berkunci': True}, {'id': 'meganova', 'nama': 'MegaNova — mistralai/Mistral-Small-3.2-24B-Instruct-2506', 'model': 'mistralai/Mistral-Small-3.2-24B-Instruct-2506', 'base': 'https://api.meganova.ai/v1', 'berkunci': True}, {'id': 'apishare', 'nama': 'APIShare — alibaba/qwen3.7-plus:free', 'model': 'alibaba/qwen3.7-plus:free', 'base': 'https://apishare.cc/v1', 'berkunci': True}, {'id': 'bazaarlink', 'nama': 'BazaarLink — deepseek-flash-free', 'model': 'deepseek-flash-free', 'base': 'https://api.bazaarlink.ai/v1', 'berkunci': True}, {'id': 'cohere', 'nama': 'Cohere — command-a-plus-05-2026', 'model': 'command-a-plus-05-2026', 'base': 'https://api.cohere.ai/compatibility/v1', 'berkunci': True}, {'id': 'dreamprompting', 'nama': 'DreamPrompting — groq/openai/gpt-oss-120b', 'model': 'groq/openai/gpt-oss-120b', 'base': 'https://dreamprompting.com/api/v1', 'berkunci': True}, {'id': 'freeai', 'nama': 'Free.ai — qwen7b', 'model': 'qwen7b', 'base': 'https://api.free.ai/v1', 'berkunci': True}, {'id': 'hanzo', 'nama': 'Hanzo — moonshotai/kimi-k3.1-pro', 'model': 'moonshotai/kimi-k3.1-pro', 'base': 'https://api.hanzo.ai/v1', 'berkunci': True}, {'id': 'infrax', 'nama': 'InfraX — openrouter/google/gemma-4-26b-a4b-it:free', 'model': 'openrouter/google/gemma-4-26b-a4b-it:free', 'base': 'https://infrax.site/v1', 'berkunci': True}, {'id': 'internai', 'nama': 'Intern AI — intern-latest', 'model': 'intern-latest', 'base': 'https://chat.intern-ai.org.cn/api/v1', 'berkunci': True}, {'id': 'llmkiwi', 'nama': 'LLM.kiwi — auto', 'model': 'auto', 'base': 'https://api.llm.kiwi/v1', 'berkunci': True}, {'id': 'mnnai', 'nama': 'MNN AI — gpt-4o-mini', 'model': 'gpt-4o-mini', 'base': 'https://api.mnnai.ru/v1', 'berkunci': True}, {'id': 'nabh', 'nama': 'nabh.cloud — gpt-oss-20b', 'model': 'gpt-oss-20b', 'base': 'https://api.nabh.cloud/v1', 'berkunci': True}, {'id': 'raon', 'nama': 'Raon — raon-1-mini', 'model': 'raon-1-mini', 'base': 'https://raon-api.krafton.ai/v1', 'berkunci': True}, {'id': 'sandbase', 'nama': 'SandBase — deepseek/deepseek-v4.1-flash:free', 'model': 'deepseek/deepseek-v4.1-flash:free', 'base': 'https://api.sandbase.ai/v1', 'berkunci': True}, {'id': 'synap', 'nama': 'Synap — qwen3-coder-30b', 'model': 'qwen3-coder-30b', 'base': 'https://synap402.com/v1', 'berkunci': True}, {'id': 'waterfall', 'nama': 'Waterfall — nemotron-3-nano-omni-30b-a3b-reasoning-free', 'model': 'nemotron-3-nano-omni-30b-a3b-reasoning-free', 'base': 'https://api.getwaterfall.org/v1', 'berkunci': True}, {'id': 'agnes', 'nama': 'Agnes — agnes-3.0-flash', 'model': 'agnes-3.0-flash', 'base': 'https://apihub.agnes-ai.com/v1', 'berkunci': True}, {'id': 'botscanner', 'nama': 'Botscanner — autobench/beta-cost', 'model': 'autobench/beta-cost', 'base': 'https://api.autobench.org/v1', 'berkunci': True}, {'id': 'plugsky', 'nama': 'Plugsky — plugsky-micro', 'model': 'plugsky-micro', 'base': 'https://api.plugsky.com/v1', 'berkunci': True}, {'id': 'xkiro', 'nama': 'xKiro — qwen/qwen3.8-omni-flash:free', 'model': 'qwen/qwen3.8-omni-flash:free', 'base': 'https://api.xkiro.com/v1', 'berkunci': True}, {'id': 'crowllm', 'nama': 'Crowllm — glm-5.3-flash:free', 'model': 'glm-5.3-flash:free', 'base': 'https://crowllm.com/v1', 'berkunci': True}, {'id': 'grexlabs', 'nama': 'Grexlabs — auto:free', 'model': 'auto:free', 'base': 'https://www.grexlabs.in/api/v1', 'berkunci': True}, {'id': 'orcarouter', 'nama': 'Orcarouter — z-ai/glm-5.3-flash-free', 'model': 'z-ai/glm-5.3-flash-free', 'base': 'https://api.orcarouter.ai/v1', 'berkunci': True}, {'id': 'tenstorrent', 'nama': 'Tenstorrent — deepseek-ai/DeepSeek-V4.1-Flash-1017', 'model': 'deepseek-ai/DeepSeek-V4.1-Flash-1017', 'base': 'https://console.tenstorrent.com/v1', 'berkunci': True}, {'id': 'anonrouter', 'nama': 'AnonRouter — anonrouter/free', 'model': 'anonrouter/free', 'base': 'https://api.anonrouter.com/v1', 'berkunci': True}, {'id': 'meldport', 'nama': 'Meldport — gpt-5.6-luna:free', 'model': 'gpt-5.6-luna:free', 'base': 'https://api.meldport.com/v1', 'berkunci': True}, {'id': 'tokenharbor', 'nama': 'TokenHarbor — deepseek-v4.1-flash:free', 'model': 'deepseek-v4.1-flash:free', 'base': 'https://tokenharbor.ai/v1', 'berkunci': True}, {'id': 'coarena', 'nama': 'Coarena — deepseek-v4-1-flash-1017', 'model': 'deepseek-v4-1-flash-1017', 'base': 'https://coarena.ai/api/v1', 'berkunci': True}, {'id': 'devzero', 'nama': 'DevZero — openrouter/free', 'model': 'openrouter/free', 'base': 'https://shared.gateway.nautili.ai/v1', 'berkunci': True}, {'id': 'inferaft', 'nama': 'Inferaft — deepseek-v4.1-flash', 'model': 'deepseek-v4.1-flash', 'base': 'https://inferaft.com/v1', 'berkunci': True}, {'id': 'llmkita', 'nama': 'LLM KITA — ergo-1.0', 'model': 'ergo-1.0', 'base': 'https://api.llm-kita.com/api/v1', 'berkunci': True}, {'id': 'powertokens', 'nama': 'PowerTokens — glm-4.7-flash', 'model': 'glm-4.7-flash', 'base': 'https://api.powertokens.ai/v1', 'berkunci': True}, {'id': 'malibu', 'nama': 'Malibu — glm-5.3-flash-uncensored', 'model': 'glm-5.3-flash-uncensored', 'base': 'https://api.malibu.tech/v1', 'berkunci': True}]

def chat_berkunci(text):
    try:
        keys = json.loads(os.environ.get("AI_KEYS_JSON") or "{}")
    except Exception:
        keys = {}
    for row in AI_ROWS[:10]:
        key = keys.get(row["id"])
        if not key:
            continue
        body = json.dumps({"model": row["model"], "messages": [
            {"role": "system", "content": "Jawab Bahasa Indonesia santai, singkat."},
            {"role": "user", "content": text[:4000]}]}).encode()
        req = urllib.request.Request(
            row["base"].rstrip("/") + "/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + key})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                d = json.loads(r.read().decode())
            out = (d["choices"][0]["message"]["content"] or "").strip()
            if out:
                return out + "\n— " + row["nama"].split(" — ")[0]
        except Exception:
            continue
    return None


def chat_ai(text):
    out = chat_berkunci(text)
    if out:
        return out
    prompt = ("Jawab singkat Bahasa Indonesia santai. " + text)[:1500]
    url = ("https://text.pollinations.ai/" + urllib.parse.quote(prompt)
           + "?referrer=jprxbot-lite-20")
    try:
        status, _ctype, raw = http_get(url, timeout=60)
        out = raw.decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as e:
        status, out = e.code, ""
    if chat_rate_limited(status, out):
        return ("AI gratisnya lagi kena batas (1 balasan per 45 detik). "
                "Tunggu sekitar semenit lalu coba lagi ya. Perintah /cuaca, "
                "/crypto, /kurs, dan /gambar tetap bisa dipakai.")
    if status != 200 or not out or out.startswith("{"):
        return "AI gratisnya lagi tidak bisa menjawab. Coba lagi sebentar ya."
    return out + "\n— Pollinations (gratis, mode darurat)"


def image_prompt(text):
    m = re.match(r"^(?:/gambar|buat(?:kan)? gambar|gambar)\b[:\s]*(.*)$",
                 text.strip(), re.I | re.S)
    return m.group(1).strip() if m else None


def handle_text(text):
    parts = text.strip().split(maxsplit=1)
    cmd = parts[0].lower().split("@")[0] if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    try:
        if cmd in ("/start", "/menu", "/bantuan", "/help"):
            return MENU
        if cmd == "/status":
            return ("🚨 Rumah cadangan 20 aktif (GitHub Actions, polling). "
                    "Job ini berhenti sendiri maks ~5,5 jam, atau lebih cepat "
                    "lewat tombol 🏠 Ganti Rumah. Fitur lengkap kembali saat "
                    "mesin Jprx hidup.")
        if cmd == "/cuaca":
            return cmd_cuaca(arg)
        if cmd == "/crypto":
            return cmd_crypto()
        if cmd == "/kurs":
            return cmd_kurs()
        if cmd in ("/games", "/game"):
            return ("🎮 Games Kita — 12 game salju di web kita:\n"
                    "https://jprx-games.jprx.workers.dev/")
        if cmd.startswith("/"):
            return ("Perintah itu tidak ada di mode darurat. Yang bisa: "
                    "/cuaca, /crypto, /kurs, /games, /gambar <deskripsi>, /status, "
                    "/menu. Atau chat bebas saja.")
        return chat_ai(text)
    except Exception:
        return "Lagi gagal ambil data, coba lagi sebentar."


def rumah_aktif(info):
    """Nama rumah dari getWebhookInfo. JANGAN tampilkan URL-nya (ada secret)."""
    if not info.get("ok"):
        return "tidak terbaca"
    url = (info.get("result") or {}).get("url") or ""
    if not url:
        return "polling (Rumah Utama, atau rumah 20 ini)"
    if "jprxbot-lite-4" in url or "vercel.app" in url:
        return "▲ Cadangan 4 Vercel"
    if "jprxbot-lite-3" in url or "netlify" in url:
        return "🌐 Cadangan 3 Netlify"
    if "jprxbot-lite-2" in url:
        return "☁️ Cadangan 2 Cloudflare"
    if "jprxbot-lite" in url:
        return "☁️ Cadangan 1 Cloudflare"
    if "supabase.co" in url:
        return "Cadangan 5 Supabase"
    return "webhook lain"


def send_image(chat_id, prompt, sender, photo_sender):
    if not prompt:
        sender(chat_id,
               "🖼 Mau gambar apa? Tulis deskripsinya, contoh:\n"
               "/gambar kucing oren di warung kopi pagi hari, foto realistis",
               {"reply_markup": BUTTONS})
        return
    sender(chat_id, "🖼 Lagi dibuat gambarnya…")
    seed = int(time.time()) % 1_000_000_000
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
           + f"?width=768&height=768&nologo=true&seed={seed}"
             "&referrer=jprxbot-lite-20")
    try:
        status, ctype, raw = http_get(url, timeout=120)
    except urllib.error.HTTPError as e:
        status, ctype, raw = e.code, "", b""
    except Exception:
        sender(chat_id, "🖼 Gambar gratisnya lagi tidak bisa dihubungi. "
                        "Coba lagi sebentar ya.", {"reply_markup": BUTTONS})
        return
    if status != 200 or not ctype.startswith("image/") or not raw:
        sender(chat_id,
               "🖼 Gambar gratisnya lagi kena batas kuota (1 gambar per 45 "
               "detik). Tunggu sekitar semenit lalu coba lagi ya, "
               "deskripsinya kirim ulang saja.", {"reply_markup": BUTTONS})
        return
    res = photo_sender(chat_id, raw,
                       f"🖼 {prompt[:200]}\n— Pollinations Classic "
                       "(gratis, mode darurat)")
    if not res.get("ok"):
        sender(chat_id, "🖼 Gambarnya jadi tapi gagal terkirim ke Telegram. "
                        "Coba lagi sebentar ya.", {"reply_markup": BUTTONS})


# -------------------------------------------------------------- handler ----
def handle_update(update, sender=None, tg=None, photo_sender=None, env=None):
    """Proses satu update. Return EXIT kalau job harus berhenti (pindah
    rumah / kembali utama), selain itu None. False = user tidak dilayani."""
    env = os.environ if env is None else env
    tg = tg or (lambda method, params: telegram(method, params))
    sender = sender or (lambda chat_id, text, extra=None: send(chat_id, text, extra))
    photo_sender = photo_sender or send_photo_bytes
    allowed = str(env.get("ALLOWED_USER_ID", ALLOWED_USER_ID))

    cb = update.get("callback_query")
    if cb:
        if str((cb.get("from") or {}).get("id")) != allowed:
            return False
        tg("answerCallbackQuery", {"callback_query_id": cb.get("id")})
        chat_id = ((cb.get("message") or {}).get("chat") or {}).get("id")
        if not chat_id:
            return None
        data = cb.get("data") or ""
        if data == "rumah":
            info = tg("getWebhookInfo", {})
            sender(chat_id,
                   f"🏠 Ganti Rumah\nKamu lagi di Rumah Cadangan 20 "
                   f"(GitHub Actions, polling).\nRumah aktif sekarang: "
                   f"{rumah_aktif(info)}\nTelegram cuma mengizinkan satu "
                   "rumah aktif dalam satu waktu. Pilih rumah tujuan, "
                   "nanti diminta konfirmasi dulu. Pindah = job ini berhenti.",
                   {"reply_markup": RUMAH_BUTTONS})
        elif data == "rumah_utama" or data in RUMAH_TUJUAN:
            tujuan = ("🏠 Rumah Utama (bot lengkap di mesin Jprx)"
                      if data == "rumah_utama" else RUMAH_TUJUAN[data][0])
            sender(chat_id,
                   f"Yakin pindah ke {tujuan}?\nRumah 20 ini berhenti "
                   "(job GitHub Actions selesai), rumah tujuan yang ambil alih.",
                   {"reply_markup": {"inline_keyboard": [
                       [{"text": "✅ Ya, pindah", "callback_data": f"rumah_ya:{data}"}],
                       [{"text": "❌ Batal", "callback_data": "rumah"}],
                   ]}})
        elif data == "rumah_ya:rumah_utama":
            res = tg("deleteWebhook", {"drop_pending_updates": False})
            sender(chat_id,
                   "🏠 Webhook dimatikan dan rumah 20 berhenti. Rumah Utama "
                   "(bot lengkap di mesin Jprx) ambil alih lagi. "
                   "Kirim /menu buat cek." if res.get("ok")
                   else f"Gagal pindah: {res.get('description')}")
            return EXIT if res.get("ok") else None
        elif data.startswith("rumah_ya:") and data.split(":", 1)[1] in RUMAH_TUJUAN:
            nama, base, secret_name = RUMAH_TUJUAN[data.split(":", 1)[1]]
            secret = env.get(secret_name, "")
            if not secret:
                sender(chat_id, f"Secret {nama} belum terpasang di rumah ini "
                                "(Actions Secrets). Rumah 20 tetap jalan.")
            else:
                # URL webhook memuat secret: kirim ke Telegram saja,
                # jangan pernah di-log / ditampilkan ke chat.
                res = tg("setWebhook", {"url": f"{base}/webhook/{secret}",
                                        "drop_pending_updates": True})
                sender(chat_id,
                       f"🏠 Pindah ke {nama}. Rumah 20 berhenti, {nama} yang "
                       "menjawab sekarang. Kirim /menu buat cek."
                       if res.get("ok")
                       else f"Gagal pindah: {res.get('description')}")
                return EXIT if res.get("ok") else None
        elif data == "rumah_status":
            info = tg("getWebhookInfo", {})
            sender(chat_id, f"📍 Rumah aktif sekarang: {rumah_aktif(info)}",
                   {"reply_markup": RUMAH_BUTTONS})
        elif data == "gambar":
            sender(chat_id,
                   "🖼 Mau gambar apa? Balas pesan ini dengan deskripsinya, "
                   "contoh: kucing oren di warung kopi pagi hari, foto realistis",
                   {"reply_markup": {"force_reply": True}})
        elif data == "bantuan":
            sender(chat_id, MENU, {"reply_markup": BUTTONS})
        else:
            sender(chat_id, handle_text("/" + data), {"reply_markup": BUTTONS})
        return None

    msg = update.get("message") or {}
    if str((msg.get("from") or {}).get("id")) != allowed:
        return False
    chat_id = (msg.get("chat") or {}).get("id")
    if not chat_id:
        return False
    text = msg.get("text") or ""
    if text:
        reply_to = (msg.get("reply_to_message") or {}).get("text") or ""
        prompt = text.strip() if "Mau gambar apa" in reply_to else image_prompt(text)
        if prompt is not None:
            send_image(chat_id, prompt, sender, photo_sender)
        else:
            is_menu = bool(re.match(r"/(start|menu|bantuan|help)\b",
                                    text.strip(), re.I))
            sender(chat_id, handle_text(text),
                   {"reply_markup": BUTTONS} if is_menu else None)
    else:
        sender(chat_id, "Di mode darurat aku cuma bisa teks. Kirim /menu "
                        "buat lihat yang bisa dipakai.")
    return None


# ----------------------------------------------------------------- loop ----
def preflight(tg, force):
    """Cek webhook sebelum polling. Return (boleh_jalan, pesan_log).
    Webhook aktif + tanpa force = jangan polling (rumah lain lagi tugas).
    Force = deleteWebhook dulu, ambil alih."""
    info = tg("getWebhookInfo", {})
    if not info.get("ok"):
        return False, (f"getWebhookInfo gagal ({info.get('description')}); "
                       "berhenti, tidak polling buta.")
    url = (info.get("result") or {}).get("url") or ""
    if not url:
        return True, "Webhook kosong, aman polling."
    aktif = rumah_aktif(info)
    if not force:
        return False, (f"Webhook rumah lain lagi aktif ({aktif}). Rumah 20 "
                       "TIDAK polling supaya tidak rebutan. Kalau memang "
                       "mau ambil alih, Run workflow lagi dengan force=true.")
    res = tg("deleteWebhook", {"drop_pending_updates": False})
    if not res.get("ok"):
        return False, f"Force: deleteWebhook gagal ({res.get('description')})."
    return True, f"Force: webhook {aktif} dimatikan, rumah 20 ambil alih polling."


def poll_loop(tg=None, handler=None, max_runtime=None, now=time.monotonic,
              sleep=time.sleep):
    """Loop getUpdates sampai: waktu habis, handler minta EXIT, atau 409.
    Return kode exit: 0 normal/pindah, 1 conflict 409."""
    tg = tg or (lambda method, params, **kw: telegram(method, params, **kw))
    handler = handler or handle_update
    deadline = now() + (MAX_RUNTIME_SECONDS if max_runtime is None else max_runtime)
    offset = None
    failures = 0
    while now() < deadline:
        params = {"timeout": POLL_TIMEOUT,
                  "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        res = tg("getUpdates", params, timeout=POLL_TIMEOUT + 15)
        if not res.get("ok"):
            if res.get("error_code") == 409:
                log("409 Conflict: ada polling lain yang hidup (bot utama "
                    "mesin Jprx / rumah polling lain). Rumah 20 berhenti, "
                    "tidak melawan. Kalau bot utama sudah sehat, ini normal.")
                return 1
            failures += 1
            log(f"getUpdates gagal ({res.get('description')}), "
                f"percobaan {failures}, tunggu sebentar.")
            if failures >= 10:
                log("getUpdates gagal 10x berturut-turut, rumah 20 berhenti.")
                return 1
            sleep(min(30, 2 * failures))
            continue
        failures = 0
        for update in res.get("result") or []:
            offset = update["update_id"] + 1
            try:
                if handler(update) == EXIT:
                    log("Pindah rumah / kembali utama: rumah 20 berhenti.")
                    return 0
            except Exception as e:
                log(f"Handler error ({type(e).__name__}), lanjut.")
    log("Waktu maks rumah 20 habis (~5,5 jam). Job selesai; Run workflow "
        "lagi kalau daruratnya masih lanjut.")
    return 0


def main():
    if not os.environ.get("BOT_TOKEN"):
        log("BOT_TOKEN belum diisi di GitHub Actions Secrets. Isi dulu di "
            "Settings > Secrets and variables > Actions, lalu Run workflow lagi.")
        return 1
    force = os.environ.get("FORCE", "").strip().lower() in ("1", "true", "yes")
    tg = lambda method, params, **kw: telegram(method, params, **kw)  # noqa: E731
    ok, pesan = preflight(tg, force)
    log(pesan)
    if not ok:
        # Run terjadwal yang skip (webhook rumah lain aktif) bukan kegagalan.
        return 0 if os.environ.get("GITHUB_EVENT_NAME") == "schedule" else 1
    me = tg("getMe", {})
    if me.get("ok"):
        log(f"Rumah 20 online polling sebagai @{(me.get('result') or {}).get('username')}")
    kode = poll_loop(tg=tg)
    # 409 saat run terjadwal = bot utama hidup, rumah ini memang harus mundur.
    if kode == 1 and os.environ.get("GITHUB_EVENT_NAME") == "schedule":
        log("Run terjadwal mundur: rumah aktif lain yang pegang bot.")
        return 0
    return kode


if __name__ == "__main__":
    sys.exit(main())
