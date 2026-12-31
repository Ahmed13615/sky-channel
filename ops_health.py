#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline integrity checks for Sky bot data and publication state.

This module never contacts Telegram or external sources and never modifies files.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse


KNOWN_SLOTS = {"tasks", "events", "news"}
ALLOWED_IMAGE_HOSTS = {"9-bit.jp", "www.9-bit.jp"}


def _read_json(path: Path, errors: list[str]):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"ملف مطلوب غير موجود: {path}")
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        errors.append(f"تعذرت قراءة JSON في {path}: {exc}")
    return None


def _unique_strings(value, label: str, errors: list[str]) -> bool:
    if not isinstance(value, list) or any(not isinstance(x, str) or not x for x in value):
        errors.append(f"{label}: يجب أن تكون قائمة نصوص غير فارغة")
        return False
    if len(value) != len(set(value)):
        errors.append(f"{label}: توجد عناصر مكررة")
        return False
    return True


def validate_daily_state(data, errors: list[str], warnings: list[str]) -> None:
    if not isinstance(data, dict):
        errors.append("daily_posts.json: الجذر يجب أن يكون كائناً")
        return
    day = data.get("day")
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        errors.append("daily_posts.json: قيمة day غير صالحة")
    published = data.get("published", [])
    if _unique_strings(published, "daily_posts.json published", errors):
        unknown = set(published) - KNOWN_SLOTS
        if unknown:
            errors.append(f"daily_posts.json: أنواع نشر غير معروفة: {sorted(unknown)}")
    ids = data.get("message_ids", {})
    if not isinstance(ids, dict) or any(
        key not in KNOWN_SLOTS or not isinstance(value, str) or not value
        for key, value in ids.items()
    ):
        errors.append("daily_posts.json: message_ids غير صالح")
    extra = data.get("extra_message_ids", [])
    if _unique_strings(extra, "daily_posts.json extra_message_ids", errors):
        pass
    expected = len(published) + len(extra) if isinstance(published, list) and isinstance(extra, list) else None
    count = data.get("message_count", expected)
    if type(count) is not int or count < 0 or count > 3:
        errors.append("daily_posts.json: message_count يجب أن يكون بين 0 و3")
    elif expected is not None and count != expected:
        warnings.append(
            f"daily_posts.json: message_count={count} بينما السجلات الظاهرة تعدّ {expected}; راجع التوافق يدوياً"
        )
    if isinstance(published, list) and len(published) > 3:
        errors.append("daily_posts.json: تجاوز حد أنواع المنشورات اليومية")


def validate_news_state(data, errors: list[str]) -> None:
    if not isinstance(data, dict):
        errors.append("news.json: الجذر يجب أن يكون كائناً")
        return
    if "seen" in data:
        _unique_strings(data["seen"], "news.json seen", errors)
    if "items" in data:
        items = data["items"]
        if not isinstance(items, list):
            errors.append("news.json: items يجب أن تكون قائمة")
        else:
            for index, item in enumerate(items):
                if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                    errors.append(f"news.json: العنصر {index} لا يحتوي URL نصياً")
                    break


def validate_events_state(data, errors: list[str]) -> None:
    if not isinstance(data, dict):
        errors.append("events.json: الجذر يجب أن يكون كائناً")
        return
    if "posted" in data:
        _unique_strings(data["posted"], "events.json posted", errors)


def validate_published_state(data, errors: list[str]) -> None:
    if not isinstance(data, dict):
        errors.append("published.json: الجذر يجب أن يكون كائناً")
        return
    if data:
        if not isinstance(data.get("day"), str):
            errors.append("published.json: day مفقود أو غير صالح")
        if data.get("slot") not in KNOWN_SLOTS:
            errors.append("published.json: slot غير معروف")
        message_id = data.get("message_id")
        if not isinstance(message_id, (int, str)) or not str(message_id):
            errors.append("published.json: message_id غير صالح")
        for key in ("quest_photo_message_id", "shard_photo_message_id"):
            value = data.get(key)
            if value is not None and (not isinstance(value, (int, str)) or not str(value)):
                errors.append(f"published.json: {key} غير صالح")


def validate_shard_library(data, errors: list[str], warnings: list[str]) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("locations"), list):
        errors.append("shard_locations.json: locations يجب أن تكون قائمة")
        return
    ids = []
    for index, item in enumerate(data["locations"]):
        label = f"shard_locations.json locations[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{label}: العنصر ليس كائناً")
            continue
        ident = item.get("id")
        if not isinstance(ident, str) or not ident:
            errors.append(f"{label}: id مفقود")
        else:
            ids.append(ident)
        if item.get("kind") not in {"red", "black"}:
            errors.append(f"{label}: kind يجب أن يكون red أو black")
        if not isinstance(item.get("match"), list) or not item.get("match") or any(
            not isinstance(x, str) or not x for x in item.get("match", [])
        ):
            errors.append(f"{label}: match يجب أن يحتوي نصوصاً")
        if not isinstance(item.get("route"), list) or not item.get("route") or any(
            not isinstance(x, str) or not x.strip() for x in item.get("route", [])
        ):
            errors.append(f"{label}: route يجب أن يحتوي إرشادات نصية")
        image_page = item.get("image_page", "")
        if image_page:
            parsed = urlparse(image_page)
            if parsed.scheme != "https" or parsed.hostname not in ALLOWED_IMAGE_HOSTS:
                errors.append(f"{label}: image_page خارج نطاق 9-bit الآمن")
    if len(ids) != len(set(ids)):
        errors.append("shard_locations.json: توجد معرّفات مواقع مكررة")
    if not data["locations"]:
        warnings.append("shard_locations.json: لا توجد مواقع معرفة")


def audit(root: Path) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    state_dir = root / "state"
    data_dir = root / "data"

    daily = _read_json(state_dir / "daily_posts.json", errors)
    news = _read_json(state_dir / "news.json", errors)
    events = _read_json(state_dir / "events.json", errors)
    published = _read_json(state_dir / "published.json", errors)
    shards = _read_json(data_dir / "shard_locations.json", errors)

    if daily is not None:
        validate_daily_state(daily, errors, warnings)
    if news is not None:
        validate_news_state(news, errors)
    if events is not None:
        validate_events_state(events, errors)
    if published is not None:
        validate_published_state(published, errors)
    if shards is not None:
        validate_shard_library(shards, errors, warnings)

    return {"ok": not errors, "errors": errors, "warnings": warnings}


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline integrity audit; no publishing or network calls.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    result = audit(args.root)
    print(f"فحص المستودع: {'سليم' if result['ok'] else 'يحتاج إصلاحاً'}")
    print(f"الأخطاء: {len(result['errors'])} | التحذيرات: {len(result['warnings'])}")
    for issue in result["errors"]:
        print(f"ERROR: {issue}")
    for issue in result["warnings"]:
        print(f"WARNING: {issue}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
