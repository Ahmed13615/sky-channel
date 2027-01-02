#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""الناشر التلقائي لمهام سكاي — العربي سكاي.

يسحب المهام والشظايا من 9-bit.jp، يركّب المنشور بقالب القناة،
ينشر النصوص في قناة تيليجرام، وقد يرسل صورة توضيحية للشظية عند توفرها.

التشغيل:
    python3 sky.py --dry-run    # يطبع المنشور ويكتب الموقع بلا نشر
    python3 sky.py              # ينشر في القناة (يحتاج TG_TOKEN و TG_CHANNEL)
"""
import argparse
import atexit
import html
import json
import unicodedata
from difflib import SequenceMatcher
from html.parser import HTMLParser
from io import BytesIO
import os
import random
import re
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
import urllib.parse
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
from pathlib import Path

from translation import translate_jp_to_ar, translate_to_ar
from news_quality import filter_news_items, normalize_sitemap_timestamp
from game_data_quality import validate_events, validate_quests, validate_shard
from source_health import SourceHealthMonitor
from shard_prediction import get_daily_shard

BASE = Path(__file__).resolve().parent

SOURCE_HEALTH = SourceHealthMonitor()

def _print_source_health_report() -> None:
    for line in SOURCE_HEALTH.report_lines():
        print(line, file=sys.stderr)

atexit.register(_print_source_health_report)
QUEST_URL = "https://9-bit.jp/skygold/6593"
SHARD_URL = "https://9-bit.jp/skygold/23767/"
DAILY_QUEST_GUIDE_URL = "https://cotlpocketlab.com/en/daily"
MAX_DAILY_QUEST_IMAGE_BYTES = 8 * 1024 * 1024
MAX_DAILY_QUEST_IMAGE_PIXELS = 20_000_000
EVENTS_URL = "https://9-bit.jp/skygold/017"
HUB_URL = "https://www.9-bit.jp/skygold/"

JST = timezone(timedelta(hours=9))
MECCA = timezone(timedelta(hours=3))


# ---------- fetch ----------
MAX_FETCH_ATTEMPTS = 5
MAX_FETCH_RETRY_WAIT = 12.0
MAX_FETCH_BACKOFF = 8.0


def _retry_after_seconds(error: Exception) -> float | None:
    """Read Retry-After as seconds or an HTTP date, when supplied."""
    if not isinstance(error, urllib.error.HTTPError):
        return None
    value = error.headers.get("Retry-After") if error.headers else None
    if not value:
        return None
    try:
        return max(0.0, float(value.strip()))
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def _is_retryable_fetch_error(error: Exception) -> bool:
    if isinstance(error, urllib.error.HTTPError):
        return error.code in (408, 425, 429) or 500 <= error.code <= 599
    if isinstance(error, urllib.error.URLError):
        return True
    return isinstance(error, (TimeoutError, socket.timeout, ConnectionError, OSError))


def _fetch_retry_delay(error: Exception, attempt: int) -> float:
    """Bounded exponential backoff with small jitter; Retry-After takes priority."""
    retry_after = _retry_after_seconds(error)
    if retry_after is not None:
        return min(retry_after, MAX_FETCH_BACKOFF)
    base = min(2 ** max(0, attempt - 1), MAX_FETCH_BACKOFF)
    return min(base + random.uniform(0.0, 0.25), MAX_FETCH_BACKOFF)


def fetch(url: str, tries: int = 3) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "ja,en;q=0.8",
    })
    attempts = max(1, min(int(tries), MAX_FETCH_ATTEMPTS))
    last = None
    retry_wait = 0.0
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read()
            for enc in ("utf-8", "cp932"):
                try:
                    decoded = raw.decode(enc)
                    SOURCE_HEALTH.record(url, (time.monotonic() - started) * 1000)
                    return decoded
                except UnicodeDecodeError:
                    continue
            decoded = raw.decode("utf-8", "ignore")
            SOURCE_HEALTH.record(url, (time.monotonic() - started) * 1000)
            return decoded
        except Exception as error:
            SOURCE_HEALTH.record(url, (time.monotonic() - started) * 1000, error)
            last = error
            if attempt >= attempts or not _is_retryable_fetch_error(error):
                break
            delay = _fetch_retry_delay(error, attempt)
            remaining = MAX_FETCH_RETRY_WAIT - retry_wait
            if remaining <= 0:
                break
            delay = min(delay, remaining)
            if delay > 0:
                time.sleep(delay)
                retry_wait += delay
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

def parse_quest_location(page: str) -> str | None:
    """Extract an explicit area from a quest guide; never infer it from the quest title."""
    labels = ("発生エリア", "発生場所", "対象エリア", "対象場所", "エリア", "場所", "マップ")
    for cells in table_rows(page):
        if len(cells) < 2:
            continue
        key, value = cells[0][1], cells[1][1]
        if key in labels:
            value = re.sub(r"^(?:エリア|場所|マップ)[:：]?\s*", "", value).strip()
            if value and value not in ("不明", "なし", "全域", "各地", "–", "-"):
                return value
    # Some guide pages use definition lists rather than tables.
    for match in re.finditer(r"<(?:dt|strong)[^>]*>(.*?)</(?:dt|strong)>\s*<(?:dd|p)[^>]*>(.*?)</(?:dd|p)>", page, flags=re.S):
        key, value = clean(match.group(1)), clean(match.group(2))
        if key in labels:
            if value and value not in ("不明", "なし", "全域", "各地", "–", "-"):
                return value
    return None


def enrich_quest_locations(q: dict) -> dict:
    """Fetch each linked quest guide and attach only source-confirmed locations."""
    for quest in q.get("quests", []):
        if quest.get("location_jp"):
            continue
        url = f"https://9-bit.jp/skygold/{quest['id']}/"
        try:
            location = parse_quest_location(fetch(url, tries=1))
            if location:
                quest["location_jp"] = location
                quest["location_url"] = url
        except Exception as exc:
            print(f"تعذّر جلب موقع المهمة {quest.get('id')}: {exc}", file=sys.stderr)
    return q



# ---------- shards ----------
def parse_shards(page: str) -> dict:
    out = {"none": True, "found": False, "place_jp": None, "place_url": None,
           "kind_jp": None, "reward_jp": None, "times_jp": [], "range_jp": ""}
    tbl = block_after(page, "今日の『闇の破片』の場所と報酬")
    if tbl:
        for raw_row in re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, flags=re.S):
            cells = table_rows("<table><tr>" + raw_row + "</tr></table>")
            if not cells:
                continue
            row = cells[0]
            if len(row) == 1:
                out["range_jp"] = row[0][1]
                continue
            if len(row) < 2:
                continue
            k, v = row[0][1], row[1][1]
            raw_cells = re.findall(r"<(?:th|td)[^>]*>(.*?)</(?:th|td)>", raw_row, flags=re.S)
            if "場所" in k:
                out["place_jp"] = v
                if len(raw_cells) > 1:
                    link = re.search(r"""href=["'](https://(?:www\.)?9-bit\.jp/skygold/\d+/?)[\'"]""",
                                     raw_cells[1], flags=re.I)
                    if link:
                        out["place_url"] = link.group(1).replace("www.9-bit.jp", "9-bit.jp")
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


def get_quests(wait: int = 0, force: bool = False) -> tuple[dict | None, str]:
    """جلب المهام من المصدر الحي فقط؛ لا تُستخدم نسخ محفوظة عند تعذّر المصدر."""
    deadline = time.time() + wait
    while True:
        urls = [QUEST_URL] + [u for u in hub_links("今日のデイリークエスト") if u != QUEST_URL]
        for url in urls:
            try:
                q = parse_quests(fetch(url))
                quality_errors = validate_quests(q)
                if quality_errors:
                    print(f"بيانات المهام مرفوضة من {url}: {'؛ '.join(quality_errors)}", file=sys.stderr)
                    continue
            except Exception as e:
                print(f"تعذّر {url}: {e}", file=sys.stderr)
                continue
            if force or (len(q["quests"]) == 4 and same_day_jst(q.get("start"))):
                q = enrich_quest_locations(q)
                return q, url
            print(f"بيانات {url} غير طازجة ({q.get('start')})", file=sys.stderr)
        if time.time() >= deadline:
            return None, ""
        time.sleep(60)


def parse_shard_route(page: str) -> list[str]:
    """Extract only explicit, location-specific directions from a 9-bit area guide."""
    out = []
    for raw in re.findall(r"<p[^>]*>(.*?)</p>", page, flags=re.S):
        text = clean(raw).lstrip("▲").strip()
        if not text:
            continue
        if any(mark in text for mark in ("エリアに入ったら", "エリアに着いたら", "奥の方まで進む",
                                         "入口の前", "付近まで進")):
            if text not in out:
                out.append(text)
    return out[:3]


SHARD_LIBRARY_PATH = BASE / "data" / "shard_locations.json"


def load_shard_library() -> list[dict]:
    """Load the curated, source-linked shard location catalogue."""
    try:
        data = json.loads(SHARD_LIBRARY_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print("تعذّر تحميل دليل مواقع الشظايا:", exc, file=sys.stderr)
        return []
    locations = data.get("locations", []) if isinstance(data, dict) else []
    return [item for item in locations if isinstance(item, dict)]


def enrich_shard_library(shard: dict) -> dict:
    """Attach a pre-curated route and its image-source page to the live shard."""
    raw = (shard.get("place_jp") or "").strip()
    kind = shard.get("kind_jp") or ""
    spot = raw.split(">")[-1].strip()
    candidates = []
    for item in load_shard_library():
        if item.get("area_jp") and item["area_jp"] not in raw:
            continue
        if item.get("kind") == "red" and "赤" not in kind:
            continue
        if item.get("kind") == "black" and "黒" not in kind:
            continue
        if any(token in spot for token in item.get("match", [])):
            candidates.append(item)
    if candidates:
        selected = max(candidates, key=lambda item: max(
            (len(token) for token in item.get("match", []) if token in spot),
            default=0))
        shard["library_location"] = selected
        shard["route_ar"] = selected.get("route", [])
        shard["image_page"] = selected.get("image_page")
    return shard


def extract_page_image_url(page: str) -> str | None:
    """Find a page's Open Graph image without downloading or rehosting it."""
    patterns = (
        r"""<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["']""",
        r"""<meta[^>]+content=["']([^"']+)["'][^>]+property=["']og:image["']""",
    )
    for pattern in patterns:
        match = re.search(pattern, page, flags=re.I)
        if match:
            url = html.unescape(match.group(1).strip())
            if url.startswith("https://"):
                return url
    return None


