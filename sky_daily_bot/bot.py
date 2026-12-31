import os,re,json,time,html,logging
from pathlib import Path
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup
from telegram import Update
from telegram.ext import Application,CommandHandler

ROOT=Path(__file__).resolve().parent
CACHE=ROOT/"cache"; OVERRIDE=ROOT/"data/manual_override.json"
LA=ZoneInfo("America/Los_Angeles"); MECCA=ZoneInfo("Asia/Riyadh")
QUEST="https://thatskyapplication.com/daily-guides?date={}"
SHARD="https://thatskyapplication.com/shard-eruptions?date={}"
SOURCES=[("المهام اليومية","https://thatskyapplication.com/daily-guides","مجتمعي"),("الشظايا","https://thatskyapplication.com/shard-eruptions","مجتمعي"),("إعادة التعيين","https://thatgamecompany.helpshift.com/hc/en/17-sky-children-of-the-light/faq/661-when-do-daily-quests-and-candles-reset-1615485312/","رسمي")]
REALMS={"Daylight Prairie":"مرج ضوء النهار","Hidden Forest":"الغابة المخفية","Valley of Triumph":"وادي النصر","Golden Wasteland":"الأرض القاحلة","Vault of Knowledge":"ضوء المعرفة"}
MAPS={"Butterfly Fields":"حقول الفراشات","Prairie Cave":"كهف المرج","Sanctuary Islands":"جزر الملاذ","Bird Nest":"عش الطيور","Forest Brook":"جدول الغابة","Boneyard":"مقبرة الغابة","The Treehouse":"بيت الشجرة","Village of Dreams":"قرية الأحلام","Frozen Lake":"البحيرة المتجمدة","Hermit Valley":"وادي الناسك","Forgotten Ark":"الفلك المنسي","Starlight Desert":"صحراء ضوء النجوم","Jellyfish Cove":"خليج قناديل البحر","The Battlefield":"ساحة المعركة","Temple of the Prairie":"معبد المرج"}
TERMS={"Hug a friend":"عانق صديقاً","Wave to a player":"لوّح للاعب","High-five a friend":"صافح صديقاً","Collect 30 pieces of light":"اجمع 30 قطعة من الضوء","Light 20 candles":"أشعل 20 شمعة","Melt 10 darkness":"أذب 10 من الظلام","Pick up a crab":"احمل سلطعوناً","Recharge from a jellyfish":"استعد الطاقة من قنديل بحر","Admire the sapling":"تأمل الشتلة","Find the candles at the end of the rainbow":"اعثر على الشموع عند نهاية قوس قزح","Catch the wandering lights":"الحق الأضواء المتجولة","Relive a spirit's memories":"استعد ذكريات أحد الأرواح","Visit the Polluted Geyser":"زر النافورة الملوثة"}

def game_date(now=None):
 now=now or datetime.now(ZoneInfo("UTC"))
 return now.astimezone(LA).date()

def fetch(url):
 err=None
 for n in range(3):
  try:
   r=requests.get(url,timeout=20,headers={"User-Agent":"SkyArabicDailyBot/1.0","Accept-Language":"en"}); r.raise_for_status()
   r.encoding=r.apparent_encoding or "utf-8"; return r.text
  except requests.RequestException as e: err=e; time.sleep(2**n)
 raise RuntimeError(f"تعذر الوصول للمصدر: {err}")

def cached(name,url,day):
 CACHE.mkdir(exist_ok=True); p=CACHE/f"{name}-{day}.json"
 try:
  page=fetch(url); p.write_text(json.dumps({"date":day,"at":time.time(),"html":page}),encoding="utf-8"); return page,"مباشر"
 except Exception:
  if p.exists():
   x=json.loads(p.read_text(encoding="utf-8"))
   if x.get("date")==day and time.time()-x.get("at",0)<int(os.getenv("CACHE_TTL_SECONDS","21600")): return x["html"],"ذاكرة مؤقتة لنفس التاريخ"
  raise

