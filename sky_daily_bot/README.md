# بوت Sky اليومي العربي

مشروع مستقل داخل sky-channel لجلب المهام والشظايا، مطابقة تاريخ المصدر مع تاريخ اللعبة، ترجمة النصوص، وتحويل الأوقات إلى توقيت مكة UTC+3 بصيغة 12 ساعة.

## المصادر
- المهام: https://thatskyapplication.com/daily-guides — مجتمعي.
- الشظايا: https://thatskyapplication.com/shard-eruptions — مجتمعي.
- إعادة التعيين: https://thatgamecompany.helpshift.com/hc/en/17-sky-children-of-the-light/faq/661-when-do-daily-quests-and-candles-reset-1615485312/ — رسمي.

لا يوجد API رسمي عام موثق لهذه البيانات. يعتمد المشروع على صفحات مجتمعية مع Retry فقط، ويرفض تاريخاً غير مطابق. لا توجد ذاكرة تخزين أو بيانات احتياطية؛ إذا تعذّر المصدر يتوقف الرد/النشر ويعرض حالة غير مؤكدة بدلاً من استخدام بيانات قديمة. تعذّر المصدر لا يعني عدم وجود شظايا. الترجمة الآلية قد تخطئ ويحتفظ البوت بالنص الأصلي عند فشلها.

## الوقت
تاريخ اللعبة يحسب عبر America/Los_Angeles لتغطية PST/PDT. الجدولة 09:15 UTC بعد إعادة التعيين الصيفية والشتوية. صفحة الشظايا تعرض وقتاً محلياً مع تسمية منطقة زمنية؛ يقرأ البوت هذه التسمية صراحة ثم يحول الأوقات إلى Asia/Riyadh. إذا غابت التسمية أو كانت غير مدعومة، يوقف النشر بدلاً من افتراض منطقة زمنية.

## إعداد BotFather وGitHub
1. افتح @BotFather وأرسل /newbot واتبع الخطوات.
2. احتفظ بالتوكن سرياً.
3. أضف البوت إلى القناة أو المجموعة بصلاحية إرسال الرسائل.
4. في GitHub افتح Settings ثم Secrets and variables ثم Actions.
5. أضف TG_TOKEN كـ Repository Secret. أضف TG_CHANNEL كـ Secret أو Repository Variable.
6. اختيارياً أضف CACHE_TTL_SECONDS كـ Repository Variable (الافتراضي 21600 ثانية).

## أوامر Telegram
الأوامر /today و/quests و/shards و/status و/sources تحتاج خدمة Python تعمل باستمرار. GitHub Actions ليس استضافة دائمة لعملية polling.

    cd sky_daily_bot
    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    export TG_TOKEN="..."
    python bot.py

شغّل نسخة polling واحدة فقط. في الاستضافة الدائمة اجعل أمر التشغيل python bot.py وأضف TG_TOKEN كمتغير سري.

## GitHub Actions
يعمل يومياً 09:15 UTC. التشغيل اليدوي يبدأ بوضع dry_run=true ولا يرسل إلا عند اختيار false صراحة.

## البيانات عند تعطل المصدر\n\nلا يستخدم البوت إدخالاً يدوياً أو Cache أو نسخة احتياطية. إذا فشل جلب أي مصدر، لا يرسل بيانات قديمة ولا يحوّل فشل الاتصال إلى «لا يوجد شظايا»؛ يعلن أن البيانات غير مؤكدة.\n\n## الاختبار
    python -m unittest discover -s tests -v