def enrich_shard_image(shard: dict) -> dict:
    """Resolve the guide's representative image for the current shard location."""
    page_url = shard.get("place_url") or shard.get("image_page")
    if not page_url or not re.fullmatch(r"https://9-bit\.jp/skygold/\d+/?", page_url):
        return shard
    try:
        image_url = extract_page_image_url(fetch(page_url, tries=1))
        if image_url:
            shard["image_url"] = image_url
            shard["image_source_url"] = page_url
    except Exception as exc:
        print("تعذّر جلب صورة دليل الشظية:", exc, file=sys.stderr)
    return shard


def enrich_shard_route(shard: dict) -> dict:
    """Load exact-area directions from the daily guide when available."""
    url = shard.get("place_url")
    if not url or not re.fullmatch(r"https://9-bit\.jp/skygold/\d+/?", url):
        return shard
    try:
        shard["route_jp"] = parse_shard_route(fetch(url, tries=1))
        if shard["route_jp"]:
            shard["route_url"] = url
    except Exception as exc:
        print("تعذّر جلب دليل مسار الشظية:", exc, file=sys.stderr)
    return shard


def get_shards(wait: int = 0) -> dict:
    """Use Sky Shards' daily prediction + community overrides; fail closed on errors."""
    deadline = time.time() + wait
    while True:
        try:
            shard = get_daily_shard()
            quality_errors = validate_shard(shard)
            if quality_errors:
                raise RuntimeError("بيانات الشظية غير صالحة: " + "؛ ".join(quality_errors))
            if shard.get("warning"):
                raise RuntimeError(f"Sky Shards تحذير: {shard.get('warning')}")
            if shard.get("none"):
                return shard
            shard = enrich_shard_library(shard)
            shard = enrich_shard_route(shard)
            shard = enrich_shard_image(shard)
            return shard
        except Exception as exc:
            print(f"تعذّر التحقق من بيانات Sky Shards اليومية: {exc}", file=sys.stderr)
            if time.time() >= deadline:
                return {
                    "none": False, "unknown": True, "place_jp": None,
                    "kind_jp": None, "reward_jp": None, "times_jp": [],
                    "range_jp": "", "source": "Sky Shards community prediction",
                }
            time.sleep(60)


# ---------- translate ----------
def realm_ar(jp: str | None) -> str:
    return tr(jp) or "عالم سكاي"


def area_ar(jp: str | None) -> str:
    return tr(jp) or realm_ar(jp)


def translate_quest(jp: str) -> dict:
    """ترجمة المهمة وإرفاق الموقع أو خطواته عندما يكونان معروفين من دليل موثوق."""
    t = (jp or "").strip()
    ar = tr(t)
    if ar:
        known_locations = {
            "草原で精霊の記憶を呼び起こす": "مرج ضوء النهار",
            "光のかけらを30個集める": "أي مكان",
            "楽園の島々で巨大なマンタに乗る": "جزر الملاذ",
            "楽園の島々に現れた汚染された間欠泉に向かう": "جزر الملاذ",
            "雨林で虹のキャンドルを見つける": "الغابة المخفية",
            "雨林を訪れしばしの間若木を愛でる": "الغابة المخفية",
            "５人の異なるプレイヤーに呼びかける": "أي مكان",
            "他のプレイヤーと感情表現を使う": "أي مكان",
            "プレイヤーに手を振る": "أي مكان",
            "新たな知り合いを作る": "أي مكان",
            "フレンドとハグをする": "أي مكان",
            "蝕む闇を10個溶かす": "أي منطقة",
        }
        details = None
        location = known_locations.get(t)

        # 2027-01-02 daily quests: distinguish the quest realm from each
        # task's actual location. These locations are stable game locations.
        if ("紫色の光" in t or "紫の光" in t
                or "الضوء البنفسجي" in ar or "الأضواء الأرجوانية" in ar):
            location = "قبو المعرفة > الأرشيف خلف الباب ذي اللاعبين"
            details = (
                "من مدخل قبو المعرفة اتجه إلى المنصة اليمنى وافتح الباب مع لاعب آخر؛ "
                "ستجد الضوء البنفسجي يدور داخل الأرشيف."
            )
        elif ("祖たる賢者" in t or "賢者の記憶" in t
              or ("الجد" in ar and "الحكيم" in ar)):
            location = "قبو المعرفة > الأرشيف خلف الباب ذي اللاعبين"
            details = (
                "من مدخل قبو المعرفة اتجه إلى المنصة اليمنى وافتح الباب مع لاعب آخر؛ "
                "داخل الأرشيف أعد إحياء ذكرى الجد الحكيم على إحدى المنصات."
            )
        elif (("20" in ar and "شمعة" in ar and ("أشعل" in ar or "إشعال" in ar))
              or "20本" in t):
            location = "أي مكان في المملكة"
        elif ("انحن" in ar and "لاعب" in ar) or ("プレイヤー" in t and "お辞儀" in t):
            location = "أي مكان في المملكة"

        return {"emoji": "🌟", "text": ar, "location": location,
                "details": details, "matched": True, "mt": True}
    return {"emoji": "🌟", "text": "تعذّرت الترجمة", "location": None,
            "details": None, "matched": False, "unknown": t}


# ---------- machine translation ----------
def tr(text: str | None) -> str | None:
    """ترجمة ياباني إلى عربي مع مصطلحات سكاي المحمية وإعادة المحاولة."""
    return translate_jp_to_ar(text)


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
        print("تعذّر جلب الأحداث؛ أوقف النشر لإعادة المحاولة:", e, file=sys.stderr)
        raise RuntimeError("تعذّر التحقق من مصدر الأحداث") from e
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
    # A single 9-bit guide URL may be reused for recurring editions.
    # Deduplicate the same occurrence, not every row sharing the guide URL.
    occurrences = {}
    deduplicated = []
    for event in out:
        identity = (event["link"], event["start"], event["end"])
        previous = occurrences.get(identity)
        if previous is None:
            occurrences[identity] = event
            deduplicated.append(event)
        elif previous["title_jp"] != event["title_jp"]:
            raise RuntimeError("تعارض اسم الحدث للتواريخ نفسها؛ أوقف النشر للمراجعة")
    out = deduplicated
    quality_errors = validate_events(out)
    if quality_errors:
        raise RuntimeError("بيانات الأحداث غير صالحة: " + "؛ ".join(quality_errors))
    return out


def active_events(evts: list[dict]) -> list[dict]:
    now = datetime.now(JST)
    return [e for e in evts if e["start"] <= now <= e["end"] + timedelta(days=1)]


def _ar_date(d) -> str:
    return f"{d.day} {MONTHS_AR[d.month - 1]}"


def build_events_post(evts: list[dict]) -> str:
    parts = ["🎉 ⫷ أحــــداث سكاي الحاليــة ⫸", LINE, ""]
    for e in evts:
        title = tr(e["title_jp"])
        if not title:
            raise RuntimeError(f"تعذّرت ترجمة اسم الحدث؛ لن يُنشر نص ياباني: {e.get('link', '')}")
        parts += [f"🎪 {title}",
                  f"📅 من {_ar_date(e['start'])} إلى {_ar_date(e['end'])}",
                  ""]
    parts += [LINE, "تابعوا العربي سكاي لمعرفة مواعيد وأخبار أحداث اللعبة."]
    return "\n".join(parts)


