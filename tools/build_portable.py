"""Reproducible local HTML and static hosting archive. No credentials, accounts or application backend."""
import argparse
from base64 import b64encode
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipInfo, ZIP_DEFLATED, ZipFile

from tools.build_demo import bundle, POLICY, ROOT

PACKAGE = ROOT/"results"/"release"
OFFLINE = ROOT/"择岗.html"
ZIP = PACKAGE/"择岗_国内静态部署包.zip"


def sha(source):
    return "'sha256-"+b64encode(hashlib.sha256(source.encode()).digest()).decode()+"'"


def single(files):
    page = files["index.html"]
    css = files["style.css"]
    page = page.replace('<link rel="stylesheet" href="/style.css">', '<style>'+css+'</style>')
    def inline(name):
        script = files[name]
        if name == "app.js" and '"scope":"public-listings-v1"' in files['catalog.js']:
            script += "\n" + (ROOT/"workbench"/"pages_client.js").read_text("utf8")
        if re.search(r"</script", script, re.I):
            raise ValueError("不安全的内嵌脚本结束符")
        return '<script>'+script+'</script>'

    names = re.findall(r'<script src="/([\w.]+)" defer></script>',page)
    if set(names) != {n for n in files if n.endswith(".js")}:
        raise ValueError("脚本清单与 HTML 不匹配")
    page = re.sub(r'<script src="/([\w.]+)" defer></script>',"",page)
    scripts = "".join(inline(name) for name in names)
    page = page.replace("</body>",scripts+"</body>")
    svg = b64encode(files["bay.svg"].encode()).decode()
    page = page.replace('src="/bay.svg"', 'src="data:image/svg+xml;base64,'+svg+'"')
    # /bay.svg also occurs inside app.js templates, so hash the final, inline script bytes.
    hashes = [sha(t) for t in re.findall(r"<script>(.*?)</script>", page, re.S)]
    policy = POLICY.replace("script-src 'self'", "script-src "+" ".join(hashes)).replace("style-src 'self'", "style-src "+sha(css))
    return page.replace(POLICY,policy+"; worker-src 'self'")


def classroom():
    # A separate, publishable exercise. No real job feed, learned weights or personal data.
    from tools.demo_feed import build
    from tools.market_snapshot import facts, category, dictionary
    doc, _ = build()
    doc["scope"] = "practice-v2"
    doc["exampleOnly"] = True
    doc["dictionary"] = dictionary()
    for j in doc["jobs"]:
        assert j["source"]=="demo" and not j["url"]
        j.update(source="market", exampleOnly=True, category=category(j["title"]),
                 id="m90"+str(int(hashlib.sha256(j["id"].encode()).hexdigest()[:12],16)).zfill(17),
                 end="", months=0, detail=True, published="", required=facts(j["requirements"]),
                 skills=facts(j["description"]+j["requirements"]), bonus=[])
    return doc


def archive(files, target):
    for name in ("index.html", "app.js", "style.css"):
        files[name] = files[name].replace('"/bay.svg"', '"./bay.svg"').replace('src="/','src="./').replace('href="/style.css"', 'href="./style.css"')
    with ZipFile(target,"w") as z:
        for name, payload in sorted(files.items()):
            info = ZipInfo(name, (2026,1,1,0,0,0))
            info.external_attr = 0o100644 << 16
            z.writestr(info, payload.encode("utf8"),compress_type=ZIP_DEFLATED)
    with ZipFile(target) as z:
        if z.testzip() or set(z.namelist()) != set(files):
            raise ValueError("部署包校验失败")


def embedded_feed():
    """Read just the inert, public JSON already in the checkout. No JavaScript execution."""
    page = (ROOT/"docs"/"index.html").read_text("utf8")
    marker = "<script>globalThis.DEMO_FEED="
    if page.count(marker) != 1:
        raise ValueError("没有找到唯一的公开岗位数据。")
    data, _ = json.JSONDecoder().raw_decode(page.split(marker,1)[1])
    if data.get("scope") != "public-listings-v1" or len(data["jobs"]) != len(data["model"]["rows"]):
        raise ValueError("公开岗位数据或模型不完整。")
    return data


def render(feed):
    files, _ = bundle(feed)
    html = single(files)
    for word in ("jobszu.jysd.com", "模拟面试", "chatgpt.site","/api/", "file://", "localhost", "127.0.0.1", "access_token="):
        if word in html:
            raise ValueError("检测到非发布内容")
    return files,html.encode("utf8")


def write_pages(data):
    page = ROOT/"docs"/"index.html"
    page.parent.mkdir(exist_ok=True)
    OFFLINE.write_bytes(data)
    page.write_bytes(data)
    return page


def package():
    from tools.diagnosis_model import public_feed, evaluate
    feed = public_feed()
    files, data = render(feed)
    school, _ = bundle(classroom())
    report = evaluate(feed)
    PACKAGE.mkdir(parents=True, exist_ok=True)
    archive(files, ZIP)
    demo = PACKAGE/"择岗_课堂演示部署包.zip"
    archive(school, demo)
    page = write_pages(data)
    report["date"] = feed["as_of"]
    report["sha256"] = {f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (OFFLINE,ZIP,demo)}
    report["pages"] = {"index.html":report["sha256"][OFFLINE.name],
                     "sw.js":hashlib.sha256((page.parent/"sw.js").read_bytes()).hexdigest()}
    (PACKAGE/"verification.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(report)
    print(f"已生成 {OFFLINE.name}，{report['jobs']} 岗，版本 {report['version']}。请保存草稿后重新打开页面。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-page", action="store_true", help="从公开版内置岗位重建网页，无需训练集和历史模型")
    if parser.parse_args().from_page:
        data = embedded_feed()
        write_pages(render(data)[1])
        print("已按公开快照重建两个入口",data["version"],len(data["jobs"]))
    else:
        package()