def lines(page):
 s=BeautifulSoup(page,"html.parser")
 for n in s(["script","style","noscript"]): n.decompose()
 return [html.unescape(x).strip() for x in s.get_text("\n").splitlines() if x.strip()]

def valid_date(ls,day):
 months="January|February|March|April|May|June|July|August|September|October|November|December"
 p=re.compile(rf"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+\d{{1,2}}\s+(?:{months})\s+\d{{4}}")
 for x in ls[:30]:
  m=p.search(x)
  if m:
   try: return datetime.strptime(m.group(),"%A, %d %B %Y").date()==day
   except ValueError: pass
 return False

def translate(text):
 for en,ar in sorted(TERMS.items(),key=lambda z:len(z[0]),reverse=True):
  if text==en: return ar,"قاموس"
  if text.startswith(en): return ar+text[len(en):],"قاموس جزئي"
 try:
  r=requests.get("https://translate.googleapis.com/translate_a/single",params={"client":"gtx","sl":"en","tl":"ar","dt":"t","q":text},timeout=12); r.raise_for_status()
  out="".join(a[0] for a in r.json()[0] if a and a[0])
  if out: return out,"ترجمة آلية"
 except Exception: pass
 return text,"تعذرت الترجمة؛ النص الأصلي محفوظ"

def parse_quests(page,day):
 ls=lines(page)
 if not valid_date(ls,day): raise ValueError("تاريخ صفحة المهام لا يطابق تاريخ اللعبة")
 a=next((i for i,x in enumerate(ls) if x.lower()=="quests"),None)
 if a is None: raise ValueError("قسم المهام غير موجود")
 b=next((i for i in range(a+1,len(ls)) if ls[i].lower() in {"treasure candles","seasonal candles"}),None)
 if b is None: raise ValueError("نهاية قسم المهام غير واضحة")
 raw=[]
 for x in ls[a+1:b]:
  m=re.match(r"^\s*\d+\s*[.)]\s*(.+?)\s*$",x)
  if m: raw.append(m.group(1).strip())
 if len(raw)!=4: raise ValueError(f"المصدر أعاد {len(raw)} مهام فقط")
 out=[]
 for i,x in enumerate(raw,1):
  ar,ts=translate(x); place=next((p for p in sorted(set(REALMS)|set(MAPS),key=len,reverse=True) if p.lower() in x.lower()),"")
  out.append({"number":i,"source_text":x,"text_ar":ar,"location_ar":REALMS.get(place,MAPS.get(place,"غير محدد في نص المصدر")),"translation_status":ts})
 return out