def load_state(path: Path) -> dict:
    """Load state without silently treating corruption as an empty publication history."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"ملف الحالة تالف أو غير قابل للقراءة: {path}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"تنسيق ملف الحالة غير صالح: {path}")
    return data


def state_string_list(state: dict, key: str, path: Path) -> list[str]:
    """Validate persisted string-list fields before using them for deduplication."""
    value = state.get(key, [])
    if (not isinstance(value, list)
            or any(not isinstance(item, str) or not item for item in value)
            or len(value) != len(set(value))):
        raise RuntimeError(f"حقل {key} في ملف الحالة غير صالح: {path}")
    return value


def save_state(path: Path, data: dict) -> None:
    """Write state atomically so an interrupted run cannot leave truncated JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=1)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as temp:
            temp_path = Path(temp.name)
            temp.write(payload)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


# ---------- daily publication limit ----------
DAILY_STATE = BASE / "state" / "daily_posts.json"
def daily_posts(day: str) -> list[str]:
    state = load_state(DAILY_STATE)
    if state.get("day") != day:
        return []
    return state_string_list(state, "published", DAILY_STATE)


def daily_message_count(day: str) -> int:
    """Count confirmed Telegram messages for diagnostics; there is no daily cap."""
    state = load_state(DAILY_STATE)
    if state.get("day") != day:
        return 0
    published = state_string_list(state, "published", DAILY_STATE)
    count = state.get("message_count", len(published))
    if type(count) is not int or count < len(published):
        raise RuntimeError("عداد رسائل اليوم غير صالح؛ أوقف النشر.")
    return count


def can_publish_daily(day: str, slot: str) -> bool:
    return slot not in daily_posts(day)


def can_publish_companion_photo(day: str) -> bool:
    """Companion photos are not restricted by a daily message quota."""
    return True


def mark_daily_published(
    day: str,
    slot: str,
    message_id: int | str | None = None,
    extra_message_id: int | str | None = None,
) -> None:
    """Atomically record a post and any confirmed companion message."""
    if not isinstance(slot, str) or not slot:
        raise ValueError("نوع المنشور غير صالح.")
    if extra_message_id is not None and (
            not isinstance(extra_message_id, (int, str)) or not str(extra_message_id)):
        raise ValueError("معرّف الرسالة الإضافية غير صالح.")
    state = load_state(DAILY_STATE)
    same_day = state.get("day") == day
    published = list(state_string_list(state, "published", DAILY_STATE)) if same_day else []
    message_count = daily_message_count(day) if same_day else 0
    raw_ids = state.get("message_ids", {}) if same_day else {}
    if (not isinstance(raw_ids, dict)
            or any(not isinstance(key, str) or not isinstance(value, str) for key, value in raw_ids.items())):
        raise RuntimeError("معرّفات الرسائل اليومية غير صالحة؛ أوقف النشر.")
    message_ids = dict(raw_ids)
    extra_ids = state.get("extra_message_ids", []) if same_day else []
    if (not isinstance(extra_ids, list)
            or any(not isinstance(value, str) for value in extra_ids)
            or len(extra_ids) != len(set(extra_ids))):
        raise RuntimeError("سجل الرسائل الإضافية غير صالح؛ أوقف النشر.")
    extra_ids = list(extra_ids)

    add_slot = slot not in published
    add_extra = extra_message_id is not None and str(extra_message_id) not in extra_ids
    needed = int(add_slot) + int(add_extra)
    if add_slot:
        published.append(slot)
    if message_id is not None:
        message_ids[slot] = str(message_id)
    if add_extra:
        extra_ids.append(str(extra_message_id))
    state_out = {
        "day": day,
        "published": published,
        "message_ids": message_ids,
        "message_count": message_count + needed,
    }
    if extra_ids:
        state_out["extra_message_ids"] = extra_ids
    save_state(DAILY_STATE, state_out)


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
    successful_sitemaps = 0
    for sm in NEWS_SITEMAPS:
        try:
            page = fetch(sm)
            successful_sitemaps += 1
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
            lastmod = normalize_sitemap_timestamp(lm.group(1) if lm else "")
            if not lastmod:
                continue
            out.append({"url": u, "lastmod": lastmod})
    if successful_sitemaps == 0:
        raise RuntimeError("تعذّر الوصول إلى جميع خرائط الأخبار؛ لن نعتبر ذلك عدم وجود أخبار")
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


OFFICIAL_STEAM_NEWS_URL = (
    "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
    "?appid=2325290&count=30&maxlength=1200&format=json"
)
OFFICIAL_HELPSHIFT_URL = (
    "https://thatgamecompany.helpshift.com/hc/en/17-sky-children-of-the-light/"
    "section/110-patch-notes/"
)

OFFICIAL_BLOG_URL = "https://www.thatskygame.com/news/"


def _html_tag_attributes(tag: str) -> dict[str, str]:
    """Parse HTML attributes without depending on their order."""
    attrs = {}
    for match in re.finditer(
            r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
            tag, flags=re.I):
        name = match.group(1).lower()
        value = next((part for part in match.groups()[1:] if part is not None), "")
        attrs[name] = html.unescape(value).strip()
    return attrs


def _blog_meta(page: str, key: str) -> str:
    for tag in re.findall(r"<meta\b[^>]*>", page, flags=re.I):
        attrs = _html_tag_attributes(tag)
        if attrs.get("property", "").lower() == key.lower() or attrs.get("name", "").lower() == key.lower():
            return attrs.get("content", "")
    return ""


def parse_official_blog_links(page: str) -> list[str]:
    """Extract canonicalized article URLs from the official Sky News section."""
    out, seen = [], set()
    for href in re.findall(r'<a\b[^>]*href=["\']([^"\']+)["\']', page, flags=re.I):
        url = urllib.parse.urljoin(OFFICIAL_BLOG_URL, html.unescape(href))
        parsed = urllib.parse.urlparse(url)
        if (parsed.scheme.lower() != "https"
                or parsed.hostname is None
                or parsed.hostname.lower() not in ("thatskygame.com", "www.thatskygame.com")
                or parsed.port not in (None, 443)
                or not parsed.path.startswith("/news/")
                or parsed.path.rstrip("/") == "/news"):
            continue
        canonical = urllib.parse.urlunparse((
            "https", "www.thatskygame.com", parsed.path.rstrip("/") + "/", "", "", ""
        ))
        if canonical not in seen:
            seen.add(canonical)
            out.append(canonical)
    return out


def parse_official_blog_timestamp(page: str) -> str:
    """Read publication time from metadata regardless of HTML attribute order."""
    raw = (_blog_meta(page, "article:published_time")
           or _blog_meta(page, "datePublished"))
    if not raw:
        for tag in re.findall(r"<time\b[^>]*>", page, flags=re.I):
            raw = _html_tag_attributes(tag).get("datetime", "")
            if raw:
                break
    if not raw:
        return ""
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        return ""


def official_blog_entries() -> list[dict]:
    """Fetch dated posts from Sky's first-party news blog."""
    try:
        listing = fetch(OFFICIAL_BLOG_URL, tries=1)
    except Exception as exc:
        print("تعذّر جلب مدونة Sky الرسمية:", exc, file=sys.stderr)
        return []
    out = []
    for url in parse_official_blog_links(listing)[:1]:
        try:
            page = fetch(url, tries=1)
            title_source = _blog_meta(page, "og:title")
            if not title_source:
                title_match = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
                title_source = title_match.group(1) if title_match else ""
            if not title_source:
                continue
            title_source = clean(title_source)
            title_source = re.sub(r"\s*(?:\||-)\s*That Sky Game.*$", "", title_source, flags=re.I).strip()
            desc_source = clean(_blog_meta(page, "og:description")
                                or _blog_meta(page, "description"))
            ts = parse_official_blog_timestamp(page)
            if not title_source or not ts:
                continue
            out.append({
                "url": url, "title_source": title_source,
                "desc_source": desc_source[:700], "ts": ts,
                "source": "مدونة Sky الرسمية", "img": "",
                "source_lang": "auto",
            })
        except Exception as exc:
            print("تعذّر جلب مقال مدونة Sky:", url, exc, file=sys.stderr)
    return out


def _official_date_from_title(title: str) -> str:
    """استخراج تاريخ منشور مركز الدعم من عنوانه؛ نرفض المقال بلا تاريخ واضح."""
    months = ("January|February|March|April|May|June|July|August|"
              "September|October|November|December")
    match = re.search(rf"({months})\s+(\d{{1,2}})(?:st|nd|rd|th)?[,]?\s+(\d{{4}})", title, re.I)
    if not match:
        return ""
    try:
        return datetime.strptime(
            f"{match.group(1)} {match.group(2)} {match.group(3)}",
            "%B %d %Y"
        ).replace(tzinfo=timezone.utc).isoformat()
    except ValueError:
        return ""


