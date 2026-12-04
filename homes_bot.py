"""
Երևանի էժան տների/բնակարանների բոտ (list.am -> Telegram)

Աշխատում է GitHub Actions-ով ամեն ժամ։ Որոնումները searches.json-ում են.
այնտեղ կարող ես փոխել գինը, մակերեսը կամ ավելացնել նոր որոնում։

Միջավայրի փոփոխականներ (GitHub secrets).
  HOME_TOKEN        - նոր Telegram բոտի token-ը (BotFather)
  TELEGRAM_CHAT_ID  - քո chat id-ն (նույնն է, ինչ Mercedes բոտում)
"""
import json
import os
import re
import sys
import time

from bs4 import BeautifulSoup
from curl_cffi import requests

TOKEN = os.environ.get("HOME_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
QUIET = os.environ.get("QUIET", "1") == "1"   # նոր չկա -> ոչինչ չգրի

BASE = os.path.dirname(os.path.abspath(__file__))
SEARCHES_FILE = os.path.join(BASE, "searches.json")
SEEN_FILE = os.path.join(BASE, "seen_homes.json")
CHAT_FILE = os.path.join(BASE, "chat_id.txt")
API = f"https://api.telegram.org/bot{TOKEN}"

FIRST_RUN_LIMIT = 5   # առաջին անգամ ամեն որոնումից միայն 5 հատ, որ չաթը չլցվի
MAX_PER_RUN = 25      # մեկ անգամում ամեն որոնումից առավելագույնը


# ---------- Telegram ----------
def get_chat_id():
    if CHAT_ID:
        return CHAT_ID
    if os.path.exists(CHAT_FILE):
        saved = open(CHAT_FILE, encoding="utf-8").read().strip()
        if saved:
            return saved
    r = requests.get(f"{API}/getUpdates", timeout=30).json()
    chats = [u["message"]["chat"]["id"] for u in r.get("result", []) if "message" in u]
    if not chats:
        me = requests.get(f"{API}/getMe", timeout=30).json()
        name = (me.get("result") or {}).get("username", "?")
        sys.exit(f"Token-ը պատկանում է @{name} բոտին, որին նոր հաղորդագրություն չկա։ "
                 "Բաց արա հենց այդ բոտը Telegram-ում, գրիր /start, հետո նորից գործարկիր։")
    chat_id = str(chats[-1])
    open(CHAT_FILE, "w", encoding="utf-8").write(chat_id)
    return chat_id


def send(chat_id, text, photo=None):
    if photo:
        r = requests.post(f"{API}/sendPhoto", timeout=30,
                          data={"chat_id": chat_id, "photo": photo, "caption": text[:1000]})
        if r.status_code == 200:
            time.sleep(1.2)
            return
    requests.post(f"{API}/sendMessage", timeout=30,
                  data={"chat_id": chat_id, "text": text,
                        "disable_web_page_preview": "true"})
    time.sleep(1.2)


# ---------- list.am ----------
def fetch(url):
    r = None
    for browser in ("chrome", "chrome124", "safari"):
        try:
            r = requests.get(url, impersonate=browser, timeout=30,
                             headers={"Accept-Language": "hy,ru;q=0.8,en;q=0.6"})
            print(f"[{browser}] HTTP {r.status_code} {url}")
            if r.status_code == 200 and "/item/" in r.text:
                return r.text
        except Exception as e:  # ցանցի սխալ
            print(f"[{browser}] {e}")
        time.sleep(3)
    return None


def to_int(s):
    digits = re.sub(r"[^\d]", "", s or "")
    return int(digits) if digits else None


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    items, ids = [], set()
    for a in soup.select('a[href*="/item/"]'):
        m = re.search(r"/item/(\d+)", a.get("href", ""))
        price_el = a.select_one(".p")
        if not m or not price_el or m.group(1) in ids:
            continue
        ids.add(m.group(1))
        ats = [x.get_text(" ", strip=True) for x in a.select(".at")]
        details = ats[0] if ats else ""
        location = ats[-1] if len(ats) > 1 else ""
        title_el = a.select_one(".l")
        title = title_el.get_text(" ", strip=True) if title_el else ""
        area_m = re.search(r"(\d+(?:[.,]\d+)?)\s*քմ", details) or re.search(r"(\d+(?:[.,]\d+)?)\s*քմ", title)
        area = float(area_m.group(1).replace(",", ".")) if area_m else None
        price_txt = price_el.get_text("", strip=True)
        img = a.select_one("img")
        photo = img.get("src") if img else None
        if photo and photo.startswith("//"):
            photo = "https:" + photo
        items.append({
            "id": m.group(1), "title": title, "details": details,
            "location": location, "price_txt": price_txt,
            "price": to_int(price_txt), "usd": "$" in price_txt,
            "area": area, "photo": photo,
        })
    return items


def message(search, x):
    lines = [f"{search['name']}", f"💵 {x['price_txt'].replace('ամսական', ' / ամիս')}"]
    if search.get("show_m2_price") and x["usd"] and x["price"] and x["area"]:
        lines[-1] += f"  (${round(x['price'] / x['area']):,}/քմ)"
    if x["details"]:
        lines.append(f"📐 {x['details']}")
    if x["location"]:
        lines.append(f"📍 {x['location']}")
    if x["title"]:
        lines.append(x["title"])
    lines.append(f"🔗 https://www.list.am/item/{x['id']}")
    return "\n".join(lines)


# ---------- main ----------
def main():
    if not TOKEN:
        sys.exit("HOME_TOKEN secret-ը չկա։")
    chat_id = get_chat_id()
    searches = json.load(open(SEARCHES_FILE, encoding="utf-8"))
    seen = json.load(open(SEEN_FILE, encoding="utf-8")) if os.path.exists(SEEN_FILE) else {}
    errors = []

    for s in searches:
        key = s["url"]
        first_run = key not in seen
        old = set(seen.get(key, []))
        html = fetch(s["url"])
        if html is None:
            errors.append(s["name"])
            continue
        items = parse(html)
        print(f"{s['name']}: էջում {len(items)} հայտարարություն")
        good = [x for x in items
                if not (s.get("min_area") and x["area"] and x["area"] < s["min_area"])]
        new = [x for x in good if x["id"] not in old]
        new = new[:FIRST_RUN_LIMIT] if first_run else new[:MAX_PER_RUN]
        if new and first_run:
            send(chat_id, f"✅ {s['name']}. բոտը միացավ, ահա վերջին {len(new)}-ը, "
                          "հետո կգան միայն նորերը։")
        for x in reversed(new):          # հինից նոր
            send(chat_id, message(s, x), x["photo"])
        seen[key] = sorted(old | {x["id"] for x in items}, key=int)[-3000:]

    json.dump(seen, open(SEEN_FILE, "w", encoding="utf-8"), ensure_ascii=False)

    # Սխալի մասին գրում է օրը մեկ անգամ (առավոտյան 9-ի գործարկման ժամանակ)
    if errors and time.gmtime().tm_hour == 5:
        send(chat_id, "⚠️ list.am-ը չբացվեց. " + ", ".join(errors))
    if errors and len(errors) == len(searches):
        sys.exit("list.am-ը չբացվեց ոչ մի որոնման համար")


if __name__ == "__main__":
    main()
