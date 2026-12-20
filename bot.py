"""Adhkar channel bot: posts 5 times a day (Moscow time) to a Telegram channel.

Posts:  morning adhkar (07:00) · dhikr of the day (11:30) · evening adhkar (after Asr)
        · hadith of the day (20:30) · sleep adhkar (22:00)
Needs env vars: TELEGRAM_BOT_TOKEN, CHANNEL_ID (e.g. @my_channel). DRY_RUN=1 to test without sending.
"""
import json, math, os, sys, uuid, datetime as dt, urllib.request, html
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)                                    # library.py next to bot.py
sys.path.insert(0, os.path.join(ROOT, "content"))           # ...or inside content/
from library import DHIKR, HADITH

def image_path(name):
    """Find an image in images/ or next to bot.py (works with either upload layout)."""
    for p in (os.path.join(ROOT, "images", name), os.path.join(ROOT, name)):
        if os.path.exists(p): return p
    raise FileNotFoundError(name)
TZ = dt.timezone(dt.timedelta(hours=3))          # Moscow (no daylight saving)
LAT, LON = 55.7558, 37.6173                       # Moscow, for the Asr time
STATE = os.path.join(ROOT, "state.json")
MAX_LATE = dt.timedelta(hours=3)                  # skip a post if GitHub ran more than 3h late
START = dt.date(2026, 1, 1)                       # rotation anchor

# ---------- Asr time (Hanafi, shadow = 2x) — standard solar formulas ----------
def _sun(jd):
    d = jd - 2451545.0
    g = math.radians((357.529 + 0.98560028 * d) % 360)
    q = (280.459 + 0.98564736 * d) % 360
    L = math.radians((q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360)
    e = math.radians(23.439 - 0.00000036 * d)
    ra = math.degrees(math.atan2(math.cos(e) * math.sin(L), math.cos(L))) / 15
    decl = math.asin(math.sin(e) * math.sin(L))
    eqt = q / 15 - (ra % 24)
    eqt = (eqt + 12) % 24 - 12
    return decl, eqt

def asr_time(day, factor=2):
    jd = dt.datetime(day.year, day.month, day.day, 12).toordinal() + 1721424.5
    decl, eqt = _sun(jd)
    noon = 12 - LON / 15 - eqt + 3                 # local Moscow clock hours
    lat = math.radians(LAT)
    alt = math.atan(1 / (factor + math.tan(abs(lat - decl))))
    cosh = (math.sin(alt) - math.sin(lat) * math.sin(decl)) / (math.cos(lat) * math.cos(decl))
    h = math.degrees(math.acos(max(-1, min(1, cosh)))) / 15
    t = noon + h
    return dt.datetime.combine(day, dt.time(int(t), int((t % 1) * 60)), TZ)

def sunset_time(day):
    jd = dt.datetime(day.year, day.month, day.day, 12).toordinal() + 1721424.5
    decl, eqt = _sun(jd)
    noon = 12 - LON / 15 - eqt + 3
    lat = math.radians(LAT)
    cosh = (math.sin(math.radians(-0.833)) - math.sin(lat) * math.sin(decl)) / (math.cos(lat) * math.cos(decl))
    t = noon + math.degrees(math.acos(max(-1, min(1, cosh)))) / 15
    return dt.datetime.combine(day, dt.time(int(t), int((t % 1) * 60)), TZ)

# ---------- what to post ----------
def esc(s): return html.escape(s, quote=False)

def card_caption(kind, d):
    title = "📿 <b>Зикр дня</b> | ذكر اليوم" if kind == "dhikr" else "📖 <b>Хадис дня</b> | حديث اليوم"
    parts = [title, "", esc(d["ar"]), "", esc(d["ru"])]
    if d.get("cnt_ru"): parts += ["", f"🔁 {esc(d['cnt_ru'])} | {esc(d['cnt_ar'])}"]
    if d.get("note_ru"): parts += ["", f"<i>{esc(d['note_ru'])}</i>"]
    parts += ["", f"📚 {esc(d['src_ru'])} | {esc(d['src_ar'])}", "", "#зикр" if kind == "dhikr" else "#хадис"]
    cap = "\n".join(parts)
    if len(cap) > 1000:                           # Telegram caption limit is 1024
        cap = "\n".join(p for p in parts if not p.startswith("<i>"))
    return cap

def slots_for(day):
    n = (day - START).days
    dh, hd = DHIKR[n % len(DHIKR)], HADITH[n % len(HADITH)]
    evening = min(asr_time(day) + dt.timedelta(minutes=15), sunset_time(day) - dt.timedelta(minutes=30))
    at = lambda h, m: dt.datetime.combine(day, dt.time(h, m), TZ)
    return [
        ("morning", at(7, 0), "adhkar_morning.jpg",
         "☀️ <b>Утренние азкары</b>\nأذكار الصباح\n\nЧитайте после утренней молитвы (Фаджр).\nأذكار الصباح بعد صلاة الفجر\n\n#азкары #утренние_азкары"),
        ("dhikr", at(11, 30), f"dhikr_{n % len(DHIKR):02d}.jpg", card_caption("dhikr", dh)),
        ("evening", evening, "adhkar_evening.jpg",
         "🌇 <b>Вечерние азкары</b>\nأذكار المساء\n\nЧитайте после послеполуденной молитвы (Аср) до заката.\nأذكار المساء بعد صلاة العصر\n\n#азкары #вечерние_азкары"),
        ("hadith", at(20, 30), f"hadith_{n % len(HADITH):02d}.jpg", card_caption("hadith", hd)),
        ("sleep", at(22, 0), "adhkar_sleep.jpg",
         "🌙 <b>Азкары перед сном</b>\nأذكار النوم\n\nНе забывайте нас и наших родителей в своих мольбах 🤲\n\n#азкары #перед_сном"),
    ]

# ---------- Telegram ----------
def send_photo(path, caption):
    token, chat = os.environ["TELEGRAM_BOT_TOKEN"], os.environ["CHANNEL_ID"]
    b = uuid.uuid4().hex
    body = b""
    for k, v in (("chat_id", chat), ("caption", caption), ("parse_mode", "HTML")):
        body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    with open(path, "rb") as f:
        body += f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="{os.path.basename(path)}"\r\nContent-Type: image/jpeg\r\n\r\n'.encode() + f.read() + b"\r\n"
    body += f"--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.load(r)
    if not res.get("ok"): raise RuntimeError(res)

def main():
    now = dt.datetime.now(TZ)
    force = (sys.argv[1] if len(sys.argv) > 1 else "").strip()
    dry = os.environ.get("DRY_RUN") == "1"
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    today = now.date().isoformat()
    done = set(state.get(today, []))
    def save():
        if not dry: json.dump({today: sorted(done)}, open(STATE, "w"), ensure_ascii=False, indent=1)
    failed = False
    for name, when, img, cap in slots_for(now.date()):
        due = (force == name) or (not force and name not in done and when <= now < when + MAX_LATE)
        if not due: continue
        print(f"{'[dry] ' if dry else ''}posting {name} ({when:%H:%M}) {img}")
        try:
            if dry: print(cap, "\n---")
            else: send_photo(image_path(img), cap)
        except Exception as e:
            print("FAILED:", e); failed = True; continue
        if not force: done.add(name); save()
    save()
    if failed: sys.exit(1)

if __name__ == "__main__":
    main()