def parse_steam_news(payload: dict) -> list[dict]:
    """تطبيع أخبار Steam المنشورة من حساب مطوري Sky الرسمي."""
    appnews = payload.get("appnews", {})
    items = appnews.get("newsitems", []) if isinstance(appnews, dict) else []
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = clean(item.get("title", ""))
        url = item.get("url", "").strip()
        if not title or not url.startswith("https://steamcommunity.com/"):
            continue
        try:
            ts = datetime.fromtimestamp(int(item.get("date")), timezone.utc).isoformat()
        except (TypeError, ValueError, OSError):
            continue
        out.append({
            "url": url, "title_source": title,
            "desc_source": clean(item.get("contents", ""))[:700],
            "ts": ts, "source": "إعلانات مطوري Sky على Steam",
            "img": item.get("preview", "") or "", "source_lang": "auto",
        })
    return out


def parse_helpshift_entries(page: str) -> list[dict]:
    """استخراج روابط ملاحظات التحديث الرسمية المؤرخة من مركز الدعم."""
    out, seen = [], set()
    pattern = r'<a\b[^>]*href=["\']([^"\']*/articles/[^"\']+)["\'][^>]*>(.*?)</a>'
    for href, label in re.findall(pattern, page, flags=re.I | re.S):
        raw_title = clean(label)
        if not raw_title or not re.search(r"\b(?:Update|Hotfix|Patch Notes)\b", raw_title, re.I):
            continue
        months = ("January|February|March|April|May|June|July|August|"
                  "September|October|November|December")
        date_match = re.search(
            rf"(?:{months})\s+\d{{1,2}}(?:st|nd|rd|th)?[,]?\s+\d{{4}}",
            raw_title, re.I
        )
        title = raw_title[:date_match.end()].strip() if date_match else raw_title
        excerpt = raw_title[date_match.end():].strip(" .-–—") if date_match else ""
        ts = _official_date_from_title(title)
        if not ts:
            continue
        url = urllib.parse.urljoin(OFFICIAL_HELPSHIFT_URL, html.unescape(href))
        if url in seen:
            continue
        seen.add(url)
        out.append({
            "url": url, "title_source": title, "desc_source": excerpt[:700],
            "ts": ts, "source": "مركز دعم thatgamecompany الرسمي",
            "img": "", "source_lang": "auto",
        })
    return out


def official_news_entries() -> list[dict]:
    """يجمع الإعلانات الرسمية؛ تعطل مصدر واحد لا يعطل بقية المصادر."""
    out: list[dict] = []
    try:
        payload = json.loads(fetch(OFFICIAL_STEAM_NEWS_URL, tries=1))
        out.extend(parse_steam_news(payload))
    except Exception as exc:
        print("تعذّر جلب إعلانات Steam الرسمية:", exc, file=sys.stderr)
    try:
        page = fetch(OFFICIAL_HELPSHIFT_URL, tries=1)
        out.extend(parse_helpshift_entries(page))
    except Exception as exc:
        print("تعذّر جلب ملاحظات التحديث الرسمية:", exc, file=sys.stderr)
    out.extend(official_blog_entries())

    # منع الخبر نفسه إذا ظهر في Steam ومركز الدعم والمدونة الرسمية بعنوان متطابق.
    unique = {}
    for item in out:
        # Unicode-aware normalization keeps Japanese and other non-Latin titles distinct.
        key = re.sub(r"[^\w]+", "", item["title_source"].casefold(), flags=re.UNICODE)
        if not key:
            key = item["url"].rstrip("/").casefold()
        current = unique.get(key)
        if (not current
                or "مدونة Sky الرسمية" in item["source"]
                or ("مركز دعم" in item["source"] and "مدونة Sky الرسمية" not in current["source"])):
            unique[key] = item
    return list(unique.values())


def get_news(limit: int = 3) -> list[dict]:
    """أخبار جديدة من المصادر الرسمية أولاً ثم 9-bit؛ أول تشغيل يسجل الموجود بلا نشر."""
    state = load_state(NEWS_STATE)
    saved_items = state.get("items", [])
    if (not isinstance(saved_items, list)
            or any(not isinstance(item, dict) or not isinstance(item.get("url"), str) for item in saved_items)):
        raise RuntimeError("قائمة الأخبار المحفوظة غير صالحة؛ أوقف النشر.")
    try:
        entries = sitemap_entries()
    except Exception as exc:
        print("تعذّر مصدر أخبار 9-bit:", exc, file=sys.stderr)
        entries = []
    official = official_news_entries()
    if not entries and not official:
        raise RuntimeError("تعذّر الوصول إلى جميع مصادر الأخبار؛ لن نعتبر ذلك عدم وجود أخبار")

    all_urls = [e["url"] for e in entries] + [e["url"] for e in official]
    if not state.get("seen"):
        state["seen"] = list(dict.fromkeys(all_urls))
        state.setdefault("items", [])
        state["official_seeded"] = True
        state["blog_seeded"] = any("مدونة Sky الرسمية" in e.get("source", "") for e in official)
        save_state(NEWS_STATE, state)
        print(f"الأخبار: أول تشغيل — سجّلت {len(state['seen'])} مقال بلا نشر", file=sys.stderr)
        return []

    # عند إدخال المصادر الرسمية لأول مرة، نثبت خط البداية الحالي كي لا ننشر الأرشيف.
    if official and not state.get("official_seeded"):
        state["seen"] = list(dict.fromkeys(state.get("seen", []) + [e["url"] for e in official]))
        state["official_seeded"] = True
        save_state(NEWS_STATE, state)
        print(f"الأخبار الرسمية: تم تسجيل {len(official)} إعلان حالي كخط بداية بلا نشر", file=sys.stderr)

    # إضافة المدونة لأول مرة: سجّل الموجود حالياً كخط بداية، لا كأخبار جديدة.
    blog_items = [e for e in official if "مدونة Sky الرسمية" in e.get("source", "")]
    if blog_items and not state.get("blog_seeded"):
        state["seen"] = list(dict.fromkeys(state.get("seen", []) + [e["url"] for e in blog_items]))
        state["blog_seeded"] = True
        save_state(NEWS_STATE, state)
        print(f"مدونة Sky: تم تسجيل {len(blog_items)} مقال حالي كخط بداية بلا نشر", file=sys.stderr)

    known = set(state_string_list(state, "seen", NEWS_STATE))
    skip_urls = {x.rstrip("/") for x in NEWS_SKIP_URLS}
    cutoff = datetime.now(timezone.utc) - timedelta(days=NEWS_WINDOW)
    out: list[dict] = []
    skipped: list[str] = []

    for e in entries:
        u = e["url"]
        if u in known or u.rstrip("/") in skip_urls:
            continue
        if e["lastmod"]:
            try:
                if datetime.fromisoformat(e["lastmod"].replace("Z", "+00:00")) < cutoff:
                    continue
            except ValueError:
                continue
        m = page_meta(u)
        if not m or not m["title_jp"]:
            continue
        if any(k in m["title_jp"] for k in NEWS_SKIP):
            skipped.append(u)
            continue
        m["title"] = tr(m["title_jp"])
        if not m["title"]:
            print("عنوان خبر 9-bit لم يجتز فحص الترجمة؛ تأجيله:", u, file=sys.stderr)
            continue
        m["desc"] = (tr(m["desc_jp"][:500]) or "").strip() if m["desc_jp"] else ""
        if m["desc_jp"] and not m["desc"]:
            print("تعذّرت ترجمة وصف خبر 9-bit؛ سيُنشر العنوان فقط:", u, file=sys.stderr)
        for boiler in ("يرجى الرجوع إلى هذه الصفحة", "يرجى الرجوع إلى هذا إذا",
                       "يرجى الرجوع إلى هذه", "يرجى الاطلاع على هذه"):
            if boiler in m["desc"]:
                m["desc"] = m["desc"].split(boiler)[0].strip(" .،")
        if len(m["desc"]) > 400:
            m["desc"] = m["desc"][:400].rsplit(" ", 1)[0] + "…"
        m.update({"ts": e["lastmod"], "source": "9-bit.jp", "source_lang": "ja"})
        out.append(m)

    for item in official:
        if item["url"] in known:
            continue
        try:
            if datetime.fromisoformat(item["ts"]) < cutoff:
                continue
        except (TypeError, ValueError):
            continue
        title = translate_to_ar(item["title_source"])
        if not title:
            print("عنوان الإعلان الرسمي لم يجتز فحص الترجمة؛ تأجيله:", item["url"], file=sys.stderr)
            continue
        desc_source = item.get("desc_source", "")
        desc = translate_to_ar(desc_source[:700]) if desc_source else ""
        if desc_source and not desc:
            print("تعذّرت ترجمة ملخص الإعلان الرسمي؛ تأجيله بدلاً من نشر نص ناقص:", item["url"], file=sys.stderr)
            continue
        item["title"] = title
        item["desc"] = (desc or "")[:500]
        item["title_jp"] = item["title_source"]
        item["desc_jp"] = desc_source
        out.append(item)

    if skipped:
        current_seen = state_string_list(state, "seen", NEWS_STATE)
        state["seen"] = list(dict.fromkeys(current_seen + skipped))
        save_state(NEWS_STATE, state)
    # Normalize article URLs, reject stale/future/invalid candidates, and collapse
    # tracking-URL variants before editorial ranking. This is pure and never writes state.
    out = filter_news_items(
        out,
        known_urls=known,
        now=datetime.now(timezone.utc),
        max_age=timedelta(days=NEWS_WINDOW),
    )
    out.sort(key=news_sort_key, reverse=True)
    return out[:max(0, limit)]


