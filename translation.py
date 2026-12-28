# -*- coding: utf-8 -*-
"""Japanese-to-Arabic translation helpers for Sky: Children of the Light.

The built-in terminology table is intentionally kept in code: no translation
JSON files, paid SDKs, or additional secrets are required.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache


# Curated Japanese -> Arabic terminology. Longer expressions are protected
# before machine translation so generic meanings cannot corrupt game terms.
SKY_TERMS = {
    "Sky 星を紡ぐ子どもたち": "Sky: أطفال النور",
    "星を紡ぐ子どもたち": "أطفال النور",
    "ふたつの灯火の季節": "موسم الشعلتين",
    "光の探究者の季節": "موسم مستكشفي الضوء",
    "想いを編む季節": "موسم نسج الروابط",
    "リズムが弾ける季節": "موسم الإيقاع",
    "大樹に集う季節": "موسم التجمع حول الشجرة",
    "星の王子さまの季節": "موسم الأمير الصغير",
    "表現者たちの季節": "موسم المؤدين",
    "砕ケル闇ノ季節": "موسم تحطم الظلام",
    "九色の鹿の季節": "موسم الغزال ذي الألوان التسعة",
    "重なる音色の季節": "موسم الألحان المتناغمة",
    "光の修繕者の季節": "موسم مرممي الضوء",
    "遥かなる真珠の季節": "موسم اللؤلؤ البعيد",
    "感謝の季節": "موسم الامتنان",
    "魔法の季節": "موسم السحر",
    "楽園の季節": "موسم الملاذ",
    "預言者の季節": "موسم النبوءات",
    "夢かなう季節": "موسم الأحلام",
    "羽ばたく季節": "موسم التحليق",
    "深淵の季節": "موسم الأعماق",
    "追慕の季節": "موسم الذكريات",
    "ならいの季節": "موسم العبور",
    "瞬きの季節": "موسم اللحظات",
    "復古の季節": "موسم الإحياء",
    "巣づくりの季節": "موسم بناء الأعشاش",
    "ムーミンの季節": "موسم مومين",
    "光に染まる季節": "موسم التلوّن بالضوء",
    "青い鳥の季節": "موسم الطائر الأزرق",
    "渡りの季節": "موسم الهجرة",
    "カーニバルの季節": "موسم الكرنفال",
    "ゴッホの季節": "موسم فان غوخ",
    "星のキャンドル": "شموع الصعود",
    "シーズンキャンドル": "شموع موسمية",
    "イベントキャンドル": "شموع الفعالية",
    "キャンドルのかたまり": "تجمّع الشموع",
    "デイリークエスト": "المهام اليومية",
    "闇の破片": "الشظايا المظلمة",
    "赤い破片": "الشظية الحمراء",
    "黒い破片": "الشظية السوداء",
    "季節の精霊": "روح موسمية",
    "再訪する精霊": "الروح الزائرة",
    "再訪精霊": "الروح الزائرة",
    "イベント案内人": "مرشد الفعالية",
    "季節の案内人": "مرشد الموسم",
    "究極の贈り物": "الهدية النهائية",
    "アドベンチャーパス": "بطاقة المغامرة",
    "精霊の記憶": "ذكرى الروح",
    "記憶をたどる": "استعادة الذكرى",
    "光のかけら": "الشمع",
    "光の翼": "أجنحة النور",
    "星の子ども": "طفل النور",
    "星の子": "طفل النور",
    "大精霊": "الروح العظمى",
    "精霊": "روح",
    "キャンドル": "شموع",
    "ハート": "قلوب",
    "感情表現": "التعبيرات الحركية",
    "大鳴き": "نداء عميق",
    "暗黒竜": "التنين المظلم",
    "闇の蟹": "سلطعون الظلام",
    "蝕む闇": "النباتات المظلمة",
    "光の鳥": "طيور النور",
    "マンタ": "مانتا",
    "クラゲ": "قنديل البحر",
    "カニ": "سلطعون",
    "孤島": "جزيرة الفجر",
    "草原": "مرج ضوء النهار",
    "雨林": "الغابة المخفية",
    "峡谷": "وادي النصر",
    "捨てられた地": "الأرض المقفرة",
    "書庫": "قبو المعرفة",
    "暴風域": "عين عدن",
    "花鳥郷": "قرية الطيور",
    "楽園の島々": "جزر الملاذ",
    "預言者の石窟": "كهف النبوءات",
    "夢見の町": "قرية الأحلام",
    "忘れられた方舟": "السفينة المنسية",
    "秘宝の環礁": "شعاب الكنز",
    "巣づくり工房": "ورشة بناء العش",
    "光染め工房": "ورشة صبغ الضوء",
    "神殿": "المعبد",
    "ホーム": "المنزل",
    "季節": "الموسم",
    "イベント": "الفعالية",
    "シーズン": "الموسم",
    "ケープ": "عباءة",
    "楽器": "آلة موسيقية",
    "楽譜": "نوتة موسيقية",
    "魔法": "تعويذة",
}
_TERM_RE = re.compile("|".join(re.escape(x) for x in sorted(SKY_TERMS, key=len, reverse=True)))


def _protect_terms(text: str) -> tuple[str, dict[str, str]]:
    """Replace known game terms with stable ASCII placeholders."""
    replacements: dict[str, str] = {}

    def replace(match: re.Match[str]) -> str:
        token = f"ZXQSKYTERM{len(replacements):04d}QXZ"
        replacements[token] = SKY_TERMS[match.group(0)]
        return token

    return _TERM_RE.sub(replace, text), replacements


def _restore_terms(text: str, replacements: dict[str, str]) -> str:
    for token, arabic in replacements.items():
        if token not in text:
            raise ValueError(f"Translation service changed or removed protected term {token}")
        text = text.replace(token, arabic)
    return text


def contains_japanese(text: str) -> bool:
    """True when untranslated Japanese kana or CJK ideographs remain."""
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]", text or ""))


def _google_request(text: str, host: str) -> str:
    query = urllib.parse.urlencode({
        "client": "gtx", "sl": "ja", "tl": "ar", "dt": "t", "q": text
    })
    url = f"https://{host}/translate_a/single?{query}"
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; SkyArabicBot/1.0)",
        "Accept": "application/json,text/plain,*/*",
    })
    with urllib.request.urlopen(request, timeout=18) as response:
        payload = json.loads(response.read().decode("utf-8"))
    segments = payload[0] if isinstance(payload, list) and payload else None
    if not isinstance(segments, list):
        raise ValueError("Unexpected translation response structure")
    translated = "".join(
        item[0] for item in segments
        if isinstance(item, list) and item and isinstance(item[0], str)
    ).strip()
    if not translated:
        raise ValueError("Translation response was empty")
    return translated


def _request_translation(text: str) -> str:
    """Retry transient failures and try Google's alternate web hostname."""
    errors: list[str] = []
    for host in ("translate.googleapis.com", "translate.google.com"):
        for attempt in range(2):
            try:
                return _google_request(text, host)
            except (OSError, ValueError, json.JSONDecodeError, urllib.error.URLError) as exc:
                errors.append(f"{host}: {exc}")
                if attempt == 0:
                    time.sleep(0.8)
    raise RuntimeError("; ".join(errors[-4:]))


@lru_cache(maxsize=512)
def _translate_cached(source: str) -> str | None:
    protected, replacements = _protect_terms(source)
    try:
        if not protected.strip():
            return None
        translated = _request_translation(protected) if protected != source else _request_translation(source)
        translated = _restore_terms(translated, replacements)
        translated = re.sub(r"[ \t]+", " ", translated).strip()
        if not translated or translated == source or contains_japanese(translated):
            raise ValueError("Translation failed quality checks or left Japanese text untranslated")
        return translated
    except Exception as exc:
        print(f"تعذّرت الترجمة اليابانية إلى العربية: {exc}", file=sys.stderr)
        return None


def translate_jp_to_ar(text: str | None) -> str | None:
    """Translate Japanese to Arabic with a game glossary, retries and per-run cache."""
    source = (text or "").strip()
    if not source:
        return None
    return _translate_cached(source)
