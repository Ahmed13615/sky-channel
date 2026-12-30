"""Community Sky Shards schedule port.

The schedule is a community prediction, not an official game feed. Daily overrides
are fetched from the Sky Shards project's public remote-config service.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

REMOTE_CONFIG_URL = "https://sky-shardfig.plutoy.top/minified.json"
LA = ZoneInfo("America/Los_Angeles")
JST = ZoneInfo("Asia/Tokyo")

REALMS = ("prairie", "forest", "valley", "wasteland", "vault")
REALM_AR = {
    "prairie": "مرج ضوء النهار",
    "forest": "الغابة المخفية",
    "valley": "وادي النصر",
    "wasteland": "الأرض القاحلة",
    "vault": "ضوء المعرفة",
}
REALM_JP = {
    "prairie": "草原", "forest": "雨林", "valley": "峡谷",
    "wasteland": "捨て地", "vault": "書庫",
}
MAPS = {
    "prairie.butterfly": ("موطن الفراشات", 3),
    "prairie.village": ("جزر القرية", 3),
    "prairie.cave": ("الكهف", 1),
    "prairie.bird": ("عش الطيور", 2),
    "prairie.island": ("جزر الملاذ", 3),
    "forest.brook": ("النهر", 2),
    "forest.boneyard": ("مقبرة الغابة", 1),
    "forest.end": ("حديقة الغابة", 2),
    "forest.tree": ("بيت الشجرة", 1),
    "forest.sunny": ("الفسحة المشمسة", 1),
    "valley.rink": ("حلبة التزلج", 3),
    "valley.dreams": ("قرية الأحلام", 2),
    "valley.hermit": ("منحدر الناسك", 1),
    "wasteland.temple": ("المعبد المكسور", 3),
    "wasteland.battlefield": ("ساحة المعركة", 3),
    "wasteland.graveyard": ("المقبرة", 2),
    "wasteland.crab": ("حقل السرطانات", 2),
    "wasteland.ark": ("الفلك المنسي", 4),
    "vault.starlight": ("صحراء ضوء النجوم", 3),
    "vault.jelly": ("خليج قناديل البحر", 2),
}

MAP_MATCH_JP = {
    "prairie.butterfly": "蝶々の住処",
    "prairie.cave": "洞窟",
    "prairie.bird": "鳥の巣",
    "prairie.island": "楽園の島々",
    "forest.brook": "小川",
    "forest.tree": "ツリーハウス",
    "forest.sunny": "晴れ間",
    "valley.rink": "スケートリンク",
    "valley.dreams": "夢見の町",
    "valley.hermit": "隠者の峠",
    "wasteland.battlefield": "戦場",
    "wasteland.ark": "忘れられた方舟",
    "wasteland.graveyard": "墓所",
    "vault.starlight": "星月夜の砂漠",
}

SHARD_GROUPS = (
    {"no_days": (6, 7), "maps": ("prairie.butterfly", "forest.brook", "valley.rink", "wasteland.temple", "vault.starlight"), "starts": ((1, 50), (9, 50), (17, 50)), "end_hours": 4},
    {"no_days": (7, 1), "maps": ("prairie.village", "forest.boneyard", "valley.rink", "wasteland.battlefield", "vault.starlight"), "starts": ((2, 10), (10, 10), (18, 10)), "end_hours": 4},
    {"no_days": (1, 2), "maps": ("prairie.cave", "forest.end", "valley.dreams", "wasteland.graveyard", "vault.jelly"), "starts": ((1, 40), (7, 40), (13, 40), (19, 40)), "end_hours": 3, "reward": 2.0},
    {"no_days": (2, 3), "maps": ("prairie.bird", "forest.tree", "valley.dreams", "wasteland.crab", "vault.jelly"), "starts": ((2, 20), (8, 20), (14, 20), (19, 20)), "end_hours": 3, "reward": 2.5},
    {"no_days": (3, 4), "maps": ("prairie.island", "forest.sunny", "valley.hermit", "wasteland.ark", "vault.jelly"), "starts": ((3, 30), (9, 30), (15, 30), (19, 30)), "end_hours": 3, "reward": 3.5},
)
REWARD_BY_MAP = {"forest.end": 2.5, "valley.dreams": 2.5, "forest.tree": 3.5, "vault.jelly": 3.5}

# Sky Shards publishes annotated map variants under this public asset host.
SHARD_INFOGRAPHIC_BASE = "https://raw.githubusercontent.com/PlutoyDev/sky-shards/production/public/infographics/map_varient_clement"

def variation_map_url(map_id: str, variation: int | None) -> str | None:
    """Return the matching annotated map only when this map has that variant."""
    if map_id not in MAPS or variation is None:
        return None
    variant_count = MAPS[map_id][1]
    if variant_count <= 1 or type(variation) is not int or not 0 <= variation < variant_count:
        return None
    return (
        f"{SHARD_INFOGRAPHIC_BASE}/{map_id}.{variation}.webp"
    )


def fetch_remote_config(timeout: int = 15) -> dict:
    request = urllib.request.Request(
        REMOTE_CONFIG_URL,
        headers={"User-Agent": "sky-channel/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"remote config HTTP {response.status}")
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("dailiesMap"), dict):
        raise ValueError("remote config has no valid dailiesMap object")
    return payload


def _validated_override(daily: object) -> dict:
    if daily is None:
        return {}
    if not isinstance(daily, dict):
        raise ValueError("daily config is not an object")
    override = daily.get("override")
    if override is None:
        return {}
    if not isinstance(override, dict):
        raise ValueError("daily override is not an object")
    for key in ("hasShard", "isRed"):
        if key in override and not isinstance(override[key], bool):
            raise ValueError(f"invalid override field: {key}")
    for key in ("group", "realm"):
        if key in override and (type(override[key]) is not int or not 0 <= override[key] <= 4):
            raise ValueError(f"invalid override field: {key}")
    if "map" in override and override["map"] not in MAPS:
        raise ValueError("invalid override map")
    return override


def calculate_shard(day: date, override: dict | None = None) -> dict:
    """Mirror src/data/shard.ts for the requested calendar date."""
    override = override or {}
    today = datetime.combine(day, time.min, tzinfo=LA)
    day_of_month = today.day
    weekday = today.isoweekday()
    is_red = override.get("isRed", day_of_month % 2 == 1)
    realm_index = override.get("realm", (day_of_month - 1) % 5)
    group_index = override.get(
        "group",
        (((day_of_month - 1) // 2) % 3) + 2 if day_of_month % 2 else (day_of_month // 2) % 2,
    )
    group = SHARD_GROUPS[group_index]
    has_shard = override.get("hasShard", weekday not in group["no_days"])
    map_id = override.get("map", group["maps"][realm_index])
    if map_id not in MAPS:
        raise ValueError("calculated map is not recognized")

    start_from_utc = today.astimezone(timezone.utc)
    day_end = datetime.combine(day, time(23, 59, 59), tzinfo=LA)
    if weekday == 7 and today.dst() != day_end.dst():
        start_from_utc += timedelta(hours=-1 if day_end.dst() else 1)

    occurrences = []
    for hours, minutes in group["starts"]:
        start_utc = start_from_utc + timedelta(hours=hours, minutes=minutes)
        end_utc = start_utc + timedelta(hours=group["end_hours"])
        land_utc = start_utc + timedelta(minutes=8, seconds=40)
        occurrences.append({
            "start": start_utc.astimezone(JST),
            "land": land_utc.astimezone(JST),
            "end": end_utc.astimezone(JST),
        })

    map_name_ar, _ = MAPS[map_id]
    realm = REALMS[realm_index]
    reward = None
    if is_red:
        reward = REWARD_BY_MAP.get(map_id, group.get("reward"))

    times_jp = [
        f"{item['land']:%H:%M}～{item['end']:%H:%M}"
        for item in occurrences
    ] if has_shard else []
    return {
        "none": not has_shard,
        "found": True,
        "unknown": False,
        "place_jp": f"{REALM_JP[realm]} > {MAP_MATCH_JP.get(map_id, map_id)}",
        "place_ar": map_name_ar,
        "realm_ar": REALM_AR[realm],
        "realm_jp": REALM_JP[realm],
        "map_id": map_id,
        "kind_jp": "赤" if is_red else "黒",
        "reward_ac": reward,
        "times_jp": times_jp,
        "range_jp": day.isoformat(),
        "source": "Sky Shards community prediction",
        "override_used": bool(override),
        "variation": None,
    }


def get_daily_shard(now: datetime | None = None, config: dict | None = None) -> dict:
    """Fetch today's community override and calculate today's shard, failing closed."""
    config = config if config is not None else fetch_remote_config()
    if not isinstance(config, dict) or not isinstance(config.get("dailiesMap"), dict):
        raise ValueError("invalid remote config schema")
    warning = config.get("warning")
    if warning:
        warning_link = config.get("warningLink")
        suffix = f" ({warning_link})" if isinstance(warning_link, str) and warning_link.startswith("https://") else ""
        raise RuntimeError(f"Sky Shards upstream warning: {warning}{suffix}")
    local_day = (now or datetime.now(LA)).astimezone(LA).date()
    daily = config["dailiesMap"].get(local_day.isoformat())
    override = _validated_override(daily)
    result = calculate_shard(local_day, override)
    result["remote_config_id"] = config.get("id")
    result["warning"] = config.get("warning")
    result["warning_link"] = config.get("warningLink")
    if isinstance(daily, dict):
        variation = daily.get("variation")
        if variation is not None and (type(variation) is not int or not 0 <= variation <= 3):
            raise ValueError("invalid daily variation")
        result["variation"] = variation
    result["variation_image_url"] = variation_map_url(result["map_id"], result["variation"])
    return result