NEWS_PRIORITY_TERMS = (
    (("アップデート", "パッチノート", "メンテナンス", "不具合修正"), 5),
    (("コラボ", "新エリア", "新アイテム", "新機能"), 4),
    (("季節", "イベント", "再訪", "精霊", "日々"), 3),
)
OFFICIAL_NEWS_SOURCES = {
    "إعلانات مطوري Sky على Steam",
    "مركز دعم thatgamecompany الرسمي",
    "مدونة Sky الرسمية",
}


def news_priority(item: dict) -> int:
    """درجة تحريرية؛ تمنح التحديثات المهمة من المصادر الرسمية أولوية إضافية."""
    text = (f"{item.get('title_jp', '')} {item.get('desc_jp', '')} "
            f"{item.get('title_source', '')} {item.get('desc_source', '')}").casefold()
    if any(term in text for term in ("update", "patch notes", "hotfix", "maintenance", "bug fix")):
        base = 6
    elif any(term in text for term in ("collaboration", "new area", "new feature", "new item")):
        base = 5
    elif any(term in text for term in ("season", "event", "traveling spirit", "days of")):
        base = 4
    else:
        base = next(
            (score for terms, score in NEWS_PRIORITY_TERMS if any(term in text for term in terms)),
            1,
        )

    # لا نرفع الأخبار العامة لمجرد أنها رسمية؛ التعزيز للتحديثات/المحتوى المهم فقط.
    if base >= 4 and item.get("source") in OFFICIAL_NEWS_SOURCES:
        return base + 2
    return base


def news_sort_key(item: dict) -> tuple[int, float, str]:
    """الأولوية التحريرية أولاً، ثم الأحدث عند تساوي الأهمية."""
    raw_ts = item.get("ts", "")
    try:
        parsed = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        timestamp = parsed.astimezone(timezone.utc).timestamp()
    except (AttributeError, TypeError, ValueError, OverflowError):
        timestamp = 0.0
    return (news_priority(item), timestamp, item.get("url", ""))


def build_news_post(n: dict) -> str:
    # قالب عام بلا روابط أو إسناد للمصدر.
    parts = ["📰 ⫷ أخبار وتحديثات سكاي ⫸", LINE, "",
             f"📌 {n['title']}", ""]
    if n.get("desc"):
        parts += ["📝 ملخص الخبر:", n["desc"], ""]
    if n.get("ts"):
        parts += [f"📅 تاريخ النشر/التحديث: {n['ts'][:10]}"]
    parts += ["", LINE, "تابعوا العربي سكاي لكل جديد في عالم Sky."]
    return "\n".join(parts).strip()


def note_news(items: list[dict]) -> None:
    """يسجّل الأخبار المنشورة للموقع (آخر ٣٠)."""
    state = load_state(NEWS_STATE)
    seen = state_string_list(state, "seen", NEWS_STATE)
    state["seen"] = list(dict.fromkeys(seen + [i["url"] for i in items]))
    have = state.get("items", [])
    if (not isinstance(have, list)
            or any(not isinstance(item, dict) or not isinstance(item.get("url"), str) for item in have)):
        raise RuntimeError("قائمة الأخبار المحفوظة غير صالحة؛ أوقف النشر.")
    have = [x for x in have if x.get("url") not in {i["url"] for i in items}]
    have = [{"url": i["url"], "title": i["title"], "desc": i.get("desc", ""), "ts": i.get("ts", "")}
            for i in items] + have
    state["items"] = have[:30]
    save_state(NEWS_STATE, state)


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


def shard_reward_text(shard: dict) -> str:
    """Return a grounded reward estimate; never invent a precise value for unknown areas."""
    kind = shard.get("kind_jp") or ""
    if "赤" in kind and shard.get("reward_ac") is not None:
        return f"{shard['reward_ac']:g} شمعة صعود"
    place = (shard.get("place_jp") or "").split(">")[-1]
    place = re.sub(r"\s+", "", place)
    if "黒" in kind:
        return "1–2 شمعة عادية (بحسب مستوى شريط الشموع لديك)"
    if "赤" in kind:
        rewards = {
            "洞窟": "2 شمعة نجمة",
            "墓所": "2 شمعة نجمة",
            "鳥の巣": "2.5 شمعة نجمة",
            "森の庭": "2.5 شمعة نجمة",
            "夢見の町": "2.5 شمعة نجمة",
            "カニの原": "2.5 شمعة صعود",
            "カニの沼地": "2.5 شمعة صعود",
            "晴れ間": "2.5 شمعة صعود",
            "隠者の峠": "3.5 شمعة نجمة",
            "楽園の島々": "3.5 شمعة نجمة",
            "高台広場": "3.5 شمعة نجمة",
            "ツリーハウス": "3.5 شمعة نجمة",
            "海月の入り江": "3.5 شمعة نجمة",
            "忘れられた方舟": "3.5 شمعة نجمة",
        }
        for key, value in rewards.items():
            if key in place:
                return value
        return "من 2 إلى 3.5 شمعة صعود حسب موقع الشظية؛ العدد الدقيق غير مؤكد"
    return "نوع المكافأة غير مؤكد من المصدر"


def build_post(q: dict, s: dict) -> tuple[str, list[str]]:
    realm = realm_ar(q["realm_jp"])
    tasks = [translate_quest(x["jp"]) for x in q["quests"]]
    missing = [t.get("unknown") for t in tasks if t.get("unknown")]

    parts = ["✨🖤⫷ المهــــام اليــوميــــة ⫸🖤✨",
             f"🌍 العالم الأساسي في دليل اليوم: {realm}", LINE, ""]
    for i, t in enumerate(tasks):
        loc_jp = q["quests"][i].get("location_jp")
        loc = area_ar(loc_jp) if loc_jp else (t.get("location") or "يُنجز في أي مكان إذا كانت المهمة اجتماعية")
        parts += [f"🌟 المهمة {QNUM[i]}", f"➤ {t['emoji']} {t['text']}",
                  f"📍 الموقع: {loc}"]
        if t.get("details"):
            parts.append(f"🧭 طريقة الوصول: {t['details']}")
        parts.append("")

    # لا نعرض وعداً بصورة مرافقة هنا؛ تُرسل الصورة فقط إذا طابقت الأدلة فعلياً.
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
    s_realm = s.get("realm_ar") or (realm_ar(s_realm_jp.strip()) if spot_jp else realm)
    def _place(x: str) -> str:
        return tr(x) or realm_ar(x)

    place = s.get("place_ar") or (" أو ".join(_place(x.strip()) for x in spot_jp.split("または"))
             if spot_jp else (tr(raw) or "غير محدد في المصدر"))
    kind = s["kind_jp"] or ""
    if "赤" in kind:
        color = "أحمر 🔴"
        note = "🔻 الشظية الحمراء تمنح شموع الصعود وتفتح منطقة الذكرى."
    else:
        color = "أسود ⚫"
        note = "🔻 الشظية السوداء تعطيك شموع عادية فقط."
    reward = shard_reward_text(s)
    tm = shard_windows(s["times_jp"])
    route_steps = list(s.get("route_ar") or [])
    if not route_steps:
        route_steps = [tr(step) for step in (s.get("route_jp") or [])]
        route_steps = [step for step in route_steps if step]

    shard_heading = "🖤🔴 ⫷ الشــــظايا اليــــوم ⫸ 🔴🖤" if "赤" in kind else "🖤⚫ ⫷ الشــــظايا اليــــوم ⫸ ⚫🖤"
    parts += [shard_heading, LINE, "",
              f"🌍 العالم: {s_realm}",
              f"🗺️ الخريطة: {place}",
              f"🎨 لون الشظية: {color}",
              f"🎁 المكافأة: {reward}",
              "📌 الموقع والأوقات وفق جدول مجتمعي قابل للتغيير، وليست بيانات رسمية.", "",
              "⏰ أوقات السقوط – بتوقيت مكة المكرمة"]
    for i, t in enumerate(tm):
        parts.append(f"{QNUM[i]} {t}")
    parts += ["",
              LINE, "🧭 ⫷ طـريـقــة الـوصــــول ⫸", LINE, "",
              f"1. ادخل من بوابة {s_realm} في الديار.",
              "2. اتبع علامة الشظية فوق البوابة، ثم اتجه إلى المنطقة المحددة.",
              *([f"{i}. {step}" for i, step in enumerate(route_steps, start=3)]
                if route_steps else
                [f"3. الموقع المحدد: {place}. لا يتوفر في المصدر مسار داخلي أدق لهذا الموقع؛ اتبع علامة الشظية داخل المنطقة."]),
              f"{(3 + len(route_steps)) if route_steps else 4}. احرق النباتات المظلمة وأكمل النشاط لاستلام المكافأة.",
              "",
              note,
              "لا تنسو مشاركة قناتنا معا اصدقائكم ❤🫶"]
    return "\n".join(parts), missing