def parse_shards(page,day):
 ls=lines(page)
 day_label=day.strftime("%-d %b")
 day_index=next((i for i,x in enumerate(ls[:45]) if day_label in x),None)
 if day_index is None: raise ValueError("تاريخ صفحة الشظايا غير مثبت")
 sec=ls[max(0,day_index-1):day_index+28]
 if any(re.search(r"\bNo eruption\b|\bNo shard\b",x,re.I) for x in sec[:12]):
  return {"exists":False,"status":"مؤكد من المصدر","world":"لا يوجد شظايا","map":"لا يوجد شظايا","color":"لا يوجد شظايا","reward":"لا يوجد شظايا","times":[],"route":["لا يوجد شظايا"],"notes":["لا يوجد شظايا"]}
 t=next((n for n,x in enumerate(sec) if x in {"Dangerous","Regular"}),None)
 if t is None: raise ValueError("نوع الشظية غير موجود")
 mp=next((x for x in sec[:t] if x in MAPS),None); realm=next((x for x in sec[:t] if x in REALMS),None)
 reward=next((x for x in sec[t+1:t+8] if re.fullmatch(r"\d+(?:\.\d+)?",x)),None)
 matches=re.findall(r"(?:\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+)?(\d{2}:\d{2}:\d{2})\s*[–-]\s*(?:\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+)?(\d{2}:\d{2}:\d{2})","\n".join(sec[t+1:]))
 # The page says its windows are shown in the visitor's local time. Read that
 # explicit timezone label; never assume the scraper machine is in Los Angeles.
 tz_match=next((re.search(r"\b(\d{1,2}:\d{2})\s+(GMT[+-]\d{1,2}|UTC[+-]\d{1,2}|[A-Z]{2,5})\b",x) for x in ls[:20] if re.search(r"\b(\d{1,2}:\d{2})\s+(GMT[+-]\d{1,2}|UTC[+-]\d{1,2}|[A-Z]{2,5})\b",x)),None)
 if not tz_match: raise ValueError("لم يذكر المصدر المنطقة الزمنية لجدول الشظايا")
 label=tz_match.group(2)
 offsets={"UTC":0,"GMT":0,"CET":1,"CEST":2,"EET":2,"EEST":3,"EST":-5,"EDT":-4,"CST":-6,"CDT":-5,"MST":-7,"MDT":-6,"PST":-8,"PDT":-7,"BST":1}
 if label.startswith(("GMT","UTC")):
  m=re.fullmatch(r"(?:GMT|UTC)([+-])(\d{1,2})",label)
  offset=(1 if m.group(1)=="+" else -1)*int(m.group(2)) if m else 0
 elif label in offsets: offset=offsets[label]
 else: raise ValueError(f"المنطقة الزمنية غير مدعومة بأمان: {label}")
 source_tz=timezone(timedelta(hours=offset))
 if not mp or not realm or not reward or not matches: raise ValueError("بيانات الشظية غير مكتملة")
 times=[]
 for a,b in matches:
  def cv(s):
   h,m,_=map(int,s.split(":")); d=datetime(2000,1,1,h,m,tzinfo=source_tz).astimezone(MECCA)
   return f"{d.hour%12 or 12}:{d.minute:02d} {'ص' if d.hour<12 else 'م'}"
  times.append({"start":cv(a),"end":cv(b),"source_timezone":label})
 return {"exists":True,"status":"مؤكد من مصدر مجتمعي مطابق للتاريخ","world":REALMS[realm],"map":MAPS[mp],"color":"أحمر ❤️" if sec[t]=="Dangerous" else "أسود 🖤","reward":f"{reward} (القيمة كما يعرضها المصدر)","times":times,"route":["ادخل إلى العالم ثم الخريطة الفرعية المحددة؛ لم يوفر المصدر خطوات أدق."],"notes":["راجع خريطة المصدر لتحديد موضع الشظية.","لا توجد ملاحظة إضافية موثقة."]}

def manual(day):
 if not OVERRIDE.exists(): return None
 try:
  x=json.loads(OVERRIDE.read_text(encoding="utf-8"))
  if x.get("date")==day.isoformat() and x.get("confirmed") is True and len(x.get("quests",[]))==4 and isinstance(x.get("shards"),dict): return x
 except Exception: pass
 return None

def load_today():
 day=game_date(); ds=day.isoformat(); x=manual(day)
 if x: return {"date":ds,"status":"مؤكد — إدخال يدوي من الأدمن","method":"manual_override","quests":x["quests"],"shards":x["shards"]}
 qp,qs=cached("quests",QUEST.format(ds),ds); sp,ss=cached("shards",SHARD.format(ds),ds)
 return {"date":ds,"status":"مؤكد بتاريخ المصدر" if qs==ss=="مباشر" else "مؤكد من ذاكرة مؤقتة لنفس التاريخ","method":f"quests={qs}; shards={ss}","quests":parse_quests(qp,day),"shards":parse_shards(sp,day)}

