"""Optional second pass. Verify selected public job pages and collect requirements left off list cards."""
from datetime import datetime
from pathlib import Path
import argparse
import json
import re
import time

from tools.market_collect import browser, public_url, allowed, private_folder, CHINA, SOURCES
from tools.market_snapshot import category, facts, CURRENT, read_snapshot


def verify(call, row):
    call("Page.navigate", url=row["url"])
    for _ in range(14):
        time.sleep(.75)
        try:
            result = call("Runtime.evaluate", returnByValue=True, expression=
                          "[location.origin+location.pathname,document.body?.innerText?.slice(0,9000)||'']")["result"]
        except RuntimeError:
            continue  # The previous page may still be unloading.
        if "value" not in result:
            continue
        url, text = result["value"]
        if url != row["url"]:
            continue
        if re.search("请完成验证|验证码登录|访问受限|安全验证", text[:160]):
            return "blocked"
        if re.search("该职位已下线|职位已关闭|该职位已停止招聘|该职位已失效|该岗位已下线", text[:500]):
            return "closed"
        if row["title"] not in text or "投递" not in text:
            continue
        tail = text.split(row["title"],1)[1]
        if "深圳" not in tail[:120] or "实习" not in tail[:120]+row["title"]:
            continue
        body = re.split("立即投递|投递简历|相似职位|推荐职位|职位推荐|分享职位|\\n投递", tail)[0]
        if len(body)>60 and re.search("职责|描述|要求|资格",body):
            row["body"] = body[:4800]
            row["detail"] = True
            return "confirmed"
    return "unverified"


def enhance(paths, dest, maximum):
    packets = {}
    for folder in paths:
        for f in sorted(folder.glob("*.json")):
            packet = json.loads(f.read_text("utf8"))
            co = packet["company"]
            if co not in SOURCES or any(row["company"] != co for row in packet["rows"]):
                raise ValueError("待核实的企业来源不匹配")
            if co not in packets or packet["rows"]:
                packets[co] = packet
    dest.mkdir(exist_ok=False)
    def write(co):
        (dest/(co+".json")).write_text(json.dumps(packets[co],ensure_ascii=False),"utf8")
    known = {j["url"] for j in read_snapshot()["jobs"] if j["detail"]} if CURRENT.exists() else set()
    def priority(item):
        field = category(item["title"])
        return (item["url"] in known, 0 if field in ("硬件与嵌入式", "视觉与影像", "机器人与感知", "数据分析") else
                1 if not facts(item["body"]) else 2, len(facts(item["body"])))
    rows = []
    for co,p in packets.items():
        write(co)
        rows.extend(p["rows"])
    selected = sorted(rows, key=priority)[:maximum]
    print(f"  列表共 {len(rows)} 条，本轮逐条核验 {len(selected)} 条。每条需要等待网页加载，请勿重复启动。", flush=True)
    if not selected:
        return
    labels = {"confirmed": "详情已核对", "unverified": "暂未核实详情",
              "closed": "原站已关闭", "blocked": "访问受限，跳过该来源"}
    policy = {}
    confirmed = skipped = 0
    with browser(dest) as call:
        for i,row in enumerate(selected, 1):
            co = row["company"]
            if not public_url(co,row["url"]):
                raise ValueError("原站不符")
            if co not in policy:
                try:
                    policy[co] = allowed(row["url"])
                except OSError:
                    policy[co] = False
            if not policy[co]:
                skipped += 1
                print(f"  详情 {i}/{len(selected)} · {co} · 来源访问受限，已跳过", flush=True)
                continue
            try:
                state = verify(call, row)
            except (RuntimeError, TimeoutError, OSError):
                state = "unverified"
            if state == "blocked":
                policy[co] = False
            if state == "closed":
                packets[co]["rows"].remove(row)
                packets[co].setdefault("closed",[]).append("m"+row["url"].split("/")[-2])
            write(co)
            confirmed += int(state == "confirmed")
            print(f"  详情 {i}/{len(selected)} · {co} · {labels[state]}", flush=True)
            time.sleep(2.2)
    print(f"  详情核对完成，确认 {confirmed} 条，跳过 {skipped} 条。", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch",nargs="+",required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=40)
    opt = ap.parse_args()
    if not all(re.fullmatch("[a-zA-Z0-9_-]{3,40}", name) for name in opt.batch+[opt.out]) or not 1 <= opt.limit <= 400:
        ap.error("请检查批次名称和数量")
    root = private_folder()
    paths = [root/b for b in opt.batch]
    if any(p.resolve()!=p for p in paths):
        ap.error("目录不能是链接")
    enhance(paths,root/opt.out,opt.limit)
