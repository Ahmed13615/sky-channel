"""Pure validation and deduplication helpers for Sky news candidates.

No network access, persistent state writes, or Telegram operations happen here.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


TRACKING_KEYS = {
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src",
}
TRACKING_PREFIXES = ("utm_",)
ALLOWED_NEWS_HOSTS = {
    "9-bit.jp",
    "www.9-bit.jp",
    "steamcommunity.com",
    "www.steamcommunity.com",
    "thatskygame.com",
    "www.thatskygame.com",
    "thatgamecompany.helpshift.com",
}
FUZZY_NEWS_WINDOW = timedelta(hours=36)
FUZZY_TITLE_MIN_LENGTH = 28
FUZZY_TITLE_MIN_TOKENS = 4
FUZZY_TITLE_SIMILARITY = 0.93


def canonical_news_url(value: object) -> str | None:
    """Normalize a trusted HTTPS article URL and remove common tracking data."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlsplit(value.strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() != "https" or host not in ALLOWED_NEWS_HOSTS:
        return None
    if host.startswith("www."):
        host = host[4:]
    if parsed.username or parsed.password or port not in (None, 443):
        return None
    if not parsed.path.startswith("/") or "\\" in parsed.path:
        return None

    kept_query = []
    for key, item in parse_qsl(parsed.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered in TRACKING_KEYS or lowered.startswith(TRACKING_PREFIXES):
            continue
        kept_query.append((key, item))
    kept_query.sort()
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"
    return urlunsplit(("https", host, path, urlencode(kept_query, doseq=True), ""))


def parse_news_timestamp(value: object) -> datetime | None:
    """Return an aware UTC timestamp; reject missing or malformed dates."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def normalize_sitemap_timestamp(value: object) -> str | None:
    """Normalize sitemap lastmod values; date-only values are UTC calendar dates."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def normalize_news_title(value: object) -> str:
    """Normalize Unicode, case, punctuation and spacing for title comparison."""
    if not isinstance(value, str):
        return ""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char for char in normalized if char.isalnum())


def _news_titles_match(left: str, right: str) -> bool:
    """Conservative fuzzy comparison; short or generic headlines never match."""
    a = normalize_news_title(left)
    b = normalize_news_title(right)
    if a == b and len(a) >= FUZZY_TITLE_MIN_LENGTH:
        return True
    if min(len(a), len(b)) < FUZZY_TITLE_MIN_LENGTH:
        return False

    tokens_a = set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", left).casefold()))
    tokens_b = set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", right).casefold()))
    if min(len(tokens_a), len(tokens_b)) < FUZZY_TITLE_MIN_TOKENS:
        return False

    similarity = SequenceMatcher(None, a, b, autojunk=False).ratio()
    if similarity < FUZZY_TITLE_SIMILARITY:
        return False
    overlap = len(tokens_a & tokens_b) / max(1, len(tokens_a | tokens_b))
    return overlap >= 0.72


def _deduplicate_similar_titles(items: list[dict]) -> list[dict]:
    """Keep the newest near-identical headline inside a short publication window."""
    ordered = sorted(
        items,
        key=lambda item: (
            parse_news_timestamp(item["ts"]),
            item["url"],
            normalize_news_title(item.get("title", "")),
        ),
        reverse=True,
    )
    kept: list[dict] = []
    for candidate in ordered:
        candidate_time = parse_news_timestamp(candidate["ts"])
        duplicate = False
        for existing in kept:
            existing_time = parse_news_timestamp(existing["ts"])
            if candidate_time is None or existing_time is None:
                continue
            if existing_time - candidate_time > FUZZY_NEWS_WINDOW:
                # kept is newest-first; older entries cannot match this candidate.
                break
            if _news_titles_match(candidate.get("title", ""), existing.get("title", "")):
                duplicate = True
                break
        if not duplicate:
            kept.append(candidate)
    return kept


def filter_news_items(
    items: list[dict],
    known_urls: set[str] | None = None,
    now: datetime | None = None,
    max_age: timedelta = timedelta(days=21),
    future_tolerance: timedelta = timedelta(hours=24),
) -> list[dict]:
    """Keep valid, recent, nonduplicate articles in deterministic source order."""
    if not isinstance(items, list):
        return []
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = current.astimezone(timezone.utc)
    cutoff = current - max_age
    future_limit = current + future_tolerance
    known = set()
    for url in known_urls or set():
        canonical = canonical_news_url(url)
        if canonical:
            known.add(canonical)

    selected: dict[str, dict] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        canonical = canonical_news_url(item.get("url"))
        timestamp = parse_news_timestamp(item.get("ts"))
        if not isinstance(title, str) or not title.strip() or not canonical or timestamp is None:
            continue
        if timestamp < cutoff or timestamp > future_limit or canonical in known:
            continue
        candidate = dict(item)
        candidate["url"] = canonical
        candidate["ts"] = timestamp.isoformat()
        current_item = selected.get(canonical)
        if current_item is None or timestamp > parse_news_timestamp(current_item["ts"]):
            selected[canonical] = candidate

    # URL duplicates are collapsed first; fuzzy matching then catches the same
    # story republished under a different trusted URL.
    by_url = sorted(
        selected.values(),
        key=lambda item: (parse_news_timestamp(item["ts"]), item["url"]),
        reverse=True,
    )
    return _deduplicate_similar_titles(by_url)
