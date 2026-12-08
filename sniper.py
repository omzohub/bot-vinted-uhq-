#!/usr/bin/env python3
"""Vinted sniper -> Telegram (photo + carte + boutons). Conçu pour GitHub Actions."""
import html
import json
import os
import random
import re
import sys
import time
from pathlib import Path

import requests as rq
from curl_cffi import requests as cr

import config

BASE = "https://www.vinted.fr"
API = BASE + "/api/v2/catalog/items"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
PROXY = os.environ.get("PROXY_URL") or None
STATE_FILE = Path(os.environ.get("STATE_FILE", "state/seen.json"))
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", "240"))
LOOP_EVERY = int(os.environ.get("LOOP_EVERY", "30"))

SIZE_RE = re.compile(r"(?<![A-Z0-9])(XXS|XS|S|M|L|XL|XXL|XXXL|[2-5]XL)(?![A-Z0-9])")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Blocked(Exception):
    pass


# ───────────── état (dédoublonnage) ─────────────
def load_state():
    try:
        st = json.loads(STATE_FILE.read_text())
    except Exception:
        st = {}
    st.setdefault("seen", {})
    st.setdefault("last_warn", 0)
    cutoff = time.time() - 3 * 86400
    st["seen"] = {k: v for k, v in st["seen"].items() if v > cutoff}
    return st


def save_state(st):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(st))


# ───────────── Vinted ─────────────
def new_session():
    s = cr.Session(
        impersonate="chrome",
        proxies={"http": PROXY, "https": PROXY} if PROXY else None,
    )
    s.headers.update({
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    })
    r = s.get(BASE + "/", timeout=25)
    if r.status_code in (403, 429):
        raise Blocked(f"page d'accueil {r.status_code}")
    return s


def fetch(s, query):
    params = {
        "search_text": query,
        "price_to": config.MAX_PRICE,
        "currency": "EUR",
        "order": "newest_first",
        "per_page": 48,
        "page": 1,
        "status_ids": config.STATUS_IDS,
    }
    r = s.get(API, params=params, timeout=25)
    if r.status_code == 401:
        s.get(BASE + "/", timeout=25)
        r = s.get(API, params=params, timeout=25)
    if r.status_code in (401, 403, 429):
        raise Blocked(f"API {r.status_code}")
    r.raise_for_status()
    return r.json().get("items", [])


# ───────────── filtres ─────────────
def money(v):
    if isinstance(v, dict):
        v = v.get("amount")
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def adult_size(size):
    if not size:
        return config.ALLOW_UNKNOWN_SIZE
    s = str(size).upper().strip()
    if re.search(r"\b(ANS?|YEARS?|MOIS|MONTHS?|CM|Y)\b", s):
        return False
    if SIZE_RE.search(s):
        return True
    m = re.match(r"^(\d{2})(?:[.,]5)?\b", s)
    return bool(m and 34 <= int(m.group(1)) <= 54)


def match_group(it):
    text = f"{it.get('title', '')} {it.get('brand_title', '')}".lower()
    if re.search(config.FAKE_RE, text, re.I) or re.search(config.KIDS_RE, text, re.I):
        return None
    for g in config.SEARCHES:
        if all(k in text for k in g["must_all"]) and (
            not g["must_any"] or any(k in text for k in g["must_any"])
        ):
            return g
    return None


def item_ts(it):
    hr = (it.get("photo") or {}).get("high_resolution") or {}
    for v in (hr.get("timestamp"), it.get("created_at_ts")):
        if v and str(v).isdigit():
            return int(v)
    return None


# ───────────── Telegram ─────────────
def eur(v):
    return f"{v:.2f}".replace(".", ",") + " €"


def ago(ts):
    if not ts:
        return None
    m = max(0, int((time.time() - ts) / 60))
    if m < 1:
        return "à l'instant"
    if m < 60:
        return f"il y a {m} min"
    return f"il y a {m // 60} h {m % 60:02d}"


def build_caption(it, g, price, total, pct, ts):
    e = html.escape
    badge = "🔥🔥" if pct >= 60 else "🔥" if pct >= 40 else "✅"
    user = it.get("user") or {}
    title = (it.get("title") or "")[:80]
    lines = [
        f"{badge} <b>{e(g['name'].upper())}</b>",
        f"<b>{e(title)}</b>",
        "",
        f"💰 <b>{eur(price)}</b>"
        + (f"  <i>(≈ {eur(total)} avec frais)</i>" if total and total > price + 0.01 else ""),
        f"📉 <b>-{max(pct, 0)}%</b> vs ~{g['ref_price']} € (prix marché)",
        "",
        f"📏 Taille : <b>{e(str(it.get('size_title') or '?'))}</b>",
        f"✨ État : {e(str(it.get('status') or '?'))}",
        f"🏷️ Marque : {e(str(it.get('brand_title') or '?'))}",
    ]
    rep = user.get("feedback_reputation")
    seller = e(str(user.get("login") or "?"))
    if isinstance(rep, (int, float)) and rep > 0:
        seller += f" · ⭐ {rep * 5:.1f}/5"
    lines.append(f"👤 {seller}")
    if it.get("favourite_count"):
        lines.append(f"❤️ {it['favourite_count']} favori(s)")
    a = ago(ts)
    if a:
        lines.append(f"🕐 Posté {a}")
    return "\n".join(lines)


