"""Validation for live Sky game data before it reaches post builders.

Pure functions only: no network, clocks, filesystem writes, or Telegram calls.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse


def _trusted_9bit_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlparse(value)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "9-bit.jp"
            and parsed.port in (None, 443)
            and not parsed.username
            and not parsed.password
        )
    except ValueError:
        return False


def validate_quests(data: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["بيانات المهام ليست كائناً"]
    start, end = data.get("start"), data.get("end")
    if not isinstance(start, str) or not start.strip():
        errors.append("وقت بدء المهام مفقود")
    if not isinstance(end, str) or not end.strip():
        errors.append("وقت انتهاء المهام مفقود")
    quests = data.get("quests")
    if not isinstance(quests, list):
        errors.append("قائمة المهام ليست قائمة")
        return errors
    if len(quests) != 4:
        errors.append(f"عدد المهام غير مكتمل: {len(quests)} من 4")
    ids: list[str] = []
    for index, quest in enumerate(quests):
        if not isinstance(quest, dict):
            errors.append(f"المهمة {index + 1} ليست كائناً")
            continue
        ident, title = quest.get("id"), quest.get("jp")
        if not isinstance(ident, str) or not re.fullmatch(r"\d+", ident):
            errors.append(f"معرّف المهمة {index + 1} غير صالح")
        else:
            ids.append(ident)
        if not isinstance(title, str) or not title.strip():
            errors.append(f"عنوان المهمة {index + 1} فارغ")
    if len(ids) != len(set(ids)):
        errors.append("توجد معرّفات مهام مكررة")
    return errors


def validate_events(events: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(events, list):
        return ["قائمة الأحداث ليست قائمة"]
    seen: set[tuple[str, datetime, datetime]] = set()
    for index, event in enumerate(events):
        label = f"الحدث {index + 1}"
        if not isinstance(event, dict):
            errors.append(f"{label} ليس كائناً")
            continue
        if not isinstance(event.get("title_jp"), str) or not event["title_jp"].strip():
            errors.append(f"{label}: الاسم مفقود")
        link = event.get("link")
        if not _trusted_9bit_url(link):
            errors.append(f"{label}: رابط المصدر غير موثوق")
        start, end = event.get("start"), event.get("end")
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            errors.append(f"{label}: التاريخان غير صالحين")
        elif start.tzinfo is None or end.tzinfo is None:
            errors.append(f"{label}: يجب أن يتضمّن التاريخان المنطقة الزمنية")
        elif end < start:
            errors.append(f"{label}: تاريخ النهاية يسبق البداية")
        elif isinstance(link, str):
            # The same guide URL can legitimately represent recurring dates.
            # Only an identical occurrence is a duplicate.
            identity = (link, start, end)
            if identity in seen:
                errors.append(f"{label}: تكرار الحدث بالتواريخ نفسها")
            else:
                seen.add(identity)
    return errors


def validate_shard(shard: object) -> list[str]:
    if not isinstance(shard, dict):
        return ["بيانات الشظية ليست كائناً"]
    if shard.get("found") is not True:
        return ["لم يتم تأكيد بيانات الشظية من المصدر"]
    if type(shard.get("none")) is not bool:
        return ["حالة وجود الشظية غير صالحة"]
    if shard["none"]:
        return []
    errors: list[str] = []
    place = shard.get("place_jp")
    if not isinstance(place, str) or not place.strip():
        errors.append("موقع الشظية مفقود")
    kind = shard.get("kind_jp")
    if kind not in ("赤", "黒"):
        errors.append("نوع الشظية غير معروف")
    times = shard.get("times_jp")
    if not isinstance(times, list) or any(not isinstance(x, str) or not x.strip() for x in times):
        errors.append("مواعيد الشظية غير صالحة")
    elif not times:
        errors.append("مواعيد الشظية فارغة رغم تأكيد وجودها")
    return errors
