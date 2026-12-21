"""Bounded browsing of public internship boards and their visible detail pages."""
import argparse
from datetime import date, datetime
import json
import re
import time

from tools.market_collect import BOARDS, CHINA, allowed, board_url, browser, private_folder, public_url

LISTING = """(() => {
 const items=[...document.querySelectorAll('[class*=STListItemContent]')];
 const text=document.body?.innerText||'';
 return {blocked:/安全验证|访问受限|请完成验证|异常访问/.test(text.slice(0,220)),
  rows:items.slice(0,30).map((el,i)=>[i,el.querySelector('[class*=STJobTitle]')?.innerText,el.innerText.slice(0,340)])};
})()"""
FRESH = 120


def posted(text, today):
    m = re.search(r"(\d{4}-\d\d-\d\d)\s*发布", text)
    if not m:
        return ""
    try:
        return m[1] if 0 <= (today - date.fromisoformat(m[1])).days <= FRESH else ""
    except ValueError:
        return ""


def parse(company, title, url, text, today):
    if not public_url(company, url) or not title or not posted(text, today):
        return None
    title = re.sub(r"[(（]J\d+[)）]$", "", title).strip()
    head, mark, body = text.partition("工作职责")
    if not mark or not title or title not in head or "深圳" not in head or "实习" not in head:
        return None
    if re.search("职位已关闭|停止招聘|已下线|暂停投递|已过期|已截止|已结束", text) or "立即投递" not in body:
        return None
    body = body.split("立即投递", 1)[0].strip()
    if len(body) < 40 or "任职资格" not in body:
        return None
    return dict(company=company, title=title, url=url, location="深圳", label="深圳 · 实习",
                detail=True, published=posted(head, today), body=body[:4800])


def fetch(call, company, maximum):
    start = board_url(company)
    today = datetime.now(CHINA).date()
    packet = dict(company=company, observed=datetime.now(CHINA).isoformat(timespec="seconds"),
                  rows=[], pages=0, errors=[], checked=0)
    def display(script, session=None):
        result = call("Runtime.evaluate", _session=session, expression=script, returnByValue=True,
                      userGesture=session is None)
        return result["result"].get("value")
    def pages():
        return {p['targetId']: p for p in call("Target.getTargets")["targetInfos"] if p['type']=="page"}

    if not allowed(start+"jobs") or not allowed(start+"detail?jobAdId=00000000-0000-0000-0000-000000000000"):
        packet["errors"].append("来源访问规则限制")
        return packet
    call("Page.navigate", url=start+"jobs")
    for _ in range(17):
        time.sleep(.8)
        if display("location.href") != start+"jobs":
            continue
        data = display(LISTING)
        if data and data.get("blocked"):
            packet["errors"].append("需要验证")
            return packet
        if data and data["rows"]:
            break
    else:
        packet["errors"].append("未见可用公开列表")
        return packet
    packet["pages"]=1
    choices = [(i,t,posted(text,today)) for i,t,text in data['rows']
               if t and '深圳' in text and '实习' in text and posted(text,today)]
    for i, title, day in sorted(choices, key=lambda x:x[2], reverse=True)[:maximum]:
        before = pages()
        if display("location.href") != start+"jobs":
            break
        selector = "document.querySelectorAll('[class*=STListItemContent]')["+str(int(i))+"]"
        click = "(()=>{const el="+selector+"?.querySelector('[class*=STJobTitle] span');if(el?.innerText!=="+json.dumps(title)+")return false;el.click();return true})()"
        if not display(click):
            continue
        target = None
        try:
            for _ in range(10):
                time.sleep(.35)
                new = [p for k,p in pages().items() if k not in before and public_url(company,p["url"])]
                if new:
                    target=new[0]["targetId"]
                    break
            if not target:
                packet["errors"].append("未获得可核实的详情链接")
                break
            packet["checked"]+=1
            sid = call("Target.attachToTarget",targetId=target,flatten=True)["sessionId"]
            for _ in range(13):
                time.sleep(.75)
                response = display("[location.href,document.body?.innerText?.slice(0,9000)||'']",sid)
                if not response:
                    continue
                url, text = response
                if re.search("安全验证|访问受限|请完成验证|异常访问", text[:220]):
                    packet["errors"].append("详情需验证")
                    return packet
                if "立即投递" in text:
                    item = parse(company,title,url,text,today)
                    if item and item["published"]==day:
                        packet["rows"].append(item)
                    break
        finally:
            if target:
                call("Target.closeTarget",targetId=target)
        time.sleep(2)
    return packet


def collect_boards(folder, names=BOARDS, maximum=7):
    folder.mkdir(exist_ok=False)
    names = list(names)
    with browser(folder) as call:
        for i, name in enumerate(names, 1):
            print(f"  补充企业 {i}/{len(names)} · {name}，正在核验…", flush=True)
            try:
                packet = fetch(call, name, maximum)
            except (RuntimeError, TimeoutError, OSError, ValueError) as exc:
                print(f"  暂未取得 {name} 的结果，继续下一家。", type(exc).__name__, flush=True)
                continue
            (folder/(name+".json")).write_text(json.dumps(packet,ensure_ascii=False),"utf8")
            print(f"  已检查 {packet['checked']} 条，找到 {len(packet['rows'])} 条。", *packet["errors"], flush=True)
            time.sleep(1.5)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--batch",required=True)
    parser.add_argument("--only",nargs="+",choices=list(BOARDS))
    options=parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,40}",options.batch):
        parser.error("请使用新的批次名")
    collect_boards(private_folder()/options.batch, options.only or BOARDS)
