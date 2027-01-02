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
    # Exact daily social quests verified against the live 9-bit daily list.
    "５人の異なるプレイヤーに呼びかける": "نادِ خمسة لاعبين مختلفين",
    "他のプレイヤーと感情表現を使う": "استخدم تعبيراً حركياً مع لاعب آخر",
    "音色の案内人": "مرشد الألحان",
    "星月夜の砂漠": "صحراء ليلة مرصعة بالنجوم",
    # Exact daily tasks: translate locally so a Google HTTP 429 cannot blank these tasks.
    "光のかけらを30個集める": "اجمع 30 قطعة من الشمع",
    "楽園の島々で巨大なマンタに乗る": "اركب مانتا عملاقة في جزر الملاذ",
    "楽園の島々に現れた汚染された間欠泉に向かう": "توجه إلى النافورة الحارة الملوثة التي ظهرت في جزر الملاذ",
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
    "20本のキャンドルに火を灯す": "أشعل 20 شمعة",
    "夢見の町の温泉を訪れる": "زر الينبوع الساخن في قرية الأحلام",
    "草原の洞窟にあるくつろげる横穴を訪れる": "زر المغارة الهادئة داخل كهوف مرج ضوء النهار",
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
    # Additional seasonal, visiting and variant spirit names from the Japanese community index.
    "活発すぎる頑張り屋": "المجتهد مفرط النشاط",
    "物憂げなとぼとぼ歩き": "المتثاقل الكئيب",
    "ぐるぐる回るいたずらっ子": "المشاغب كثير الدوران",
    "風変わりなひとり好き": "المنعزل غريب الأطوار",
    "頼もしい自然保護官": "حارس الطبيعة الموثوق",
    "夜鳥の語り部": "راوي طيور الليل",
    "上機嫌な地質学者": "عالم الجيولوجيا المرح",
    "節制の修行者": "الراهب الزاهد",
    "希望の番人": "حارس الأمل",
    "寂れたオアシスの面影": "أثر الواحة المهجورة",
    "失われし村の記憶": "ذكرى القرية المفقودة",
    "見捨てられた隠れ家の残響": "صدى الملاذ المهجور",
    "忘れ去られた楽園のなごり": "بقايا الجنة المنسية",
    "壁画の精": "روح الجدارية",
    "国王": "الملك",
    "王女": "الأميرة",
    "狩人": "الصياد",
    "薬草採集人": "جامع الأعشاب الطبية",
    "寄り添うお友だち": "الرفيق المساند",
    "心優しき玩具職人": "صانع الألعاب طيب القلب",
    "機知に富む隠とん者": "الناسك واسع الحيلة",
    "厳格なマナティ飼い": "مربّي خراف البحر الصارم",
    "手負いの巡回兵": "الحارس المتجول المصاب",
    "渡りの鐘職人": "صانع الأجراس المهاجر",
    "渡りの蝶々使い": "مروّض الفراشات المهاجر",
    "渡りの鳥の語り部": "راوي الطيور المهاجر",
    "渡りのマンタの語り部": "راوي مانتا المهاجر",
    "渡りの海月の語り部": "راوي قناديل البحر المهاجر",
    "光に染まる挑戦的な表現者": "الفنان المتحدّي المتلوّن بالضوء",
    "光に染まる飛び跳ねる舞踏家": "الراقص القافز المتلوّن بالضوء",
    "光に染まる礼を尽くす祈祷師": "الشامان المهذّب المتلوّن بالضوء",
    "失意の音と舞う幼子": "الطفل الراقص مع الموسيقى الحزين",
    "衣装をまとう紙ふぶき好きのいとこ": "القريب محب قصاصات الورق المتأنق",
    "高貴なぽんぽんする若者": "الشاب المشجّع النبيل",
    "木こりの訴えかける親": "الوالد المناشد الحطّاب",
    "懐かしむ煌きを放つ親": "الوالد المتألّق الحنين",
    "神聖な祖たる賢者": "الجدّ الحكيم المقدّس",
    "孤児": "اليتيم",
    "寄り添うお友だち(マナティ)": "الرفيق المساند (خروف البحر)",
    "駆け出しのピアニスト": "عازف البيانو المبتدئ",
    "駆け出しのチェリスト": "عازف التشيلو المبتدئ",
    "栄光のピアニスト": "عازف البيانو المتألق",
    "栄光のチェリスト": "عازف التشيلو المتألق",
    "光修繕する優勝者": "الفائز مرمم الضوء",
    "光修繕する開拓者": "الرائد مرمم الضوء",
    "光修繕する光採取者": "جامع الضوء مرمم الضوء",
    "光修繕する光学者": "باحث الضوء مرمم الضوء",
    "カーニバルの旋舞家": "راقص الكرنفال الدوّار",
    "カーニバルの旅役者": "المؤدي المتنقل في الكرنفال",
    "カーニバルの曲芸師": "بهلوان الكرنفال",
    "カーニバルの謎解き座長": "مدير فرقة الكرنفال محب الألغاز",
    "老いた漁師": "الصياد المسن",
    "転げまわる幼子": "الطفل المتدحرج",
    "腕っぷし自慢の船乗り": "البحّار المفتخر بقوته",
    "見せびらかしの商人": "التاجر المتباهي",
    # Areas, recurring Days events, currencies and live-service terminology.
    "AURORAの季節": "موسم أورورا",
    "季節のハート": "قلوب موسمية",
    "シーズンハート": "قلب موسمي",
    "ハートのかけら": "شظايا القلوب",
    "祝福": "بركات",
    "舞い戻りの像": "مزار العودة",
    "地図の祭壇": "مذبح الخريطة",
    "静けさの庭": "حديقة السكينة",
    "創造の殿堂": "قاعة الإبداع",
    "さすらいカーニバル": "كرنفال التجوال",
    "渡りの野営地": "مخيّم الهجرة",
    "ならいの大岩": "صخرة العبور",
    "草原連峰": "قمم المرج",
    "ツリーハウス": "بيت الشجرة",
    "風の街道": "مسارات الرياح",
    "天球儀": "الكرة السماوية",
    "夢見の劇場": "مسرح قرية الأحلام",
    "奏の音楽堂": "قاعة الانسجام الموسيقي",
    "隠者の峠": "ممر الناسك الجبلي",
    "真珠の村": "قرية اللؤلؤ",
    "物語の間": "قاعة الحكايات",
    "三日月オアシス": "واحة الهلال",
    "ムーミン谷": "وادي مومين",
    "いにしえの追想": "ذكريات العصور القديمة",
    "天空": "المدار السماوي",
    "夏灯りの日々": "أيام أضواء الصيف",
    "常夏の日々": "أيام الصيف الدائم",
    "陽光の日々": "أيام ضوء الشمس",
    "陽光のなごり": "أيام الاسترخاء الصيفي",
    "月灯りの日々": "أيام ضوء القمر",
    "いたずらな日々": "أيام الشقاوة",
    "分かち合いの日々": "أيام العطاء",
    "聖なる星の日々": "أيام الاحتفال",
    "愛しみの日々": "أيام المحبة",
    "来福の日々": "أيام الحظ السعيد",
    "花笑む日々": "أيام الإزهار",
    "自然の日々": "أيام الطبيعة",
    "虹かける日々": "أيام قوس قزح",
    "彩なす日々": "أيام الألوان",
    "音楽の日々": "أيام الموسيقى",
    "お洒落な日々": "أيام الأناقة",
    "宝探しの日々": "أيام البحث عن الكنز",
    "春めく日々": "أيام الربيع",
    "癒しの日々": "أيام التعافي",
    "再訪団": "مجموعة الأرواح الزائرة",
    "サーバー統合": "دمج الخوادم",
    "サーバー分割": "انقسام الخوادم",
    "パッチノート": "ملاحظات التحديث",
    "原罪": "عين عدن",
    "天空の祭壇": "مذبح المدار السماوي",
    # Common guide / role labels.
    "案内人": "المرشد",
    "案内役": "المرشد",
    "魔法": "تعويذة",
}
_TERM_RE = re.compile("|".join(re.escape(x) for x in sorted(SKY_TERMS, key=len, reverse=True)))


