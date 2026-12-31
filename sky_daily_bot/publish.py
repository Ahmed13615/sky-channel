import os,requests
from bot import load_today,render
def main():
 r=requests.post("https://api.telegram.org/bot"+os.environ["TG_TOKEN"]+"/sendMessage",json={"chat_id":os.environ["TG_CHANNEL"],"text":render(load_today()),"disable_web_page_preview":True},timeout=30)
 r.raise_for_status()
 if not r.json().get("ok"): raise RuntimeError(r.text)
if __name__=="__main__": main()