# ---------- telegram ----------
def tg_message_ok(response: dict) -> bool:
    """نجاح Telegram يتطلب ok=true ومعرّف رسالة فعلياً."""
    result = response.get("result")
    return bool(response.get("ok")) and isinstance(result, dict) and bool(result.get("message_id"))


def _tg_send_once(text: str, token: str, chat: str) -> dict:
    """Send plain text once and normalize Telegram HTTP error responses."""
    if u16(text) > 4096:
        raise ValueError("نص الرسالة يتجاوز حد تيليجرام البالغ 4096 وحدة UTF-16")
    data = urllib.parse.urlencode({
        "chat_id": chat,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", "replace")
        try:
            result = json.loads(payload)
        except (TypeError, ValueError):
            result = {"ok": False, "description": f"Telegram HTTP {exc.code}"}
        result.setdefault("ok", False)
        result.setdefault("error_code", exc.code)
        return result
    try:
        result = json.loads(payload)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("استجابة تيليجرام ليست JSON صالحاً") from exc
    if not isinstance(result, dict):
        raise RuntimeError("استجابة تيليجرام غير متوقعة")
    return result


def _tg_send_photo_once(photo_url: str, caption: str, token: str, chat: str) -> dict:
    """Send a source-hosted shard guide image once."""
    data = urllib.parse.urlencode({
        "chat_id": chat,
        "photo": photo_url,
        "caption": caption[:900],
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=data)
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", "replace")
        try:
            result = json.loads(payload)
        except (TypeError, ValueError):
            result = {"ok": False, "description": f"Telegram HTTP {exc.code}"}
        result.setdefault("ok", False)
        result.setdefault("error_code", exc.code)
        return result
    try:
        result = json.loads(payload)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("استجابة تيليجرام للصورة ليست JSON صالحاً") from exc
    if not isinstance(result, dict):
        raise RuntimeError("استجابة تيليجرام للصورة غير متوقعة")
    return result



MAX_TELEGRAM_ATTEMPTS = 5
MAX_TELEGRAM_RETRY_WAIT = 60.0


def _telegram_retry_delay(response: dict, attempt: int) -> float:
    parameters = response.get("parameters") if isinstance(response, dict) else None
    retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
    if isinstance(retry_after, (int, float)) and retry_after >= 0:
        return min(float(retry_after), MAX_TELEGRAM_RETRY_WAIT)
    return min(2 ** (attempt - 1), 16)


def _telegram_send_with_retry(sender, *args) -> dict:
    """Retry transient Telegram failures up to five total attempts."""
    last_error = None
    waited = 0.0
    for attempt in range(1, MAX_TELEGRAM_ATTEMPTS + 1):
        try:
            response = sender(*args)
            if tg_message_ok(response):
                return response
            code = response.get("error_code") if isinstance(response, dict) else None
            retryable = code == 429 or (isinstance(code, int) and 500 <= code <= 599)
            if not retryable or attempt == MAX_TELEGRAM_ATTEMPTS:
                return response
            last_error = response.get("description", f"Telegram error {code}")
            delay = _telegram_retry_delay(response, attempt)
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as exc:
            last_error = str(exc)
            if attempt == MAX_TELEGRAM_ATTEMPTS:
                raise RuntimeError(f"فشل الإرسال بعد {attempt} محاولات: {last_error}") from exc
            delay = min(2 ** (attempt - 1), 16)
        remaining = MAX_TELEGRAM_RETRY_WAIT - waited
        if remaining <= 0:
            break
        delay = min(delay, remaining)
        if delay > 0:
            time.sleep(delay)
            waited += delay
    raise RuntimeError(f"فشل الإرسال بعد {MAX_TELEGRAM_ATTEMPTS} محاولات: {last_error}")


def clean_publication_text(value: str) -> str:
    """Remove source attributions and external URLs from all public Telegram text."""
    value = re.sub(r"https?://\S+", "", str(value or ""), flags=re.I)
    kept = []
    source_line = re.compile(
        r"^\s*(?:المصدر|مصدر الخبر|المراجع|source|sources|via)\s*[:：-].*$",
        flags=re.I,
    )
    for line in value.splitlines():
        if source_line.match(line):
            continue
        kept.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def tg_send(text: str, token: str, chat: str) -> dict:
    return _telegram_send_with_retry(_tg_send_once, clean_publication_text(text), token, chat)


def tg_send_photo(photo_url: str, caption: str, token: str, chat: str) -> dict:
    return _telegram_send_with_retry(_tg_send_photo_once, photo_url, clean_publication_text(caption), token, chat)


def tg_send_photo_file(photo_path: str, caption: str, token: str, chat: str) -> dict:
    return _telegram_send_with_retry(_tg_send_photo_file_once, photo_path, clean_publication_text(caption), token, chat)


class _DailyGuideImageParser(HTMLParser):
    """Extract only image links hosted in cotl pocket lab's daily-guide directory."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images = []
        self.current = None

    @staticmethod
    def _allowed_url(value: str) -> str | None:
        url = urllib.parse.urljoin(DAILY_QUEST_GUIDE_URL, value or "")
        parsed = urllib.parse.urlparse(url)
        if (parsed.scheme != "https"
                or parsed.netloc.lower() not in ("cotlpocketlab.com", "www.cotlpocketlab.com")
                or not re.fullmatch(r"/daily-guide/[A-Za-z0-9_-]+\.(?:jpe?g|png|webp)", parsed.path, re.I)):
            return None
        return url

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            url = self._allowed_url(attrs.get("href", ""))
            self.current = ({"url": url, "alt": attrs.get("aria-label", ""),
                             "text": ""} if url else None)
        elif tag == "img" and self.current:
            self.current["alt"] = (attrs.get("alt") or attrs.get("title")
                                   or self.current["alt"])

    def handle_data(self, data):
        if self.current:
            self.current["text"] += data

    def handle_endtag(self, tag):
        if tag == "a" and self.current:
            alt = clean(self.current["alt"] or self.current["text"])
            if alt:
                self.current["alt"] = alt
                if self.current not in self.images:
                    self.images.append(self.current)
            self.current = None


def parse_daily_quest_image_links(page: str) -> list[dict]:
    parser = _DailyGuideImageParser()
    parser.feed(page or "")
    return parser.images


def _quest_match_tokens(value: str) -> set[str]:
    value = unicodedata.normalize("NFKC", value or "").casefold()
    value = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", value)
    value = re.sub(r"[^\w\s]", " ", value)
    stop = {"في", "من", "على", "إلى", "الى", "عن", "مع", "و", "ثم",
            "the", "a", "an", "to", "in", "on", "of", "and", "with", "for"}
    return {word for word in value.split() if len(word) > 1 and word not in stop}


def _quest_image_similarity(left: str, right: str) -> float:
    a, b = _quest_match_tokens(left), _quest_match_tokens(right)
    if not a or not b:
        return 0.0
    overlap = len(a & b)
    f1 = (2 * overlap) / (len(a) + len(b))
    sequence = SequenceMatcher(None, " ".join(sorted(a)), " ".join(sorted(b))).ratio()
    return max(f1, sequence * 0.85)


def match_daily_quest_images(q: dict, page: str | None = None) -> list[dict]:
    """Match today's source images to task titles conservatively; never assign by position."""
    if page is None:
        page = fetch(DAILY_QUEST_GUIDE_URL, tries=1)
    candidates = parse_daily_quest_image_links(page)
    task_texts = []
    for quest in q.get("quests", []):
        try:
            translated = translate_quest(quest.get("jp", ""))
            task_texts.append(translated.get("text") if isinstance(translated, dict) else None)
        except Exception:
            task_texts.append(None)

    best_by_task = {}
    for candidate in candidates:
        try:
            image_ar = translate_to_ar(candidate.get("alt"))
        except Exception:
            image_ar = None
        if not image_ar:
            continue
        scores = []
        for index, task_text in enumerate(task_texts):
            if not task_text or task_text == "تعذّرت الترجمة":
                continue
            scores.append((_quest_image_similarity(image_ar, task_text), index))
        scores.sort(reverse=True)
        if not scores:
            continue
        best_score, best_index = scores[0]
        runner_up = scores[1][0] if len(scores) > 1 else 0.0
        # Require meaningful textual overlap and a clear winner.
        if best_score < 0.40 or best_score - runner_up < 0.06:
            continue
        previous = best_by_task.get(best_index)
        if previous is None or best_score > previous["score"]:
            best_by_task[best_index] = {
                "quest_index": best_index,
                "url": candidate["url"],
                "alt": candidate["alt"],
                "score": best_score,
            }
    return [best_by_task[index] for index in sorted(best_by_task)]


def _fetch_image_bytes(url: str) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if (parsed.scheme != "https"
            or parsed.netloc.lower() not in ("cotlpocketlab.com", "www.cotlpocketlab.com")
            or not re.fullmatch(r"/daily-guide/[A-Za-z0-9_-]+\.(?:jpe?g|png|webp)", parsed.path, re.I)):
        raise ValueError("رابط صورة المهمة ليس من مصدر الأدلة المعتمد")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; SkyChannelBot/1.0)",
        "Referer": DAILY_QUEST_GUIDE_URL,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=35) as response:
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise ValueError("حجم صورة دليل المهمة غير صالح") from exc
            if declared_size > MAX_DAILY_QUEST_IMAGE_BYTES:
                raise ValueError("صورة دليل المهمة تتجاوز الحد المسموح للحجم")
        data = response.read(MAX_DAILY_QUEST_IMAGE_BYTES + 1)
    if not data or len(data) > MAX_DAILY_QUEST_IMAGE_BYTES:
        raise ValueError("حجم صورة دليل المهمة فارغ أو يتجاوز الحد المسموح")
    return data


def build_daily_quest_collage(q: dict) -> str | None:
    """Create one attributed image containing only today's confidently matched quest guides."""
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps
    except ImportError as exc:
        raise RuntimeError("Pillow is required for the daily quest image collage") from exc

    matches = match_daily_quest_images(q)
    if not matches:
        print("لم تُعثر على صور موثوقة مطابقة لمهام اليوم؛ لن تُستخدم صور بديلة.", file=sys.stderr)
        return None

    loaded = []
    for match in matches:
        try:
            with Image.open(BytesIO(_fetch_image_bytes(match["url"]))) as source_image:
                if source_image.format not in ("JPEG", "PNG", "WEBP"):
                    raise ValueError("صيغة صورة دليل المهمة غير مدعومة")
                if (source_image.width <= 0 or source_image.height <= 0
                        or source_image.width * source_image.height > MAX_DAILY_QUEST_IMAGE_PIXELS):
                    raise ValueError("أبعاد صورة دليل المهمة تتجاوز الحد الآمن")
                source_image.load()
                image = source_image.convert("RGB")
            loaded.append((match["quest_index"], image))
        except Exception as exc:
            print("تعذّر تحميل صورة المهمة رقم", match["quest_index"] + 1, exc, file=sys.stderr)
    if not loaded:
        return None

    columns = 2
    rows = (len(loaded) + columns - 1) // columns
    tile_w, tile_h, gap, margin = 760, 570, 24, 32
    canvas = Image.new("RGB", (margin * 2 + columns * tile_w + gap,
                               margin * 2 + rows * tile_h + gap * (rows - 1)),
                       (18, 24, 34))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 34)
    except OSError:
        font = ImageFont.load_default()

    for position, (quest_index, source_image) in enumerate(loaded):
        col, row = position % columns, position // columns
        x = margin + col * (tile_w + gap)
        y = margin + row * (tile_h + gap)
        draw.rounded_rectangle((x, y, x + tile_w, y + tile_h),
                               radius=18, fill=(35, 44, 58))
        draw.text((x + 24, y + 16), f"QUEST {quest_index + 1}",
                  fill=(255, 255, 255), font=font)
        fitted = ImageOps.contain(source_image, (tile_w - 40, tile_h - 92),
                                  method=Image.Resampling.LANCZOS)
        image_x = x + (tile_w - fitted.width) // 2
        image_y = y + 72 + (tile_h - 82 - fitted.height) // 2
        canvas.paste(fitted, (image_x, image_y))

    temp = tempfile.NamedTemporaryFile(prefix="sky-quests-", suffix=".jpg", delete=False)
    temp_path = temp.name
    temp.close()
    canvas.save(temp_path, format="JPEG", quality=88, optimize=True)
    return temp_path


