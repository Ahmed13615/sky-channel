#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""الناشر التلقائي لمهام سكاي — العربي سكاي.

يسحب المهام والشظايا من 9-bit.jp، يركّب المنشور بقالب القناة،
ينشر في تلجرام، ويولّد صفحة الموقع.

التشغيل:
    python3 sky.py --dry-run    # يطبع المنشور ويكتب الموقع بلا نشر
    python3 sky.py              # ينشر في القناة (يحتاج TG_TOKEN و TG_CHANNEL)
"""
import argparse
import html
import json
import os
import re
import sys
import time
import urllib.request
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
QUEST_URL = "https://9-bit.jp/skygold/6593"
SHARD_URL = "https://9-bit.jp/skygold/23767/"
EVENTS_URL = "https://9-bit.jp/skygold/017"
HUB_URL = "https://www.9-bit.jp/skygold/"
CACHE = BASE / "cache"
LEX = json.loads((BASE / "lexicon.json").read_text(encoding="utf-8"))

JST = timezone(timedelta(hours=9))
MECCA = timezone(timedelta(hours=3))


# ---------- fetch ----------
def fetch(url: str, tries: int = 3) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "ja,en;q=0.8",
    })
    last = None
    for _ in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read()
            for enc in ("utf-8", "cp932"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", "ignore")
        except Exception as e:  # pragma: no cover
            last = e
    raise RuntimeError(f"تعذّر جلب {url}: {last}")


def clean(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def table_rows(tbl: str):
    """يرجّع قائمة صفوف، كل صف قائمة خلايا (وسم, نص)."""
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, flags=re.S):
        cells = []
        for m in re.finditer(r"<(th|td)[^>]*>(.*?)</\1>", tr, flags=re.S):
            cells.append((m.group(1), clean(m.group(2))))
        if cells:
            rows.append(cells)
    return rows


def block_after(s: str, marker: str, tag: str = "table", n: int = 1) -> str | None:
    i = s.find(marker)
    if i < 0:
        return None
    rest = s[i + len(marker):]
    if tag == "table":
        m = re.search(r"<table.*?</table>", rest, flags=re.S)
        return m.group(0) if m else None
    return rest


# ---------- quests ----------
def parse_quests(page: str) -> dict:
    m = re.search(r'<span id="[^"]+">\s*今日（([^）]+)）のデイリークエスト\s*</span>', page)
    hdr = m.group(1) if m else ""
    out = {"range_jp": hdr, "start": None, "end": None, "realm_jp": None, "quests": []}

    tbl = block_after(page, "今日（") or ""
    if tbl:
        for cells in table_rows(tbl):
            if len(cells) < 2:
                continue
            k, v = cells[0][1], cells[1][1]
            if "開始時間" in k:
                out["start"] = v
            elif "終了時間" in k:
                out["end"] = v
            elif "主な対象エリア" in k or "対象エリア" in k:
                out["realm_jp"] = v

    # جدول المهام الأربع — بعد جدول «المنطقة» مباشرة، لا من الفهرس أعلى الصفحة
    anchor = page.find("主な対象エリア")
    if anchor < 0:
        anchor = 0
    i = page.find("デイリークエスト一", anchor)
    if i < 0:
        return out
    chunk = page[i:i + 12000]
    tbl2 = re.search(r"<table.*?</table>", chunk, flags=re.S)
    if not tbl2:
        return out
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl2.group(0), flags=re.S):
        a = re.search(r'href="https://9-bit\.jp/skygold/(\d+)/?"[^>]*>(.*?)</a>', tr, flags=re.S)
        if a:
            out["quests"].append({"id": a.group(1), "jp": clean(a.group(2))})
    return out


# ---------- shards ----------
def parse_shards(page: str) -> dict:
    out = {"none": True, "found": False, "place_jp": None, "kind_jp": None,
           "reward_jp": None, "times_jp": [], "range_jp": ""}
    tbl = block_after(page, "今日の『闇の破片』の場所と報酬")
    if tbl:
        for cells in table_rows(tbl):
            if len(cells) == 1:
                out["range_jp"] = cells[0][1]
                continue
            if len(cells) < 2:
                continue
            k, v = cells[0][1], cells[1][1]
            if "場所" in k:
                out["place_jp"] = v
            elif "種類" in k:
                out["kind_jp"] = v
            elif "報酬" in k:
                out["reward_jp"] = v
    tbl2 = block_after(page, "今日の『闇の破片』の落ちる時間")
    if tbl2:
        for cells in table_rows(tbl2):
            if len(cells) < 2:
                continue
            if "回目" in cells[0][1] and cells[1][1] not in ("–", "-", ""):
                out["times_jp"].append(cells[1][1])
    place = (out["place_jp"] or "").strip()
    out["none"] = place in ("", "なし", "–", "-")
    # صفحة ما فيها بلوك الشظايا أصلًا (404 أو مقال ثاني) ما تنحسب «لا يوجد شظايا»
    out["found"] = bool(tbl or tbl2)
    return out


# ---------- sources ----------
def hub_links(keyword: str) -> list[str]:
    """روابط الأقسام المحدّثة اللي يعلنها موقع 9-bit في صفحة القسم."""
    try:
        page = fetch(HUB_URL, tries=1)
    except Exception as e:
        print("تعذّر جلب صفحة القسم:", e, file=sys.stderr)
        return []
    out: list[str] = []
    for href, text in re.findall(
            r'href="(https://(?:www\.)?9-bit\.jp/skygold/\d+/?)"[^>]*>(.*?)<', page, flags=re.S):
        if keyword in clean(text):
            url = href.replace("www.9-bit.jp", "9-bit.jp")
            if url not in out:
                out.append(url)
    return out


def save_cache(kind: str, data: dict):
    try:
        CACHE.mkdir(exist_ok=True)
        day = datetime.now(JST).strftime("%Y%m%d")
        (CACHE / f"{kind}_{day}.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print("تعذّر حفظ النسخة:", e, file=sys.stderr)


def load_cache(kind: str) -> dict | None:
    """نسخة نفس اليوم فقط — بيانات أمس ما تنشر أبدًا."""
    p = CACHE / f"{kind}_{datetime.now(JST).strftime('%Y%m%d')}.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def get_quests(wait: int = 0, force: bool = False) -> tuple[dict | None, str]:
    """المهام: الرابط المباشر، ثم اكتشاف الرابط من صفحة القسم، ثم نسخة اليوم المحفوظة."""
    deadline = time.time() + wait
    while True:
        urls = [QUEST_URL] + [u for u in hub_links("今日のデイリークエスト") if u != QUEST_URL]
        for url in urls:
            try:
                q = parse_quests(fetch(url))
            except Exception as e:
                print(f"تعذّر {url}: {e}", file=sys.stderr)
                continue
            if force or (len(q["quests"]) == 4 and same_day_jst(q.get("start"))):
                save_cache("quests", q)
                return q, url
            print(f"بيانات {url} غير طازجة ({q.get('start')})", file=sys.stderr)
        cached = load_cache("quests")
        if cached:
            print("استُخدمت نسخة اليوم المحفوظة (المهام)", file=sys.stderr)
            return cached, "cache"
        if time.time() >= deadline:
            return None, ""
        time.sleep(60)


def get_shards(wait: int = 0) -> dict:
    """الشظايا: الرابط المباشر، ثم اكتشافه، ثم نسخة اليوم. فشل الكل = unknown مو «لا يوجد»."""
    deadline = time.time() + wait
    while True:
        urls = [SHARD_URL] + [u for u in hub_links("今日の闇の破片") if u != SHARD_URL]
        seen = False
        for url in urls:
            try:
                s = parse_shards(fetch(url))
            except Exception as e:
                print(f"تعذّر {url}: {e}", file=sys.stderr)
                continue
            seen = True
            if same_day_jst(s.get("range_jp")) or s["times_jp"]:
                save_cache("shards", s)
                return s
            if s["none"] and s.get("found") and not s.get("range_jp"):
                # المصدر نفسه يقول اليوم «لا يوجد شظايا» — نصدّقه
                save_cache("shards", s)
                return s
            print(f"صفحة {url} ما فيها بيانات شظايا", file=sys.stderr)
        cached = load_cache("shards")
        if cached:
            print("استُخدمت نسخة اليوم المحفوظة (الشظايا)", file=sys.stderr)
            return cached
        if seen or time.time() >= deadline:
            return {"none": False, "unknown": True, "place_jp": None, "kind_jp": None,
                    "reward_jp": None, "times_jp": [], "range_jp": ""}
        time.sleep(60)


# ---------- images ----------
IMGDIR = CACHE / "images"


def _hero(page: str) -> str | None:
    """أكبر صورة توضيحية داخل مقال 9-bit (صورهم مربوطة بنفس بيانات اليوم)."""
    for m in re.finditer(r'<img[^>]+(?:data-src|src)="(https://9-bit\.jp/skygold/wp-content/uploads/[^"]+\.(?:jpg|jpeg|png))"',
                         page):
        url = m.group(1)
        ctx = page[max(0, m.start() - 250):m.start() + 250]
        w = re.search(r'width="(\d+)"', ctx)
        if "-940x" in url or (w and int(w.group(1)) >= 700):
            return url
    return None


def quest_image_links(q: dict) -> list[str]:
    """مقال كل مهمة من المهام الأربع — نفس معرّفات المصدر اللي انقرأت منها المهام."""
    return [f"https://9-bit.jp/skygold/{x['id']}/" for x in q["quests"]]


BAD_ALT = ("受注方法", "確認方法", "アイコン")


def _bigrams(s: str) -> set[str]:
    return {s[i:i + 2] for i in range(len(s) - 1)}


def pick_image(page: str, quest_jp: str) -> str | None:
    """صورة المقال اللي alt تبعه يطابق نص المهمة — وإلا أكبر صورة توضيحية."""
    best, best_score = None, 0
    for m in re.finditer(r'<img[^>]+>', page):
        tag = m.group(0)
        u = re.search(r'(?:data-src|src)="(https://9-bit\.jp/skygold/wp-content/uploads/[^"]+\.(?:jpg|jpeg|png))"',
                      tag)
        alt = re.search(r'alt="([^"]*)"', tag)
        alt = alt.group(1) if alt else ""
        if not u or any(b in alt for b in BAD_ALT):
            continue
        w = re.search(r'width="(\d+)"', tag)
        if w and int(w.group(1)) < 300:
            continue
        sc = len(_bigrams(alt) & _bigrams(quest_jp)) if alt else 0
        if sc > best_score:
            best, best_score = u.group(1), sc
    if best and best_score >= 6:
        return best
    return _hero(page)


def shard_map_url(page: str, place_jp: str | None) -> str | None:
    """خريطة المنطقة اللي تنزل فيها شظايا اليوم."""
    area = (place_jp or "").split(">")[0].strip()
    if not area:
        return None
    for m in re.finditer(r'<img[^>]+(?:data-src|src)="(https://9-bit\.jp/skygold/wp-content/uploads/[^"]*shard[^"]*)"',
                         page):
        after = re.sub(r"<[^>]+>", " ", page[m.end():m.end() + 400])
        if f"{area}の闇の破片" in after:
            return m.group(1)
    return None


def download(url: str, dest: Path) -> Path | None:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            dest.write_bytes(r.read())
        return dest if dest.stat().st_size > 2000 else None
    except Exception as e:
        print("تعذّر تنزيل الصورة:", url, e, file=sys.stderr)
        return None


def gather_images(q: dict, s: dict) -> tuple[list[str], str | None]:
    """صور المهام وصورة خريطة الشظايا — كلها من 9-bit، مطابقة لبيانات نفس اليوم."""
    day = datetime.now(JST).strftime("%Y%m%d")
    d = IMGDIR / day
    d.mkdir(parents=True, exist_ok=True)

    quest_imgs: list[str] = []
    for n, (x, link) in enumerate(zip(q["quests"], quest_image_links(q)), 1):
        cached = d / f"q{n}.jpg"
        if cached.exists() and cached.stat().st_size > 2000:
            quest_imgs.append(str(cached))
            continue
        try:
            page = fetch(link)
        except Exception as e:
            print(f"تعذّر {link}: {e}", file=sys.stderr)
            continue
        url = pick_image(page, x["jp"])
        if not url:
            m = re.search(r'property="og:image" content="([^"]+)"', page)
            url = m.group(1) if m else None
        if not url:
            continue
        p = download(url, cached)
        if p:
            quest_imgs.append(str(p))

    shard_img = None
    try:
        spage = fetch(SHARD_URL)
        url = shard_map_url(spage, s.get("place_jp"))
        if url:
            p = download(url, d / "shard.jpg")
            shard_img = str(p) if p else None
    except Exception as e:
        print("تعذّر جلب خريطة الشظايا:", e, file=sys.stderr)

    return quest_imgs, shard_img


# ---------- translate ----------
def ar_of(mapping: dict, key: str | None, default=None):
    if not key:
        return default
    key = key.strip()
    if key in mapping:
        return mapping[key]
    for k, v in mapping.items():
        if k and k in key:
            return v
    return default


def realm_ar(jp: str | None) -> str:
    return ar_of(LEX["realms"], jp, "عالم سكاي")


def area_ar(jp: str | None) -> str:
    return ar_of(LEX["areas"], jp) or realm_ar(jp)


def spirit_ar(jp: str) -> str | None:
    return ar_of(LEX["spirits"], jp)


def translate_quest(jp: str) -> dict:
    """يرجّع {emoji, text, location|None, matched:bool}"""
    t = jp.strip()

    # 1) قاموس مطابقة كامل
    if t in LEX["quests"]:
        q = LEX["quests"][t]
        return {"emoji": q["e"], "text": q["ar"], "location": q.get("loc"), "matched": True}

    # 2) ذكرى روح: "{المنطقة}で{الروح}の記憶を呼び起こす"
    m = re.match(r"(.+?)で(.+?)の記憶を呼び起こす$", t)
    if m:
        area, spr = m.group(1), m.group(2)
        name = spirit_ar(spr) or tr(spr)
        if name:
            return {"emoji": "🧚", "text": f"ذكرى روح {name}", "location": area_ar(area), "matched": True}
        return {"emoji": "🧚", "text": "ذكرى روح في العالم", "location": area_ar(area),
                "matched": False, "unknown": spr}

    # 3) الضوء المتجول: "{المنطقة}の{المكان}で彷徨う光をつかまえる"
    m = re.match(r"(.+?)の(.+?)で彷徨う光をつかまえる$", t)
    if m:
        realm, spot = m.group(1), m.group(2)
        return {"emoji": "✨", "text": f"الإمساك بالضوء المتجول — {area_ar(spot)}",
                "location": realm_ar(realm), "matched": True}
    m = re.match(r"(.+?)で彷徨う光をつかまえる$", t)
    if m:
        return {"emoji": "✨", "text": "الإمساك بالضوء المتجول",
                "location": area_ar(m.group(1)), "matched": True}

    # 4) تأمل: "{المنطقة}の{المكان}で瞑想する"
    m = re.match(r"(.+?)の(.+?)で瞑想する$", t)
    if m:
        realm, spot = m.group(1), m.group(2)
        return {"emoji": "🧘", "text": f"التأمل في {area_ar(spot)}",
                "location": realm_ar(realm), "matched": True}
    m = re.match(r"(.+?)で瞑想する$", t)
    if m:
        return {"emoji": "🧘", "text": "التأمل", "location": area_ar(m.group(1)), "matched": True}

    # 5) ضوء ملوّن: "{لون}色の灯りを集める"
    m = re.match(r"(.+?)色の灯りを集める$", t)
    if m:
        col = ar_of(LEX["colors"], m.group(1), m.group(1))
        return {"emoji": "🔆", "text": f"جمع الضوء {col}", "location": None, "matched": True}

    # 6) شمعة قوس قزح: "{المنطقة}で虹のキャンドルを見つける"
    m = re.match(r"(.+?)で虹のキャンドルを見つける$", t)
    if m:
        return {"emoji": "🌈", "text": "العثور على شمعة قوس قزح",
                "location": area_ar(m.group(1)), "matched": True}

    # 7) مشاهدة قوس قزح: "{المكان}を訪れしばしの間虹を眺める"
    m = re.match(r"(.+?)を訪れしばしの間虹を眺める$", t)
    if m:
        return {"emoji": "🌈", "text": "مشاهدة قوس قزح",
                "location": area_ar(m.group(1)), "matched": True}

    # 8) الشجرة الصغيرة: "{المكان}を訪れしばしの間若木を愛でる"
    m = re.match(r"(.+?)を訪れしばしの間若木を愛でる$", t)
    if m:
        return {"emoji": "🌱", "text": "زيارة الشجرة الصغيرة",
                "location": area_ar(m.group(1)), "matched": True}

    # 9) "روح تبحث عن شيء"
    m = re.match(r"(.+?)を探す精霊を手伝いましょう$", t)
    if m:
        thing = ar_of(LEX["things"], m.group(1), m.group(1))
        return {"emoji": "🔎", "text": f"مساعدة روح يبحث عن {thing}",
                "location": None, "matched": True}

    # 10) "{الروح}に{المكان}で会いましょう" — مواقع الأرواح المفصّلة
    m = re.match(r"(.+?)に(.+?)で会いましょう[（(](.+?)[）)]?$", t)
    if m:
        spr, spot, what = m.group(1), m.group(2), m.group(3)
        name = spirit_ar(spr) or tr(spr) or spr
        sub = ar_of(LEX["tasks_jp"], what, None)
        if name and sub:
            return {"emoji": "🧭", "text": f"{name} — {sub}", "location": area_ar(spot), "matched": True}

    # 11) ما في قاعدة ولا قاموس — ترجمة آلية (Google ← MyMemory)
    ar = tr(t)
    if ar:
        loc = next((v for k, v in LEX["areas"].items() if k and k in t), None)
        return {"emoji": "🌟", "text": ar, "location": loc, "matched": True, "mt": True}

    return {"emoji": "🌟", "text": "مهمة يومية", "location": None, "matched": False, "unknown": t}


# ---------- machine translation ----------
TR_FILE = BASE / "translations.json"
_tr_mem: dict | None = None


def tr_load() -> dict:
    global _tr_mem
    if _tr_mem is None:
        try:
            _tr_mem = json.loads(TR_FILE.read_text(encoding="utf-8"))
        except Exception:
            _tr_mem = {}
    return _tr_mem


def tr_save() -> None:
    if _tr_mem is not None:
        TR_FILE.write_text(json.dumps(_tr_mem, ensure_ascii=False, indent=1, sort_keys=True),
                           encoding="utf-8")


def _google_tr(text: str) -> str | None:
    q = urllib.parse.urlencode({"client": "gtx", "sl": "ja", "tl": "ar", "dt": "t", "q": text})
    req = urllib.request.Request("https://translate.googleapis.com/translate_a/single?" + q,
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode())
    out = "".join(x[0] for x in d[0] if x and x[0]).strip()
    return out or None


def _mymemory_tr(text: str) -> str | None:
    q = urllib.parse.urlencode({"q": text, "langpair": "ja|ar"})
    req = urllib.request.Request("https://api.mymemory.translated.net/get?" + q,
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.loads(r.read().decode())
    out = ((d.get("responseData") or {}).get("translatedText") or "").strip()
    return out or None


def tr(text: str | None) -> str | None:
    """ترجمة آلية ياباني→عربي: كاش محلي، بعدها Google، بعدها MyMemory.

    القاموس صار مجرد تسريع للأسماء المعروفة — أي نص جديد يترجم آليًا.
    """
    t = (text or "").strip()
    if not t:
        return None
    c = tr_load()
    if t in c:
        return c[t]
    for fn in (_google_tr, _mymemory_tr):
        try:
            out = fn(t)
        except Exception as e:
            print("ترجمة آلية فشلت:", fn.__name__, e, file=sys.stderr)
            continue
        if out:
            c[t] = out
            tr_save()
            return out
    return None


# ---------- events ----------
MONTHS_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
             "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
EV_STATE = BASE / "state" / "events.json"
PUB_STATE = BASE / "state" / "published.json"


def _jp_date(s: str, default_year: int):
    m = re.search(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日", s)
    if not m:
        return None
    y = int(m.group(1)) if m.group(1) else default_year
    return datetime(y, int(m.group(2)), int(m.group(3)), tzinfo=JST)


def get_events() -> list[dict]:
    """الأحداث من صفحة 9-bit مع تواريخها — نختار منها الشغّال اليوم."""
    out: list[dict] = []
    try:
        page = fetch(EVENTS_URL)
    except Exception as e:
        print("تعذّر جلب الأحداث:", e, file=sys.stderr)
        return out
    for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
        a = re.search(r'<a href="(https://9-bit\.jp/skygold/[^"]+)">([^<]+)</a>', row)
        p = re.search(r'(\d{4}年\d{1,2}月\d{1,2}日[〜～~]\d{1,2}月\d{1,2}日)', row)
        if not (a and p):
            continue
        parts = re.split(r"[〜～~]", p.group(1))
        st = _jp_date(parts[0], datetime.now(JST).year)
        en = _jp_date(parts[1], st.year if st else datetime.now(JST).year)
        if not (st and en):
            continue
        if en < st:
            en = en.replace(year=en.year + 1)
        out.append({"link": a.group(1), "title_jp": a.group(2).strip(), "start": st, "end": en})
    return out


def active_events(evts: list[dict]) -> list[dict]:
    now = datetime.now(JST)
    return [e for e in evts if e["start"] <= now <= e["end"] + timedelta(days=1)]


def _ar_date(d) -> str:
    return f"{d.day} {MONTHS_AR[d.month - 1]}"


def build_events_post(evts: list[dict]) -> str:
    parts = ["🎉 ⫷ أحــــداث سكاي الحاليــة ⫸", LINE, ""]
    for e in evts:
        title = ar_of(LEX.get("events", {}), e["title_jp"]) or tr(e["title_jp"]) or e["title_jp"]
        parts += [f"🎪 {title}",
                  f"📅 من {_ar_date(e['start'])} إلى {_ar_date(e['end'])}", ""]
    parts += [LINE, "لا تنسو مشاركة قناتنا معا اصدقائكم ❤🫶"]
    return "\n".join(parts)


def load_state(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- news ----------
NEWS_STATE = BASE / "state" / "news.json"
NEWS_SITEMAPS = (
    "https://9-bit.jp/skygold/post-sitemap.xml",
    "https://9-bit.jp/skygold/post-sitemap2.xml",
)
# صفحات يومية تتغيّر كل يوم بنفس الرابط، وصفحة فهرس الأحداث — مو أخبار
NEWS_SKIP = ("今日", "デイリー", "日替わり", "毎日")
NEWS_SKIP_URLS = ("https://9-bit.jp/skygold/017",)
NEWS_WINDOW = 21  # أيام: نلحق المقال بس إذا تأخّر التشغيل أسبوع
# اسم اللعبة بالياباني — المترجم الآلي يترجمه غلط، فما ينترجم أصلاً
GAME_JP = re.compile(r"【?星を紡ぐ子どもたち】?")


def _news_jp(t: str) -> str:
    return re.sub(r"\s{2,}", " ", GAME_JP.sub("", t or "")).strip(" -|/")


def sitemap_entries() -> list[dict]:
    """كل مقالات الموقع من خرائط الموقع، مرتّبة من الأحدث."""
    out, seen = [], set()
    for sm in NEWS_SITEMAPS:
        try:
            page = fetch(sm)
        except Exception as e:
            print("تعذّر جلب خريطة المقالات:", e, file=sys.stderr)
            continue
        for b in re.findall(r"<url>(.*?)</url>", page, re.S):
            loc = re.search(r"<loc>(.*?)</loc>", b)
            lm = re.search(r"<lastmod>(.*?)</lastmod>", b)
            if not loc:
                continue
            u = loc.group(1).strip()
            if u in seen:
                continue
            seen.add(u)
            out.append({"url": u, "lastmod": lm.group(1) if lm else ""})
    out.sort(key=lambda x: x["lastmod"], reverse=True)
    return out


def page_meta(url: str) -> dict | None:
    """عنوان المقال ووصفه وصورته من الصفحة نفسها."""
    try:
        page = fetch(url)
    except Exception as e:
        print("تعذّر جلب المقال:", url, e, file=sys.stderr)
        return None

    def meta(prop: str) -> str:
        m = (re.search(rf'<meta property="{prop}" content="([^"]*)"', page)
             or re.search(rf'<meta name="{prop}" content="([^"]*)"', page))
        return html.unescape(m.group(1)).strip() if m else ""

    title = meta("og:title") or meta("twitter:title")
    if not title:
        m = re.search(r"<title>(.*?)</title>", page, re.S)
        title = re.sub(r"\s*\|\s*Sky.*$", "", m.group(1).strip()) if m else ""
    title = re.sub(r"^【Sky】", "", title).strip()
    img = meta("og:image")
    # og:image أحياناً شعار الموقع القديم — بداله أكبر صورة داخل المقال
    if not img or re.search(r"/(?:top\d+|logo|common)", img):
        img = _hero(page) or ""
    return {"url": url, "title_jp": _news_jp(title),
            "desc_jp": _news_jp(meta("og:description") or meta("description")),
            "img": img}


def get_news(limit: int = 3) -> list[dict]:
    """الأخبار والشروحات الجديدة — أول تشغيل يسجّل الموجود بلا نشر."""
    state = load_state(NEWS_STATE)
    entries = sitemap_entries()
    if not entries:
        return []
    if not state.get("seen"):
        state["seen"] = [e["url"] for e in entries]
        state.setdefault("items", [])
        save_state(NEWS_STATE, state)
        print(f"الأخبار: أول تشغيل — سجّلت {len(state['seen'])} مقال بلا نشر", file=sys.stderr)
        return []

    known = set(state["seen"])
    skip_urls = {x.rstrip("/") for x in NEWS_SKIP_URLS}
    cutoff = datetime.now(timezone.utc) - timedelta(days=NEWS_WINDOW)
    out: list[dict] = []
    skipped: list[str] = []
    for e in entries:
        if len(out) >= limit:
            break
        u = e["url"]
        if u in known or u.rstrip("/") in skip_urls:
            continue
        if e["lastmod"]:
            try:
                if datetime.fromisoformat(e["lastmod"]) < cutoff:
                    continue
            except ValueError:
                pass
        m = page_meta(u)
        if not m or not m["title_jp"]:
            continue
        if any(k in m["title_jp"] for k in NEWS_SKIP):
            skipped.append(u)
            continue
        if not m["img"]:
            skipped.append(u)  # بلا صورة يعني بلا منشور
            continue
        m["title"] = tr(m["title_jp"]) or m["title_jp"]
        m["desc"] = (tr(m["desc_jp"][:500]) or "").strip() if m["desc_jp"] else ""
        # شيل جملة «ارجع لهذه الصفحة» — حشو ما يفيد القارئ
        for boiler in ("يرجى الرجوع إلى هذه الصفحة", "يرجى الرجوع إلى هذا إذا",
                       "يرجى الرجوع إلى هذه", "يرجى الاطلاع على هذه"):
            if boiler in m["desc"]:
                m["desc"] = m["desc"].split(boiler)[0].strip(" .،")
        if len(m["desc"]) > 400:
            m["desc"] = m["desc"][:400].rsplit(" ", 1)[0] + "…"
        m["ts"] = e["lastmod"]
        out.append(m)
    if skipped:
        state["seen"] = list(dict.fromkeys(state.get("seen", []) + skipped))
        save_state(NEWS_STATE, state)
    return out


def build_news_post(n: dict) -> str:
    parts = ["📰 ⫷ خبـر وشـرح جديـد ⫸", LINE, "", f"**{n['title']}**", ""]
    if n.get("desc"):
        parts += [n["desc"]]
    return "\n".join(parts).strip()


def note_news(items: list[dict]) -> None:
    """يسجّل الأخبار المنشورة للموقع (آخر ٣٠)."""
    state = load_state(NEWS_STATE)
    state["seen"] = list(dict.fromkeys(state.get("seen", []) + [i["url"] for i in items]))
    have = state.get("items", [])
    have = [x for x in have if x.get("url") not in {i["url"] for i in items}]
    have = [{"url": i["url"], "title": i["title"], "desc": i.get("desc", ""), "ts": i.get("ts", "")}
            for i in items] + have
    state["items"] = have[:30]
    save_state(NEWS_STATE, state)
    (BASE / "docs").mkdir(parents=True, exist_ok=True)
    (BASE / "docs" / "news.txt").write_text(
        "\n\n".join(build_news_post(x) for x in state["items"][:6]) or "لا توجد أخبار جديدة.",
        encoding="utf-8")


# ---------- time ----------
def jst_to_mecca(hhmm: str) -> str:
    m = re.search(r"(\d{1,2}):(\d{2})", hhmm)
    if not m:
        return hhmm
    dt = datetime(2000, 1, 1, int(m.group(1)), int(m.group(2)), tzinfo=JST).astimezone(MECCA)
    return dt.strftime("%H:%M")


def times_list(times_jp) -> list[str]:
    out = []
    for t in times_jp:
        for piece in re.findall(r"\d{1,2}:\d{2}", t):
            v = jst_to_mecca(piece)
            if v not in out:
                out.append(v)
    return out


def ar_clock(hhmm: str) -> str:
    """13:20 -> 01:20 م"""
    h, m = (int(x) for x in hhmm.split(":")[:2])
    return f"{h % 12 or 12:02d}:{m:02d} {'ص' if h < 12 else 'م'}"


def shard_windows(times_jp) -> list[str]:
    """كل نافذة سقوط في سطر واحد: '01:20 م → 05:10 م' (نفس شكل منشورات القناة)."""
    out = []
    for t in times_jp:
        pieces = [ar_clock(jst_to_mecca(p)) for p in re.findall(r"\d{1,2}:\d{2}", t)]
        if not pieces:
            continue
        line = " → ".join(pieces[:2]) if len(pieces) > 1 else pieces[0]
        if line not in out:
            out.append(line)
    return out


# ---------- build ----------
LINE = "━" * 18
NUM = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
QNUM = ["1️⃣", "2️⃣", "3️⃣", "4️⃣"]


def build_post(q: dict, s: dict) -> tuple[str, list[str]]:
    realm = realm_ar(q["realm_jp"])
    tasks = [translate_quest(x["jp"]) for x in q["quests"]]
    missing = [t.get("unknown") for t in tasks if t.get("unknown")]

    parts = [f"✨🖤⫷ المهــــام اليــوميــــة في {realm} ⫸🖤✨", LINE, ""]
    for i, t in enumerate(tasks):
        loc = t["location"] or realm
        parts += [f"🌟 المهمة {QNUM[i]}  ", f"➤ {t['emoji']} {t['text']}", f"_📍 الموقع: {loc}_", ""]

    parts.append(LINE)
    if s.get("unknown"):
        parts += ["🖤⚫ ⫷ الشــــظايا اليــوم ⫸ ⚫🖤", LINE, "",
                  "⚠️ بيانات الشظايا ما وصلت اليوم — تابعونا للتحديث.",
                  "لا تنسو مشاركة قناتنا معا اصدقائكم ❤🫶"]
        return "\n".join(parts), missing

    if s["none"]:
        parts += ["⫷ لا يوجد شظايا اليوم ⫸", LINE,
                  "لا تنسو مشاركة قناتنا معا اصدقائكم ❤🫶"]
        return "\n".join(parts), missing

    # "草原 > 神殿前 または 神殿下": عالم الشظية قد يختلف عن عالم المهام
    raw = (s["place_jp"] or "").strip()
    s_realm_jp, _, spot_jp = raw.partition(">")
    s_realm = realm_ar(s_realm_jp.strip()) if spot_jp else realm
    def _place(x: str) -> str:
        return ar_of(LEX["areas"], x) or tr(x) or realm_ar(x)

    place = " أو ".join(_place(x.strip()) for x in spot_jp.split("または")) if spot_jp else _place(raw)
    kind = s["kind_jp"] or ""
    if "赤" in kind:
        color = "أحمر 🔴"
        note = "🔻 الشظية الحمراء تفتح منطقة الذكرى وتعطيك شموع النجمة."
    else:
        color = "أسود ⚫"
        note = "🔻 الشظية السوداء تعطيك شموع عادية فقط."
    reward = ar_of(LEX["rewards"], s["reward_jp"]) or tr(s["reward_jp"]) or "شموع"
    tm = shard_windows(s["times_jp"])

    parts += ["🖤⚫ ⫷ الشــــظايا اليــوم ⫸ ⚫🖤", LINE, "",
              f"🌍 العالم: {s_realm}",
              f"🗺️ الخريطة: {place}",
              f"🎨 لون الشظية: {color}",
              f"🎁 المكافأة: {reward}", "",
              "⏰ أوقات السقوط – بتوقيت مكة المكرمة"]
    for i, t in enumerate(tm):
        parts.append(f"{QNUM[i]} {t}")
    parts += ["",
              LINE, "🧭 ⫷ طـريـقــة الـوصــــول ⫸", LINE, "",
              f"1. قبل الوقت بعشر دقايق روح لبوابة {s_realm}.",
              "2. انتظر لما تحمرّ السماء وتنزل الشظية.",
              # «داخل المعبد» / «أمام المعبد» لا تصلح معها كلمة «منطقة»
              f"3. افتح الخريطة و{'روح' if place.split()[0] in ('داخل', 'أمام', 'أسفل', 'قمة') else 'روح لمنطقة'} {place}.",
              "4. احرق النباتات السوداء حول الشظية وأكمل النشاط.",
              "",
              note,
              "لا تنسو مشاركة قناتنا معا اصدقائكم ❤🫶"]
    return "\n".join(parts), missing


# ---------- telegram ----------
def tg_send(text: str, token: str, chat: str) -> dict:
    data = urllib.parse.urlencode({
        "chat_id": chat,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode())


CAPTION_MAX = 1024  # حد تلجرام لتعليق الصور (وحدات UTF-16)


def u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def split_for_caption(post: str, limit: int = CAPTION_MAX) -> tuple[str, str]:
    """إذا طال النص على تعليق الصور: المهام أولًا، والشظايا رسالة ثانية بنفس الترتيب."""
    if u16(post) <= limit:
        return post, ""
    lines = post.split("\n")
    idx = next((i for i, l in enumerate(lines) if l.startswith("🖤⚫ ⫷")), None)
    if idx:
        head = "\n".join(lines[:idx]).rstrip().rstrip("━").rstrip()
        if head and u16(head) <= limit:
            return head, "\n".join(lines[idx:]).lstrip("\n")
    cut: list[str] = []
    for line in lines:
        if cut and u16("\n".join(cut + [line])) > limit:
            break
        cut.append(line)
    return "\n".join(cut).rstrip(), "\n".join(lines[len(cut):]).lstrip("\n")


def _ctype(path: str) -> str:
    head = Path(path).read_bytes()[:8]
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"RIFF"):
        return "image/webp"
    return "image/jpeg"


def tg_send_photo(path: str, caption: str, token: str, chat: str) -> dict:
    boundary = uuid.uuid4().hex
    body = bytearray()
    for k, v in (("chat_id", chat), ("caption", caption), ("parse_mode", "Markdown")):
        if v:
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n").encode()
            body += v.encode() + b"\r\n"
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; "
             f"filename=\"{Path(path).name}\"\r\nContent-Type: {_ctype(path)}\r\n\r\n").encode()
    body += Path(path).read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendPhoto",
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


def tg_send_media_group(files: list[str], caption: str, token: str, chat: str) -> dict:
    boundary = uuid.uuid4().hex
    media = []
    for i, _ in enumerate(files, 1):
        item = {"type": "photo", "media": f"attach://p{i}"}
        if i == 1 and caption:
            item["caption"] = caption
            item["parse_mode"] = "Markdown"
        media.append(item)
    body = bytearray()
    for k, v in (("chat_id", chat), ("media", json.dumps(media, ensure_ascii=False))):
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n").encode()
        body += v.encode() + b"\r\n"
    for i, f in enumerate(files, 1):
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"p{i}\"; "
                 f"filename=\"{Path(f).name}\"\r\nContent-Type: {_ctype(f)}\r\n\r\n").encode()
        body += Path(f).read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMediaGroup",
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


def tg_notify(text: str, token: str, chat: str):
    try:
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:
        print("notify failed:", e, file=sys.stderr)


# ---------- site ----------
PAGE = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>مهام سكاي اليوم — العربي سكاي</title>
<meta name="description" content="مهام وشظايا Sky: Children of the Light اليومية بالعربية — تتحدّث تلقائياً كل يوم الساعة ١١:٣٠ صباحاً بتوقيت مكة.">
<style>
  :root { --bg:#0d0f14; --card:#151923; --line:#252b3a; --txt:#e8ecf4; --dim:#8b95ab; --gold:#f3c969; }
  * { box-sizing: border-box; }
  body { margin:0; background:radial-gradient(900px 500px at 50% -12%, #1b2233, var(--bg));
         color:var(--txt); font-family:"Segoe UI", Tahoma, system-ui, sans-serif; line-height:1.7; }
  .wrap { max-width:760px; margin:0 auto; padding:28px 18px 64px; }
  header { text-align:center; margin-bottom:22px; }
  h1 { font-size:1.45rem; margin:0 0 6px; letter-spacing:.3px; }
  h1 span { color:var(--gold); }
  .sub { color:var(--dim); font-size:.86rem; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:18px; }
  pre { white-space:pre-wrap; word-wrap:break-word; font-family:inherit; font-size:.95rem;
        margin:0; color:var(--txt); }
  .bar { display:flex; gap:10px; flex-wrap:wrap; margin:14px 0 26px; }
  button, .btn { flex:1; min-width:150px; text-align:center; padding:12px 16px; border-radius:11px;
          border:1px solid var(--line); background:#1c2230; color:var(--txt); font-size:.95rem;
          cursor:pointer; text-decoration:none; transition:.15s; }
  button:hover, .btn:hover { background:#232c3e; border-color:#3a4560; }
  .primary { background:linear-gradient(135deg,#f3c969,#d9a63c); color:#1a1405; border:none; font-weight:700; }
  h2 { font-size:1rem; color:var(--dim); font-weight:600; margin:28px 0 10px; }
  ul { list-style:none; padding:0; margin:0; display:grid; gap:8px; }
  li a { display:block; padding:11px 14px; border:1px solid var(--line); border-radius:11px;
         color:var(--txt); text-decoration:none; background:#141926; font-size:.9rem; }
  li a:hover { border-color:var(--gold); }
  footer { text-align:center; color:var(--dim); font-size:.8rem; margin-top:34px; }
  .ok { color:#7ad19a; } .warn { color:#e8b45a; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>مهام <span>سكاي</span> اليوم</h1>
    <div class="sub">__DATE__ · تتحدّث تلقائياً كل يوم الساعة ١١:٣٠ بتوقيت مكة</div>
  </header>

  <div class="card"><pre id="post">__POST__</pre></div>

  <div class="bar">
    <button class="primary" onclick="cp()">انسخ المنشور</button>
    <a class="btn" href="https://t.me/S_k_y_g" target="_blank" rel="noopener">القناة على تلجرام</a>
  </div>

  <h2>أحداث سكاي الحالية</h2>
  <div class="card"><pre>__EVENTS__</pre></div>

  <h2>آخر الأخبار والشروحات</h2>
  <div class="card"><pre>__NEWS__</pre></div>

  <h2>أرشيف الأيام</h2>
  <ul>__ARCHIVE__</ul>

  <footer>العربي سكاي · قناة يومية لمهام Sky: Children of the Light</footer>
</div>
<script>
function cp(){
  var t = document.getElementById('post').innerText;
  navigator.clipboard.writeText(t).then(function(){
    var b = document.querySelector('.primary'); var o = b.innerText;
    b.innerText = 'تم النسخ ✓'; setTimeout(function(){ b.innerText = o; }, 1600);
  });
}
</script>
</body>
</html>
"""