def tg(method, **kw):
    r = rq.post(f"https://api.telegram.org/bot{TOKEN}/{method}", timeout=30, **kw)
    if r.status_code == 429:
        try:
            time.sleep(min(int(r.json()["parameters"]["retry_after"]), 30))
            r = rq.post(f"https://api.telegram.org/bot{TOKEN}/{method}", timeout=30, **kw)
        except Exception:
            pass
    return r


def send_alert(s, it, g, price, total, pct, ts):
    cap = build_caption(it, g, price, total, pct, ts)
    iid = it.get("id")
    url = it.get("url") or f"{BASE}/items/{iid}"
    user = it.get("user") or {}
    seller_url = user.get("profile_url") or f"{BASE}/member/{user.get('id', '')}"
    markup = {"inline_keyboard": [[
        {"text": "🛒 Voir l'annonce", "url": url},
        {"text": "👤 Vendeur", "url": seller_url},
    ]]}
    photo = (it.get("photo") or {}).get("full_size_url") or (it.get("photo") or {}).get("url")
    if photo:
        r = tg("sendPhoto", json={"chat_id": CHAT, "photo": photo, "caption": cap,
                                  "parse_mode": "HTML", "reply_markup": markup})
        if r.ok:
            return True
        log("sendPhoto(url) KO:", r.text[:150])
        try:
            img = (s or rq).get(photo, timeout=25).content
            r = tg("sendPhoto",
                   data={"chat_id": CHAT, "caption": cap, "parse_mode": "HTML",
                         "reply_markup": json.dumps(markup)},
                   files={"photo": ("item.jpg", img, "image/jpeg")})
            if r.ok:
                return True
        except Exception as ex:
            log("upload photo KO:", ex)
    r = tg("sendMessage", json={"chat_id": CHAT, "text": cap, "parse_mode": "HTML",
                                "reply_markup": markup})
    return r.ok


def warn_blocked(st, reason):
    if time.time() - st.get("last_warn", 0) < 6 * 3600:
        return
    st["last_warn"] = time.time()
    tg("sendMessage", json={"chat_id": CHAT, "parse_mode": "HTML", "text":
        f"⚠️ <b>Vinted bloque le bot</b> ({html.escape(reason)}).\n"
        "Ajoute un proxy FR résidentiel dans le secret <code>PROXY_URL</code>."})


# ───────────── boucle ─────────────
def cycle(s, st):
    seen, items = st["seen"], {}
    for g in config.SEARCHES:
        for q in g["queries"]:
            try:
                raw = fetch(s, q)
                log(f"fetch '{q}' -> {len(raw)} items")
                for it in raw:
                    items[str(it.get("id"))] = it
            except Blocked:
                raise
            except Exception as ex:
                log(f"requête '{q}' KO:", ex)
            time.sleep(random.uniform(1.0, 2.5))

    now, found = time.time(), []
    for iid, it in items.items():
        if iid in seen:
            continue
        g = match_group(it)
        price = money(it.get("price"))
        ts = item_ts(it)
        age_min = round((now - ts) / 60) if ts else None
        ok = (
            g and price is not None
            and config.MIN_PRICE <= price <= config.MAX_PRICE
            and adult_size(it.get("size_title"))
            and (ts is None or now - ts <= config.MAX_AGE_MIN * 60)
        )
        if not ok:
            log(f"SKIP {iid} | group={g and g['name']} price={price} "
                f"size={it.get('size_title')} age={age_min}min")
            seen[iid] = now
            continue
        total = money(it.get("total_item_price"))
        pct = round((1 - price / g["ref_price"]) * 100)
        found.append((pct, iid, it, g, price, total, ts))

    found.sort(key=lambda x: -x[0])
    sent = 0
    for pct, iid, it, g, price, total, ts in found[: config.MAX_ALERTS_PER_RUN]:
        if send_alert(s, it, g, price, total, pct, ts):
            seen[iid] = now
            sent += 1
        time.sleep(1.1)
    log(f"{len(items)} annonces vues, {len(found)} à alerter, {sent} envoyées")


def test_message():
    fake = {
        "id": 0, "title": "Nike Tech Fleece veste grise (TEST)", "brand_title": "Nike",
        "size_title": "M", "status": "Très bon état", "favourite_count": 7,
        "user": {"login": "vendeur_test", "feedback_reputation": 0.98},
        "photo": {"full_size_url": "https://picsum.photos/700/700"},
        "url": BASE,
    }
    g = {"name": "Nike Tech Fleece", "ref_price": 70}
    send_alert(None, fake, g, 22.0, 23.4, 69, int(time.time()) - 180)


def main():
    if not TOKEN or not CHAT:
        sys.exit("TELEGRAM_BOT_TOKEN et TELEGRAM_CHAT_ID sont requis")
    if "--test" in sys.argv:
        test_message()
        return
    st, t0, s = load_state(), time.time(), None
    while True:
        try:
            if s is None:
                s = new_session()
            cycle(s, st)
        except Blocked as ex:
            log("BLOQUÉ:", ex)
            warn_blocked(st, str(ex))
            break
        except Exception as ex:
            log("erreur:", ex)
            s = None
        save_state(st)
        if time.time() - t0 + LOOP_EVERY > RUN_SECONDS:
            break
        time.sleep(LOOP_EVERY)
    save_state(st)


if __name__ == "__main__":
    main()