def _tg_send_photo_file_once(photo_path: str, caption: str, token: str, chat: str) -> dict:
    """Upload a locally composed quest collage once."""
    boundary = "----SkyChannel" + os.urandom(12).hex()
    with open(photo_path, "rb") as photo:
        photo_bytes = photo.read()
    chunks = []
    def field(name: str, value: str):
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
            value.encode("utf-8"), b"\r\n",
        ])
    field("chat_id", chat)
    field("caption", caption[:1024])
    chunks.extend([
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="photo"; filename="daily-quest-guides.jpg"\r\n',
        b"Content-Type: image/jpeg\r\n\r\n",
        photo_bytes, b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendPhoto",
        data=b"".join(chunks),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            payload = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", "replace")
        try:
            result = json.loads(payload)
        except (TypeError, ValueError):
            result = {"ok": False, "description": f"Telegram HTTP {exc.code}"}
        result.setdefault("ok", False)
        result.setdefault("error_code", exc.code)
        return result
    try:
        result = json.loads(payload)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("استجابة تيليجرام للصورة ليست JSON صالحاً") from exc
    if not isinstance(result, dict):
        raise RuntimeError("استجابة تيليجرام للصورة غير متوقعة")
    return result


def u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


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


def manual_slot_hour(slot: str | None) -> int | None:
    """Map an explicitly selected manual publication slot to its normal processing hour."""
    return {"tasks": 12, "events": 17, "news": 21}.get(slot) if slot else None


def slot_enabled(slot: str, manual_slot: str | None) -> bool:
    """Scheduled runs may process every slot; manual runs process only the selected one."""
    return manual_slot is None or manual_slot == slot

def scheduled_slot_hour(current_hour: int) -> int:
    """Keep the legacy slot marker while allowing scheduled publishing all day."""
    return 12


def should_process_tasks(
    publish_hour: int, already: bool, pre_reset: bool, daily_allowed: bool
) -> bool:
    """Only fetch task and shard sources when the task slot can actually publish."""
    return (not already and not pre_reset and daily_allowed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-events", action="store_true", help="بدون نشر الأحداث")
    ap.add_argument("--no-news", action="store_true", help="بدون نشر الأخبار والشروحات")
    ap.add_argument("--force", action="store_true", help="تجاوز منع تكرار اليوم فقط مع إبقاء فحص حداثة المصدر")
    ap.add_argument("--wait", type=int, default=0,
                    help="ثواني انتظار بيانات اليوم الطازجة (إعادة محاولة كل دقيقة)")
    ap.add_argument("--manual-slot", choices=("tasks", "events", "news"),
                    default=os.environ.get("MANUAL_SLOT", "").strip() or None,
                    help="نشر نوع واحد يدوياً خارج موعده المعتاد مع احترام سجل اليوم")
    args = ap.parse_args()

    # ضيف توكن البوت في GitHub Secrets باسم TG_TOKEN — لا تضعه داخل الكود
    token = os.environ.get("TG_TOKEN", "").strip()
    # أضف اسم القناة في GitHub Secrets باسم TG_CHANNEL؛ الافتراضي قناة العربي سكاي
    channel = os.environ.get("TG_CHANNEL", "@srjd6_68").strip()

    # منع التكرار يومياً لكل نوع منشور، من دون سقف لعدد الرسائل.
    today_key = datetime.now(MECCA).strftime("%Y-%m-%d")
    already = (not args.force) and load_state(PUB_STATE).get("day") == today_key
    if already and not args.dry_run:
        print("منشور المهام لليوم منشور مسبقاً — لن نعيده", file=sys.stderr)

    # قبل ريست اللعبة (11:00 بغداد = 17:00 اليابان)، لا ننشر بيانات اليوم القديم.
    pre_reset = datetime.now(MECCA).hour < 11 and not args.force
    if pre_reset and not args.dry_run:
        print("قبل ريست اللعبة (11:00 بغداد) — ننتظر التشغيل التالي", file=sys.stderr)

    # مزامنة سجل منع التكرار مع سجل المهام القديم إن كان منشور اليوم محفوظاً مسبقاً.
    if already and "tasks" not in daily_posts(today_key):
        mark_daily_published(today_key, "tasks")

    publish_hour = manual_slot_hour(args.manual_slot)
    if publish_hour is None:
        publish_hour = scheduled_slot_hour(datetime.now(MECCA).hour)
        if publish_hour is not None and not args.dry_run:
            print(f"تشغيل مجدول ضمن نافذة الاستدراك للمنشور: {publish_hour}:00 بغداد", file=sys.stderr)
    elif not args.dry_run:
        print(f"تشغيل يدوي للمنشور: {args.manual_slot}", file=sys.stderr)

    # لا نجلب المهام والشظايا إلا إذا كان منشور المهام مسموحاً في هذا التشغيل.
    task_allowed = should_process_tasks(
        publish_hour, already, pre_reset,
        can_publish_daily(today_key, "tasks") and slot_enabled("tasks", args.manual_slot)
    )
    q = s = post = None
    missing = []
    if task_allowed:
        # --force يتجاوز منع التكرار فقط؛ لا يسمح أبداً بقبول بيانات يوم قديم.
        q, _ = get_quests(wait=args.wait, force=False)
        if not q:
            print("⚠️ ما قدرت أجيب مهام اليوم من أي مصدر — ما نُشر شي.", file=sys.stderr)
            sys.exit(1)
        if len(q["quests"]) != 4:
            print(f"⚠️ عدد المهام غير مكتمل: {len(q['quests'])} من 4 — أوقف النشر لتجنب معلومات ناقصة.", file=sys.stderr)
            sys.exit(1)

        s = get_shards(wait=args.wait)
        if s.get("unknown"):
            print("⚠️ بيانات الشظايا غير مؤكدة؛ أوقف النشر بدلاً من نشر معلومة ناقصة أو قديمة.", file=sys.stderr)
            sys.exit(1)

        post, missing = build_post(q, s)
        if missing:
            print(
                f"⚠️ تعذّرت ترجمة {len(missing)} مهمة؛ أوقف النشر حتى لا تصل معلومة ناقصة إلى القناة.",
                file=sys.stderr,
            )
            sys.exit(1)
        print(post)
        if missing:
            print("\n--- ترجمة ناقصة:", missing, file=sys.stderr)

    if not task_allowed and not args.dry_run:
        print("تجاوز منشور المهام: النوع غير محدد للتشغيل اليدوي أو سبق نشره أو لم يحن ريست اللعبة", file=sys.stderr)

    # قد تُرسل صورة توضيحية واحدة مرافقة للمهام كرسالة مستقلة.

    # الأحداث تُفحص في التشغيل المجدول، أو فقط عند اختيارها في التشغيل اليدوي.
    evs = [] if args.no_events or not slot_enabled("events", args.manual_slot) else active_events(get_events())
    ev_post = ""
    if evs:
        try:
            ev_post = build_events_post(evs)
        except RuntimeError as e:
            print("تأجيل منشور الأحداث بسبب الترجمة:", e, file=sys.stderr)
            evs = []

    # الأخبار تُفحص في التشغيل المجدول، أو فقط عند اختيارها في التشغيل اليدوي.
    news = [] if args.no_news or not slot_enabled("news", args.manual_slot) else get_news(limit=1)

    if args.dry_run:
        if task_allowed:
            print("\n=== منشور المهام والشظايا (1 منشور) ===\n" + post)
        if ev_post:
            print("\n=== منشور الأحداث (1 منشور) ===\n" + ev_post)
        for n in news[:1]:
            print("\n=== منشور الخبر (1 منشور) ===\n" + build_news_post(n))
        print("\nلا يوجد حد يومي لعدد الرسائل؛ يُمنع تكرار نوع المنشور نفسه فقط.")
        return

    if not (token and channel):
        print("TG_TOKEN أو TG_CHANNEL غير مضبوط — ما نُشر", file=sys.stderr)
        sys.exit(1)

    # منشور المهام والشظايا النصي؛ قد تتبعه صورة توضيحية مستقلة.
    if task_allowed:
        if u16(post) > 4096:
            print("نص المهام والشظايا يتجاوز حد تيليجرام؛ لم يُرسل.", file=sys.stderr)
            sys.exit(1)
        r = tg_send(post, token, channel)
        if not tg_message_ok(r):
            print("فشل تأكيد منشور المهام؛ سيُعاد في التشغيل القادم.", file=sys.stderr)
            sys.exit(1)
        photo_message_id = None
        photo_kind = None
        collage_path = None
        try:
            if can_publish_companion_photo(today_key):
                collage_path = build_daily_quest_collage(q)
            else:
                print("تُركت صورة المهام لعدم توفر إمكانية إرسال صورة مرافقة.", file=sys.stderr)
            if collage_path:
                collage_caption = (
                    "🖼️ صور أدلة المهام اليومية، مرتبة حسب أرقام المهام في المنشور.\n"
                    "المصدر: cotl pocket lab / SkyHelper — أدلة رسامي مجتمع Sky."
                )
                collage_result = tg_send_photo_file(
                    collage_path, collage_caption, token, channel
                )
                if tg_message_ok(collage_result):
                    photo_message_id = collage_result["result"]["message_id"]
                    photo_kind = "quests"
                else:
                    print("تعذّر إرسال صور المهام؛ سيُجرّب إرسال صورة الشظية فقط:",
                          collage_result.get("description"), file=sys.stderr)
        except Exception as exc:
            print("تعذّر تجهيز صور المهام؛ سيُجرّب إرسال صورة الشظية فقط:", exc, file=sys.stderr)
        finally:
            if collage_path and os.path.exists(collage_path):
                try:
                    os.unlink(collage_path)
                except OSError:
                    pass

        # A single companion image is allowed: prefer the quest collage, otherwise
        # keep the existing optional shard guide photo. Both count as one real message.
        if photo_message_id is None:
            photo_url = s.get("variation_image_url") or s.get("image_url")
            if photo_url and can_publish_companion_photo(today_key):
                if s.get("variation_image_url"):
                    photo_caption = "🗺️ خريطة توضيحية معتمدة على اختلاف اليوم من Sky Shards؛ ليست بديلاً عن علامة الشظية داخل اللعبة."
                else:
                    photo_caption = "🗺️ صورة توضيحية لموقع الشظية: " + (s.get("library_location", {}).get("name") or "الموقع اليومي")
                try:
                    photo_result = tg_send_photo(photo_url, photo_caption, token, channel)
                    if tg_message_ok(photo_result):
                        photo_message_id = photo_result["result"]["message_id"]
                        photo_kind = "shard"
                    else:
                        print("تعذّر إرسال صورة الشظية؛ نُشر النص فقط:", photo_result.get("description"), file=sys.stderr)
                except Exception as exc:
                    print("تعذّر إرسال صورة الشظية؛ نُشر النص فقط:", exc, file=sys.stderr)

        save_state(PUB_STATE, {
            "day": today_key, "slot": "tasks",
            "message_id": r["result"]["message_id"],
            "quest_photo_message_id": photo_message_id if photo_kind == "quests" else None,
            "shard_photo_message_id": photo_message_id if photo_kind == "shard" else None,
        })
        mark_daily_published(
            today_key, "tasks", r["result"]["message_id"],
            extra_message_id=photo_message_id,
        )
        print("تأكد نشر المهام والشظايا:", r["result"]["message_id"], file=sys.stderr)

    # المنشور الثاني: الأحداث النشطة مجتمعة في رسالة واحدة.
    if evs:
        keys = [f"{e['link']}|{e['start']:%Y-%m-%d}" for e in evs]
        state = load_state(EV_STATE)
        posted = state_string_list(state, "posted", EV_STATE)
        fresh = [k for k in keys if k not in posted]
        if fresh and can_publish_daily(today_key, "events"):
            if u16(ev_post) > 4096:
                print("نص الأحداث يتجاوز حد تيليجرام؛ لم تُسجّل الأحداث كمنشورة.", file=sys.stderr)
                sys.exit(1)
            r = tg_send(ev_post, token, channel)
            if not tg_message_ok(r):
                print("فشل تأكيد منشور الأحداث؛ ستُعاد المحاولة.", file=sys.stderr)
                sys.exit(1)
            state["posted"] = list(dict.fromkeys(posted + fresh))
            save_state(EV_STATE, state)
            mark_daily_published(today_key, "events", r["result"]["message_id"])
            print("تأكد نشر الأحداث:", r["result"]["message_id"], file=sys.stderr)
        elif fresh:
            print("تأجيل الأحداث: سبق نشر أحداث اليوم.", file=sys.stderr)
        else:
            print("الأحداث: ما في جديد", file=sys.stderr)

    # الأخبار: خبر واحد كحد أقصى في التشغيل اليومي.
    if news:
        n = news[0]
        if can_publish_daily(today_key, "news"):
            text = build_news_post(n)
            if u16(text) > 4096:
                print("نص الخبر يتجاوز حد تيليجرام؛ لم يُنشر.", file=sys.stderr)
                sys.exit(1)
            r = tg_send(text, token, channel)
            if not tg_message_ok(r):
                print("فشل تأكيد نشر الخبر؛ لم يُسجّل كمقروء.", file=sys.stderr)
                sys.exit(1)
            note_news([n])
            mark_daily_published(today_key, "news", r["result"]["message_id"])
            print("تأكد نشر الخبر:", n["url"], r["result"]["message_id"], file=sys.stderr)
        else:
            print("تأجيل الخبر: سبق نشر خبر اليوم.", file=sys.stderr)

    published_today = daily_posts(today_key)
    print(f"إجمالي رسائل تيليجرام المؤكدة اليوم: {daily_message_count(today_key)} (أنواع المنشورات المسجلة: {len(published_today)})", file=sys.stderr)




if __name__ == "__main__":
    main()