def render_site(post: str, docs: Path, day: str, missing: list[str]):
    docs.mkdir(parents=True, exist_ok=True)
    archive_dir = docs / "archive"
    archive_dir.mkdir(exist_ok=True)
    (archive_dir / f"{day}.txt").write_text(post, encoding="utf-8")

    files = sorted((p.stem for p in archive_dir.glob("*.txt")), reverse=True)
    items = "\n".join(
        f'    <li><a href="archive/{f}.txt">{f}</a></li>' for f in files[:30]
    ) or "    <li><a>لا يوجد أرشيف بعد</a></li>"

    ev_file = docs / "events.txt"
    ev_text = ev_file.read_text(encoding="utf-8") if ev_file.exists() else "لا توجد أحداث حالياً."
    news_file = docs / "news.txt"
    news_text = news_file.read_text(encoding="utf-8") if news_file.exists() else "لا توجد أخبار جديدة."

    page = (PAGE.replace("__POST__", html.escape(post))
                .replace("__DATE__", day)
                .replace("__EVENTS__", html.escape(ev_text))
                .replace("__NEWS__", html.escape(news_text))
                .replace("__ARCHIVE__", items))
    (docs / "index.html").write_text(page, encoding="utf-8")
    (docs / "latest.txt").write_text(post, encoding="utf-8")