def _protect_terms(text: str) -> tuple[str, dict[str, str]]:
    """Replace known game terms with ASCII placeholders absent from the source."""
    replacements: dict[str, str] = {}
    prefix = "ZXQSKYTERM"
    while prefix in text:
        prefix += "X"

    def replace(match: re.Match[str]) -> str:
        token = f"{prefix}{len(replacements):04d}QXZ"
        replacements[token] = SKY_TERMS[match.group(0)]
        return token

    return _TERM_RE.sub(replace, text), replacements


def _restore_terms(text: str, replacements: dict[str, str]) -> str:
    for token, arabic in replacements.items():
        count = text.count(token)
        if count != 1:
            raise ValueError(
                f"Translation service changed, removed, or duplicated protected term {token}"
            )
        text = text.replace(token, arabic, 1)
    return text


def contains_japanese(text: str) -> bool:
    """True when untranslated Japanese kana or CJK ideographs remain."""
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]", text or ""))


def _normalized_numeric_tokens(text: str) -> list[str]:
    """Return numeric tokens with Arabic-Indic digits normalized to ASCII."""
    tokens = re.findall(r"\d+(?:[.,:/-]\d+)*", text or "")
    return [
        token.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
        for token in tokens
    ]


def validate_arabic_translation(source: str, translated: str | None) -> bool:
    """Reject empty, untranslated, malformed, non-Arabic, or clearly incomplete output.

    This is a conservative structural check, not a semantic translation evaluator.
    """
    original = (source or "").strip()
    result = (translated or "").strip()
    if not original or not result or result == original:
        return False
    if contains_japanese(result):
        return False
    if re.search(r"ZXQSKYTERM\d{4}QXZ", result):
        return False
    if any(ord(char) < 32 and char not in "\n\t" for char in result):
        return False
    # Require actual Arabic letters, not merely Arabic punctuation or numerals.
    if not re.search(r"[\u0621-\u064a\u066e-\u06d3]", result):
        return False

    # Announcements often contain dates, version numbers, quantities, and times.
    # Losing one of these can materially change game instructions or event details.
    source_numbers = _normalized_numeric_tokens(original)
    translated_numbers = _normalized_numeric_tokens(result)
    remaining = list(translated_numbers)
    for number in source_numbers:
        if number not in remaining:
            return False
        remaining.remove(number)

    # Reject outputs that are implausibly short for a substantial announcement.
    # Short phrases and glossary entries are deliberately exempt from this heuristic.
    if len(original) >= 120 and len(result) < max(20, int(len(original) * 0.10)):
        return False
    return True


