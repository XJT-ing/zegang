"""Read visible public employer listings. No private APIs, sign-in, résumé or application."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import time
import urllib.request
from urllib.robotparser import RobotFileParser
from urllib.parse import urlsplit, urlencode
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager

from websockets.sync.client import connect
import requests

CHINA = timezone(timedelta(hours=8))
SOURCES = {
    "影石创新": ("arashivision.jobs.feishu.cn/campus", "7652669792650037542", 11),
    "拓竹科技": ("bambulab.jobs.feishu.cn/campus", "", 5),
    "小鹏集团": ("xiaopeng.jobs.feishu.cn/campus", "", 3),
    "雷鸟创新": ("leiniao-ibg.jobs.feishu.cn/index", "", 3),
    "字节跳动": ("jobs.bytedance.com/campus", "7194661644654577981", 6),
    "蓝禾": ("lanhevip.jobs.feishu.cn/index", "", 2),
    "深势科技": ("dptechnology.jobs.feishu.cn/index", "", 2),
    "创梦天地": ("idreamsky.jobs.feishu.cn/index", "", 2),
    "智元机器人": ("agirobot.jobs.feishu.cn/internrecruitment", "", 3),
    "自变量机器人": ("x2-robot.jobs.feishu.cn/912130", "", 5),
    "安克创新": ("anker-in.jobs.feishu.cn/campushirecn", "", 4),
    "蔚来": ("nio.jobs.feishu.cn/campus", "", 2),
    "美图": ("meitu.jobs.feishu.cn/index", "", 2),
    "水滴": ("wdh.jobs.feishu.cn/index", "", 2),
    "老虎国际": ("tigertech.jobs.feishu.cn/index", "", 2),
    "行云集团": ("xingyun.jobs.feishu.cn/index", "", 2),
    "中手游": ("vop2mwhhcp.jobs.feishu.cn/index", "", 2),
    "中科创达": ("thundersoft.jobs.feishu.cn/campus", "", 2),
    "国民技术": ("nsingtech.jobs.feishu.cn/campus", "", 2),
    "深知未来": ("aez5tpi4f5.jobs.feishu.cn/index", "", 2),
}


BOARDS = {
    "IDEA数字经济研究院": "idea", "深圳人工智能与机器人研究院": "airs",
    "普渡机器人": "pudutech", "卧安机器人": "woanhome", "越疆科技": "dobot",
    "星海图": "galaxea", "万兴科技": "wondersharecampus", "绿米联创": "aqara",
    "灵明光子": "adaps-ph", "极光": "jiguang", "广和通": "fibocom",
    "国信证券": "guosen", "华大集团": "genomics", "奥拓电子": "aoto", "优必选": "ubtrobot",
    "中金公司": "cicc", "锐明技术": "streamax", "深圳先进技术研究院": "siat",
    "深圳市国微电子": "szssmec1", "摩尔线程": "mthreads", "深圳城安院": "szsti",
}


def board_url(company):
    return f"https://{BOARDS[company]}.zhiye.com/intern/"


def search_page(company, page):
    base, project, _ = SOURCES[company]
    return "https://" + base + "/position?" + urlencode(dict(
        keywords="" if project else "实习", category="", location="CT_128", project=project,
        type="", job_hot_flag="", current=page, limit=10, functionCategory="", tag=""))


def public_url(company, url):
    if company in BOARDS:
        return bool(re.fullmatch(re.escape(board_url(company) + "detail?jobAdId=") +
                                 r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", url))
    if company not in SOURCES:
        return False
    base = SOURCES[company][0]
    return bool(re.fullmatch(re.escape("https://" + base) + r"/position/\d{12,24}/detail", url))


def market_key(company, url):
    if not public_url(company, url):
        raise ValueError("来源或职位编号不正确")
    if company in BOARDS:
        return "m91" + str(int.from_bytes(sha256(url.encode()).digest()[:8], "big")).zfill(20)
    return "m" + url.split("/")[-2]


def allowed(url):
    policy_url = "https://" + urlsplit(url).netloc + "/robots.txt"
    res = requests.get(policy_url, timeout=10, allow_redirects=False)
    if res.status_code in (404, 410):
        return True
    if res.status_code != 200:
        return False
    policy = RobotFileParser()
    policy.parse(res.text.splitlines())
    return policy.can_fetch("*", url)


LOCAL_SCRATCH = Path(__file__).resolve().parents[1] / "Dataset" / "market" / ".refresh"


def private_folder():
    path = Path(os.environ["TEMP"]).absolute()
    local_run = path.parent == LOCAL_SCRATCH and re.fullmatch(r"zegang_refresh_[a-f0-9]{32}", path.name)
    if path.resolve() != path or (Path(r"D:\AI\temp") not in path.parents and not local_run):
        raise ValueError("请先将 TEMP 设为 D 盘指定临时目录下的独立任务子目录")
    path.mkdir(exist_ok=True, parents=True)
    return path


@contextmanager
def browser(folder):
    # Dedicated empty profile. Keep cookies, downloads and caches out of normal Edge.
    profile = folder / "profile"
    profile.mkdir()
    exe = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    env = os.environ.copy()
    for key in ["LOCALAPPDATA", "USERPROFILE", "APPDATA", "HOME", "XDG_CONFIG_HOME"]:
        env[key] = str(profile)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = [str(exe), "--headless=new", "--remote-debugging-address=127.0.0.1",
            f"--remote-debugging-port={port}", "--disable-background-networking", "--disable-extensions",
            "--disable-sync", "--disable-breakpad", "--disable-crash-reporter", "--no-first-run",
            "--no-default-browser-check", "--disable-gpu", "--disable-component-update",
            "--disable-default-apps", "--disable-features=OptimizationHints,MediaRouter",
            f"--user-data-dir={folder}/test-profile", f"--disk-cache-dir={folder}/cache",
            f"--crash-dumps-dir={profile}/crashes", "about:blank"]
    proc = subprocess.Popen(args, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                            stdout=subprocess.DEVNULL, stderr=(folder/"edge.log").open("wb"))
    try:
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(60):
            try:
                with local.open(f"http://127.0.0.1:{port}/json/list", timeout=.5) as reply:
                    pages = json.load(reply)
                address = next(x["webSocketDebuggerUrl"] for x in pages if x["type"] == "page")
                break
            except (OSError, StopIteration):
                time.sleep(.2)
        else:
            raise RuntimeError(f"{exe.name} 无法启动，返回码 {proc.poll()}")
        with connect(address, proxy=None, open_timeout=10, max_size=8_000_000) as ws:
            serial = 0

            def call(method, _session=None, **params):
                nonlocal serial
                serial += 1
                request = dict(id=serial, method=method, params=params)
                if _session:
                    request["sessionId"] = _session
                ws.send(json.dumps(request))
                while True:
                    answer = json.loads(ws.recv(timeout=25))
                    if answer.get("id") == serial:
                        if "error" in answer:
                            raise RuntimeError("浏览器读取失败")
                        return answer["result"]

            yield call
            call("Browser.close")
    finally:
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=8)


# Only the title, position labels and visible description in each search-result link.
CARDS = """(()=>{
const a=Array.from(document.links).filter(el=>el.getBoundingClientRect().width&&el.pathname.endsWith('/detail'));
const t=document.body?.innerText||'';
return {url:location.href, count:t.match(/开启新的工作[（(](\\d+)/)?.[1],
 blocked:/访问受限|安全验证|请完成验证|需要登录后|异常访问|access denied/i.test(t.slice(0,180)),
 selected:document.querySelector('.atsx-pagination-item-active')?.innerText,
 items:a.slice(0,10).map(el=>[el.origin+el.pathname,el.innerText.slice(0,5000)])}})()"""


def page_cards(call, company, page):
    url = search_page(company, page)
    call("Page.navigate", url=url)
    deadline = time.monotonic() + 16
    while time.monotonic() < deadline:
        time.sleep(.65)
        try:
            obj = call("Runtime.evaluate", expression=CARDS, returnByValue=True)["result"].get("value")
        except RuntimeError:
            continue
        if not obj or obj["url"].split("?")[0] != url.split("?")[0]:
            continue
        if obj.get("blocked"):
            raise ValueError("原站要求验证，停止")
        if obj.get("selected") and obj["selected"] != str(page):
            continue
        if obj.get("items") or (obj.get("count") == "0" and time.monotonic() > deadline - 2):
            return obj
    raise ValueError("列表未返回可读岗位")


def extract_row(company, url, content):
    lines = [s.strip() for s in content.splitlines() if s.strip()]
    if len(lines) < 3 or not public_url(company, url):
        return None
    title, meta = lines[:2]
    if not 2 <= len(title) <= 100 or "深圳" not in meta or "实习" not in meta + title:
        return None
    if re.search("停止招聘|已下线|已结束|停止投递|已过期|已截止", content):
        return None
    return dict(title=title, company=company, url=url, location="深圳",
                body="\n".join(lines[2:]), label=meta[:90])


def collect(dest, names):
    dest.mkdir(exist_ok=False)
    names = list(names)
    with browser(dest) as call:
        for i, company in enumerate(names, 1):
            print(f"  企业 {i}/{len(names)} · {company}，正在读取岗位列表…", flush=True)
            rows, errors, pages, total = {}, [], 0, None
            try:
                if not allowed(search_page(company, 1)):
                    raise ValueError("原站访问策略不允许或不明确")
                for page in range(1, SOURCES[company][2]+1):
                    obj = page_cards(call, company, page)
                    total = int(obj["count"]) if obj.get("count") else None
                    if not obj["items"]:
                        errors.append("页面为空，保留上次批次")
                        break
                    for url, content in obj["items"]:
                        row = extract_row(company, url, content)
                        if row:
                            rows[row["url"]] = row
                    pages += 1
                    if not rows and page == 1:
                        errors.append("没有匹配深圳实习的可读卡片")
                    if len(obj["items"]) < 10 or (total and page*10 >= total):
                        break
                    time.sleep(2.5)
            except (OSError, ValueError, RuntimeError, requests.RequestException) as exc:
                errors.append(str(exc)[:130])
            observed = datetime.now(CHINA).isoformat(timespec="seconds")
            packet = dict(company=company, observed=observed, pages=pages, total=total,
                          errors=errors, rows=list(rows.values()))
            (dest / (company + ".json")).write_text(json.dumps(packet, ensure_ascii=False), "utf8")
            print(f"  读取 {pages} 页，找到 {len(rows)} 条深圳实习线索。", *errors, flush=True)
            time.sleep(1.5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", required=True)
    parser.add_argument("--only", nargs="+", choices=list(SOURCES))
    opts = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,40}", opts.batch):
        parser.error("请指定新的批次名")
    collect(private_folder() / opts.batch, opts.only or list(SOURCES))