def same_day_jst(start_jp: str | None) -> bool:
    """المصدر يبدأ يومه بتوقيت اليابان — لو التاريخ مختلف، البيانات قديمة."""
    if not start_jp:
        return False
    m = re.search(r"(\d{1,2})月(\d{1,2})日", start_jp)
    if not m:
        return False
    now = datetime.now(JST)
    if (int(m.group(1)), int(m.group(2))) == (now.month, now.day):
        return True
    # يوم اللعبة يبدأ 17:00 — قبلها تكون نافذة أمس لسّا هي الصالحة
    y = now - timedelta(days=1)
    return now.hour < 17 and (int(m.group(1)), int(m.group(2))) == (y.month, y.day)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-images", action="store_true", help="بدون تنزيل صور")
    ap.add_argument("--no-events", action="store_true", help="بدون نشر الأحداث")
    ap.add_argument("--no-news", action="store_true", help="بدون نشر الأخبار والشروحات")
    ap.add_argument("--no-site", action="store_true")
    ap.add_argument("--force", action="store_true", help="انشر حتى لو تاريخ المصدر قديم")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD للتجربة")
    ap.add_argument("--wait", type=int, default=0,
                    help="ثواني انتظار بيانات اليوم الطازجة (إعادة محاولة كل دقيقة)")
    args = ap.parse_args()

    token = os.environ.get("TG_TOKEN", "").strip()
    admin = os.environ.get("TG_ADMIN", "").strip()
    channel = os.environ.get("TG_CHANNEL", "").strip()

    q, src = get_quests(wait=args.wait, force=args.force)
    if not q:
        msg = "⚠️ ما قدرت أجيب مهام اليوم من أي مصدر — ما نُشر شي."
        print(msg, file=sys.stderr)
        if token and admin:
            tg_notify(msg, token, admin)
        sys.exit(1)
    if args.force and not same_day_jst(q.get("start")):
        print(f"⚠️ --force: بيانات {q.get('start')} ({src})", file=sys.stderr)
    if len(q["quests"]) != 4:
        print(f"تحذير: عدد المهام {len(q['quests'])} بدل 4", file=sys.stderr)

    s = get_shards(wait=args.wait)
    if s.get("unknown"):
        print("تعذّر جلب الشظايا من كل المصادر", file=sys.stderr)

    post, missing = build_post(q, s)
    day = args.date or datetime.now(MECCA).strftime("%Y-%m-%d")

    print(post)
    if missing:
        print("\n--- ترجمة ناقصة:", missing, file=sys.stderr)

    # منشور اليوم ينشر مرة وحدة بس — كرونات الاحتياط ما تعيد النشر
    today_key = datetime.now(MECCA).strftime("%Y-%m-%d")
    already = (not args.force) and load_state(PUB_STATE).get("day") == today_key
    if already and not args.dry_run:
        print("منشور اليوم منشور مسبقاً — ما نعيد", file=sys.stderr)

    # قبل ريست اللعبة (11:00 بغداد = 17:00 اليابان) بيانات اليوم الجديد ما نزلت بعد،
    # فالمنشور يطلع مهام أمس. تشغيل متأخر جداً بعد منتصف الليل ما ينشر ويحجز اليوم.
    pre_reset = datetime.now(MECCA).hour < 11 and not args.force and not args.date
    if pre_reset and not args.dry_run:
        print("قبل ريست اللعبة (11:00 بغداد) — ما ينشر منشور اليوم، ننتظر التشغيل الجاي",
              file=sys.stderr)
    skip_post = already or pre_reset

    if skip_post and not args.dry_run:
        quest_imgs, shard_img = [], None
    else:
        quest_imgs, shard_img = gather_images(q, s) if not args.no_images else ([], None)
    fallback = sorted(str(p) for p in Path(os.environ.get("TG_IMAGES", "").strip() or ".").glob("*.jpg")) \
        if os.environ.get("TG_IMAGES", "").strip() else []
    images = (quest_imgs or fallback)[:10]
    print(f"الصور: {len(images)} للمهام، خريطة الشظايا: {'نعم' if shard_img else 'لا'}", file=sys.stderr)

    evs = [] if args.no_events else active_events(get_events())
    ev_post = build_events_post(evs) if evs else ""
    if ev_post:
        (BASE / "docs").mkdir(parents=True, exist_ok=True)
        (BASE / "docs" / "events.txt").write_text(ev_post, encoding="utf-8")

    news = [] if args.no_news else get_news()

    if args.dry_run:
        for p in images:
            print("  صورة:", p, file=sys.stderr)
        if shard_img:
            print("  شظايا:", shard_img, file=sys.stderr)
        if ev_post:
            print("\n=== أحداث اليوم ===\n" + ev_post)
        for n in news:
            print("\n=== خبر جديد ===\n" + build_news_post(n))
        if not args.no_site:
            render_site(post, BASE / "docs", day, missing)
        return

    publish_ok = False
    if skip_post:
        pass  # منشور اليوم موجود — نكمل للأحداث والأخبار
    elif token and channel:
        if images:
            head, tail = split_for_caption(post)
            # النص قصير؟ خريطة الشظايا تنضم لنفس الألبوم
            album = images if tail else (images + [shard_img] if shard_img else images)
            album = album[:10]
            r = tg_send_media_group(album, head, token, channel)
            ids = [m["message_id"] for m in r.get("result", [])] if r.get("ok") else []
            publish_ok = bool(r.get("ok")) and len(ids) == len(album)
            print("نُشر (ألبوم):", ids, "ok=", publish_ok, file=sys.stderr)
            if publish_ok and tail:
                if shard_img and u16(tail) <= CAPTION_MAX:
                    r2 = tg_send_photo(shard_img, tail, token, channel)
                    publish_ok = bool(r2.get("ok"))
                    print("نُشر (الشظايا بصورة):",
                          r2.get("result", {}).get("message_id"), "ok=", publish_ok,
                          file=sys.stderr)
                else:
                    r2 = tg_send(tail, token, channel)
                    publish_ok = bool(r2.get("ok"))
                    print("نُشر (تكملة الشظايا):",
                          r2.get("result", {}).get("message_id"), "ok=", publish_ok,
                          file=sys.stderr)
                    if publish_ok and shard_img:
                        r3 = tg_send_photo(shard_img, "", token, channel)
                        publish_ok = bool(r3.get("ok"))
        elif shard_img:
            r = tg_send(post, token, channel)
            publish_ok = bool(r.get("ok"))
            print("نُشر:", publish_ok, r.get("result", {}).get("message_id"), file=sys.stderr)
            if publish_ok:
                r2 = tg_send_photo(shard_img, "", token, channel)
                publish_ok = bool(r2.get("ok"))
        else:
            r = tg_send(post, token, channel)
            publish_ok = bool(r.get("ok"))
            print("نُشر:", publish_ok, r.get("result", {}).get("message_id"), file=sys.stderr)
    else:
        print("TG_TOKEN أو TG_CHANNEL غير مضبوط — ما نُشر", file=sys.stderr)

    if token and channel and not skip_post:
        if publish_ok:
            save_state(PUB_STATE, {"day": today_key})
            print("تم تأكيد نشر منشور اليوم وحفظ الحالة", file=sys.stderr)
        else:
            msg = "⚠️ فشل تأكيد نشر مهام اليوم في تيليجرام؛ لم تُحفظ حالة النشر وستُعاد المحاولة في التشغيل القادم."
            print(msg, file=sys.stderr)
            if admin:
                tg_notify(msg, token, admin)
            sys.exit(1)

    # الأحداث: ينشر بس أول ما يطلع حدث جديد أو يبدأ حدث (مرة وحدة لكل حدث)
    if evs:
        keys = [f"{e['link']}|{e['start']:%Y-%m-%d}" for e in evs]
        state = load_state(EV_STATE)
        posted = state.get("posted", [])
        fresh = [k for k in keys if k not in posted]
        if fresh:
            if token and channel:
                if u16(ev_post) <= 4096:
                    r = tg_send(ev_post, token, channel)
                    print("نُشرت الأحداث:", r.get("result", {}).get("message_id"), file=sys.stderr)
                else:
                    print("نص الأحداث طويل — ما نُشر", file=sys.stderr)
            state["posted"] = list(dict.fromkeys(posted + keys))
            save_state(EV_STATE, state)
        else:
            print("الأحداث: ما في جديد", file=sys.stderr)

    # الأخبار والشروحات: منشور لكل مقال جديد — مرة وحدة، بصورة المقال نفسها
    if news:
        sent: list[dict] = []
        for n in news:
            img = None
            if n.get("img"):
                slug = re.sub(r"\W+", "_", n["url"].rstrip("/").rsplit("/", 1)[-1]) or "news"
                img = download(n["img"], IMGDIR / "news" / f"{slug}.jpg")
            if not img:
                print("خبر بلا صورة — ما نُشر:", n["url"], file=sys.stderr)
                continue
            text = build_news_post(n)
            if not (token and channel):
                sent.append(n)
                continue
            if u16(text) <= CAPTION_MAX:
                r = tg_send_photo(str(img), text, token, channel)
            else:
                r = tg_send(text, token, channel)
                tg_send_photo(str(img), "", token, channel)
            ok = r.get("ok")
            print("نُشر خبر:", n["url"], ok,
                  r.get("result", {}).get("message_id"), file=sys.stderr)
            if ok:
                sent.append(n)
        if sent:
            note_news(sent)
    else:
        print("الأخبار: ما في جديد", file=sys.stderr)

    if token and admin and missing:
        tg_notify("⚠️ مهام بلا ترجمة اليوم: " + " | ".join(missing), token, admin)

    if not args.no_site:
        render_site(post, BASE / "docs", day, missing)


if __name__ == "__main__":
    main()