def _google_request(text: str, host: str, source_lang: str = "ja") -> str:
    global _last_request_at
    # A small global delay reduces bursts when several daily tasks are translated.
    wait = _MIN_REQUEST_INTERVAL - (time.monotonic() - _last_request_at)
    if wait > 0:
        time.sleep(wait)
    query = urllib.parse.urlencode({
        "client": "gtx", "sl": source_lang, "tl": "ar", "dt": "t", "q": text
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


def _request_translation_auto(text: str) -> str:
    """Translate English/auto-detected official announcements to Arabic."""
    global _rate_limited_until
    if time.monotonic() < _rate_limited_until:
        raise RuntimeError("Google translation is temporarily rate-limited; skipping requests during cooldown")
    errors: list[str] = []
    hosts = ("translate.googleapis.com", "translate.google.com")
    for index, host in enumerate(hosts):
        try:
            return _google_request(text, host, source_lang="auto")
        except urllib.error.HTTPError as exc:
            errors.append(f"{host}: HTTP {exc.code}")
            if exc.code == 429:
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


@lru_cache(maxsize=256)
def _translate_auto_cached(source: str) -> str | None:
    try:
        translated = _request_translation_auto(source)
        translated = re.sub(r"[ \\t]+", " ", translated).strip()
        if not validate_arabic_translation(source, translated):
            raise ValueError("Translation failed Arabic output quality checks")
        return translated
    except Exception as exc:
        print(f"تعذّرت ترجمة الإعلان الرسمي: {exc}", file=sys.stderr)
        return None


def translate_to_ar(text: str | None) -> str | None:
    """Translate official English/auto-detected text to Arabic."""
    source = (text or "").strip()
    if not source:
        return None
    return _translate_auto_cached(source)


@lru_cache(maxsize=512)
def _translate_cached(source: str) -> str | None:
    protected, replacements = _protect_terms(source)
    try:
        if not protected.strip():
            return None
        # If the complete phrase is in the local glossary, return it without
        # contacting Google's rate-limited public translation endpoint.
        if len(replacements) == 1 and protected in replacements:
            return replacements[protected]
        translated = _request_translation(protected) if protected != source else _request_translation(source)
        translated = _restore_terms(translated, replacements)
        translated = re.sub(r"[ \t]+", " ", translated).strip()
        if not validate_arabic_translation(source, translated):
            raise ValueError("Translation failed Arabic output quality checks")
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
