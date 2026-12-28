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


# Public Google web translation endpoint is rate-limited; serialize requests.
_MIN_REQUEST_INTERVAL = 1.25
_last_request_at = 0.0
_rate_limited_until = 0.0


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
    # Exact daily-quest phrases verified against the live 9-bit source.
    # Keep complete sentences ahead of shorter generic terms in the matcher.
    "音色の案内人に星月夜の砂漠で会いましょう": "قابل مرشد الألحان في صحراء ليلة مرصعة بالنجوم",
    "光のクラゲにエナジーを回復してもらう": "استعد طاقتك بمساعدة قنديل البحر المضيء",
    "書庫で光をつかまえる": "اجمع الضوء في قبو المعرفة",
    "プレイヤーに手を振る": "لوّح للاعب",
    "通常キャンドル": "شموع عادية",
    "音色の案内人": "مرشد الألحان",
    "星月夜の砂漠": "صحراء ليلة مرصعة بالنجوم",
    # Frequently repeated daily quests and guide names verified against Japanese Sky quest lists.
    "草原で光をつかまえる": "اجمع الضوء في مرج ضوء النهار",
    "雨林で光をつかまえる": "اجمع الضوء في الغابة المخفية",
    "峡谷で光をつかまえる": "اجمع الضوء في وادي النصر",
    "捨てられた地で光をつかまえる": "اجمع الضوء في الأرض المقفرة",
    "精霊の記憶を呼び起こす": "أيقظ ذكرى الروح",
    "草原で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في مرج ضوء النهار",
    "雨林で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في الغابة المخفية",
    "峡谷で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في وادي النصر",
    "捨てられた地で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في الأرض المقفرة",
    "書庫で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في قبو المعرفة",
    "蟹の沼地で瞑想する": "تأمل في مستنقع السرطانات",
    "プレイヤーにお辞儀する": "انحنِ لتحية لاعب",
    "フレンドとハイタッチをする": "صافح صديقك بلمسة الكف",
    "フレンドとハグをする": "عانق صديقك داخل اللعبة",
    "フレンドと手をつなぐ": "أمسك بيد صديقك",
    "フレンドにギフトを送る": "أرسل هدية إلى صديقك",
    "見知らぬ人とベンチに座る": "اجلس على مقعد مع لاعب لا تعرفه",
    "新たな知り合いを作る": "تعرّف إلى لاعب جديد",
    "他のプレイヤーのエナジーを回復する": "استعد طاقة لاعب آخر",
    "他のプレイヤーにエナジーを回復してもらう": "دع لاعباً آخر يساعدك على استعادة طاقتك",
    "4人で手をつなぐ": "أمسك بأيدي ثلاثة لاعبين آخرين",
    "暗黒竜と対峙する": "واجه التنين المظلم",
    "闇の蟹を５匹気絶させる": "أفقد خمسة من سرطانات الظلام وعيها",
    "蝕む闇を10個溶かす": "أذب عشرة من النباتات المظلمة",
    "光のマンタを蝕む闇から解放する": "حرّر مانتا النور من النباتات المظلمة",
    "キャンドルを精錬する": "اصنع شمعة من الشمع المجموع",
    "マンタの背に乗る": "اركب ظهر مانتا",
    "光のキノコにエナジーを回復してもらう": "استعد طاقتك بمساعدة الفطر المضيء",
    "光のかけらを30個集める": "اجمع 30 قطعة من الضوء",
    "20本のキャンドルに火を灯す": "أشعل 20 شمعة",
    "夢見の町の温泉を訪れる": "زر الينبوع الساخن في قرية الأحلام",
    "草原の洞窟にあるくつろげる横穴を訪れる": "زر المغارة الهادئة داخل كهوف مرج ضوء النهار",
    "楽園の島々に現れた汚染された間欠泉に向かう": "توجّه إلى النافورة الحارة الملوثة في جزر الملاذ",
    "雨林の高台広場にある想いを編む先祖の食卓を訪れる": "زر مائدة الأسلاف في ساحة المرتفعات بالغابة المخفية",
    "捨てられた地の墓所にある焚火を訪れる": "زر موقد النار في مقبرة الأرض المقفرة",
    "懇願する幼子": "الطفل المتوسّل",
    "思いやり深いチェリスト": "عازف التشيلو المتعاطف",
    "星空の下のセッションに参加しましょう": "شارك في جلسة موسيقية تحت النجوم",
    # Permanent spirits: Japanese names paired with consistent Arabic display names.
    "指差すキャンドル職人": "صانع الشموع المشير",
    "先導する星読み": "قارئ النجوم المرشد",
    "固辞する航行者": "المسافر الرافض",
    "蝶々使い": "مروّض الفراشات",
    "笑う光採取者": "جامع الضوء الضاحك",
    "賞賛する鐘の造り手": "صانع الأجراس المصفّق",
    "手を振る鐘の造り手": "صانع الأجراس الملوّح",
    "疲弊した荷積み人": "حمّال المرفأ المنهك",
    "寝不足の造舟師": "صانع القوارب قليل النوم",
    "鳥の語り部": "راوي الطيور",
    "式典の礼拝者": "مصلّي المراسم",
    "凍える先駆者": "الرائد المرتجف",
    "かくれんぼ提唱者": "داعية الغميضة",
    "涙ぐむ光坑夫": "عامل منجم الضوء دامع العينين",
    "うろたえる狩人": "الصياد المرتبك",
    "怒れる運び人": "الحمّال الغاضب",
    "恥じらう探鉱者": "منقّب الخجول",
    "反省する木こり": "الحطّاب النادم",
    "鯨の語り部": "راوي الحيتان",
    "自信に満ちた観光客": "السائح الواثق",
    "宙返りをする優勝者": "البطل صاحب الشقلبة",
    "逆立ちする怖いもの知らず": "الجريء الواقف على يديه",
    "お辞儀をするメダリスト": "صاحب الميدالية المنحني",
    "応援する観客": "المشجّع",
    "誇り高き勝者": "الفائز الفخور",
    "昏倒する戦士": "المحارب المغمى عليه",
    "勇敢な戦士": "المحارب الشجاع",
    "警戒する斥候": "الكشّاف الحذر",
    "敬礼する隊長": "القائد المؤدي للتحية",
    "怯える難民": "اللاجئ الخائف",
    "隠れ潜む生存者": "الناجي المتخفي",
    "瞑想する修道士": "الراهب المتأمل",
    "記憶の語り部": "راوي الذكريات",
    "祈る侍者": "الخادم المصلّي",
    "念動力の使い手": "مستخدم التحريك الذهني",
    "敬けんな賢人": "الحكيم الورع",
    # Season of Gratitude and Lightseekers.
    "おませな漂流者": "التائه الجريء",
    "屈伸する導師": "المعلّم المتمدد",
    "挑戦的な表現者": "الفنان المتحدّي",
    "飛び跳ねる舞踏家": "الراقص القافز",
    "敬礼する守護者": "الحارس المؤدي للتحية",
    "礼を尽くす祈祷師": "الشامان المهذّب",
    "おんぶする光探求者": "باحث الضوء الحامل على الظهر",
    "ダブルタッチの光採取者": "جامع الضوء بلمسة مزدوجة",
    "くつろぐ開拓者": "الرائد المسترخي",
    "くるりと舞う優勝者": "البطل الدوّار",
    "蟹の語り部": "راوي السرطانات",
    "静けさを望む光学者": "باحث الضوء محبّ الهدوء",
    # Season of Belonging and Rhythm.
    "音と舞う幼子": "الطفل الراقص مع الموسيقى",
    "紙ふぶき好きのいとこ": "القريب محبّ قصاصات الورق",
    "ぽんぽんする若者": "الشاب المشجّع",
    "煌きを放つ親": "الوالد المتألّق",
    "訴えかける親": "الوالد المناشد",
    "祖たる賢者": "الجدّ الحكيم",
    "一座の進行役": "منظّم الفرقة",
    "祝祭の旋舞家": "راقص الاحتفال الدوّار",
    "うっとりするような旅役者": "المؤدي المتنقل الساحر",
    "一座の曲芸師": "بهلوان الفرقة",
    "敬意を表す楽師": "الموسيقي الموقّر",
    "思慮深き座長": "مدير الفرقة المتبصّر",
    # Season of Enchantment and Sanctuary.
    "うなずく壁画師": "رسّام الجداريات الموافق",
    "無頓着な錬金術師": "الكيميائي اللامبالي",
    "蟹歩きの名人": "خبير مشية السلطعون",
    "こけおどしの農家": "المزارع المخيف بالمظاهر",
    "居眠りする大工": "النجّار النعسان",
    "けんかごっこ好きの植物採集者": "جامع النباتات محبّ المشاكسة",
    "海月の語り部": "راوي قناديل البحر",
    "引っ込み思案な読書家": "القارئ الخجول",
    "奮い立つ怖いもの知らず": "الجريء المتحمّس",
    "ハイキングする気難し屋": "متنزه الجبال صعب المراس",
    "感謝する貝殻収集家": "جامع الأصداف الممتن",
    "くつろぐ日光浴者": "محبّ الاسترخاء تحت الشمس",
    # Season of Prophecy, Dreams, Assembly and the Little Prince.
    "水の預言者": "نبي الماء",
    "地の預言者": "نبي الأرض",
    "風の預言者": "نبي الهواء",
    "火の預言者": "نبي النار",
    "旋舞の師匠": "معلّم الرقص الدوّار",
    "そっと覗く郵便屋": "ساعي البريد المتلصص",
    "ハグ好きの隠者": "الناسك محبّ العناق",
    "舞い踊る表現者": "الفنان الراقص",
    "とまどう植物学者": "عالِم النبات الحائر",
    "したり顔の生徒": "التلميذ المتباهي",
    "臆病な見習い士官": "الضابط المتدرّب الخجول",
    "行進する冒険家": "المغامر السائر في موكب",
    "含み笑いのスカウト": "الكشّاف الضاحك بخبث",
    "夢見がちな森の民": "ساكن الغابة الحالم",
    "手招く支配者": "الحاكم الداعي بإشارة",
    "ご満悦のうぬぼれ屋": "المغرور شديد الرضا",
    "うなだれる戦士": "المحارب مطأطئ الرأس",
    "星の収集家": "جامع النجوم",
    "体をほぐす点燈夫": "مشعل الفوانيس المتمدد",
    "くしゃみする地理学者": "عالم الجغرافيا العطّاس",
    # Flight, Abyss and Performance.
    "腕利きの工匠": "الحرفي الماهر",
    "快活な誘導手": "المرشد المرح",
    "光の語り部": "راوي الضوء",
    "工夫好きの風鈴職人": "صانع أجراس الرياح المبتكر",
    "繊細な漁師": "الصياد الحسّاس",
    "動じない提督": "الأميرال الثابت",
    "おっちょこちょいな水夫長": "رئيس البحّارة كثير السهو",
    "豪快に笑う砲手": "مدفعيّ الضحكة الصاخبة",
    "慎み深い踊り手": "الراقص المتواضع",
    "一生懸命な舞台美術家": "مصمم الديكور المسرحي المجتهد",
    "のんびり屋の音楽家": "الموسيقي الهادئ",
    "忘れっぽい劇作家": "كاتب المسرحيات كثير النسيان",
    # Common guide / role labels.
    "案内人": "المرشد",
    "案内役": "المرشد",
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
    global _last_request_at
    # A small global delay reduces bursts when several daily tasks are translated.
    wait = _MIN_REQUEST_INTERVAL - (time.monotonic() - _last_request_at)
    if wait > 0:
        time.sleep(wait)
    query = urllib.parse.urlencode({
        "client": "gtx", "sl": "ja", "tl": "ar", "dt": "t", "q": text
    })
    url = f"https://{host}/translate_a/single?{query}"
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; SkyArabicBot/1.0)",
        "Accept": "application/json,text/plain,*/*",
    })
    _last_request_at = time.monotonic()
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
    """Retry carefully, honoring HTTP 429 Retry-After instead of hammering endpoints."""
    global _rate_limited_until
    if time.monotonic() < _rate_limited_until:
        raise RuntimeError("Google translation is temporarily rate-limited; skipping requests during cooldown")
    errors: list[str] = []
    hosts = ("translate.googleapis.com", "translate.google.com")
    for index, host in enumerate(hosts):
        try:
            return _google_request(text, host)
        except urllib.error.HTTPError as exc:
            errors.append(f"{host}: HTTP {exc.code}")
            if exc.code == 429:
                # Public endpoint has no availability guarantee. Wait once, then
                # try the alternate hostname; never run rapid repeated retries.
                retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
                try:
                    delay = min(30.0, max(5.0, float(retry_after)))
                except (TypeError, ValueError):
                    delay = 12.0
                if index == 0:
                    time.sleep(delay)
                    continue
                _rate_limited_until = time.monotonic() + 90.0
                break
            if index == 0:
                time.sleep(1.5)
                continue
            break
        except (OSError, ValueError, json.JSONDecodeError, urllib.error.URLError) as exc:
            errors.append(f"{host}: {exc}")
            if index == 0:
                time.sleep(1.5)
    raise RuntimeError("; ".join(errors[-2:]))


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