def shard_text(s):
 if not s.get("exists"):
  n="لا يوجد شظايا"
  return [f"🌍 العالم: {n}",f"🗺️ الخريطة: {n}",f"🎨 لون الشظية: {n}",f"🎁 المكافأة: {n}","","⏰ أوقات السقوط – بتوقيت مكة المكرمة",f"1️⃣ {n}",f"2️⃣ {n}",f"3️⃣ {n}","","━━━━━━━━━━━━━━━━━━","🧭 ⫷ طـريـقــة الـوصــــول ⫸","━━━━━━━━━━━━━━━━━━",f"1. {n}",f"2. {n}",f"   🔻 {n}",f"   🔻 {n}"]
 out=[f"🌍 العالم: {s['world']}",f"🗺️ الخريطة: {s['map']}",f"🎨 لون الشظية: {s['color']}",f"🎁 المكافأة: {s['reward']}","","⏰ أوقات السقوط – بتوقيت مكة المكرمة"]
 out += [f"{i}️⃣ {x['start']} → {x['end']}" for i,x in enumerate(s["times"],1)]
 out += ["","━━━━━━━━━━━━━━━━━━","🧭 ⫷ طـريـقــة الـوصــــول ⫸","━━━━━━━━━━━━━━━━━━"]
 out += [f"{i}. {x}" for i,x in enumerate(s.get("route",[]),1)]
 notes=s.get("notes",["لا توجد ملاحظات موثقة."]); out += [f"   🔻 {notes[0]}",f"   🔻 {notes[1] if len(notes)>1 else 'لا توجد ملاحظة إضافية موثقة.'}"]
 return out

def render(d,part="today"):
 out=["✨🖤⫷ المهــــام اليــوميــــة في جميع العوالم ⫸🖤✨","━━━━━━━━━━━━━━━━━━",""]
 if part in ("today","quests"):
  for q in d["quests"]: out += [f"🌟 المهمة {q['number']}⃣",f"➤ ✨ {q['text_ar']}",f"📍 الموقع: {q['location_ar']}",""]
 if part in ("today","shards"):
  if part=="today": out += ["━━━━━━━━━━━━━━━━━━","🖤🔴 ⫷ الشــــظايا اليــــوم ⫸ 🔴🖤","━━━━━━━━━━━━━━━━━━",""]
  out += shard_text(d["shards"])
 out += ["",f"📅 تاريخ اللعبة: {d['date']}",f"🔎 حالة البيانات: {d['status']}"]
 if any(q.get("translation_status","").startswith("تعذرت") for q in d["quests"]): out.append("⚠️ تعذرت الترجمة؛ النص الأصلي محفوظ.")
 return "\n".join(out)

async def answer(u,part):
 try: await u.effective_message.reply_text(render(load_today(),part),disable_web_page_preview=True)
 except Exception as e: await u.effective_message.reply_text(f"غير مؤكّد: لم أستخدم بيانات قديمة ولم أخمّن.\n{e}")
async def today(u,c): await answer(u,"today")
async def quests(u,c): await answer(u,"quests")
async def shards(u,c): await answer(u,"shards")
async def status(u,c):
 try:
  d=load_today(); await u.effective_message.reply_text(f"التاريخ: {d['date']}\nالحالة: {d['status']}\nالجلب: {d['method']}\nالمهام: {len(d['quests'])}\nالشظايا: {d['shards'].get('status','غير مؤكّد')}")
 except Exception as e: await u.effective_message.reply_text(f"غير مؤكّد: {e}")
async def sources(u,c): await u.effective_message.reply_text("\n\n".join(f"{a}\n{b}\n{kind}" for a,b,kind in SOURCES),disable_web_page_preview=True)

def main():
 logging.basicConfig(level=logging.INFO); app=Application.builder().token(os.environ["TG_TOKEN"]).build()
 for n,f in [("today",today),("quests",quests),("shards",shards),("status",status),("sources",sources)]: app.add_handler(CommandHandler(n,f))
 app.run_polling(allowed_updates=Update.ALL_TYPES)
if __name__=="__main__": main()
