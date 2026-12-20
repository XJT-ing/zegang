"""Produce an isolated static site from an explicit allow-list. No snapshots or personal inputs."""
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path

from tools.demo_feed import build, SCOPE

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "workbench"
SITE = ROOT / "results" / "classroom"
FILES = {"style.css", "bay.svg", "flow.js", "diagnosis.js", "evidence.js", "journey.js", "browser.js", "documents.js", "app.js", "index.html"}
POLICY = ("default-src 'self'; connect-src 'none'; img-src 'self' data:; style-src 'self'; "
          "script-src 'self'; object-src 'none'; form-action 'none'; base-uri 'none'; frame-src 'none'; worker-src 'self' blob:")


def local_reader():
    # No third-party CDN or runtime dependency, including under file URLs.
    data = (ROOT / "vendor" / "pdfjs" / "reader.js.gz").read_bytes()
    if sha256(data).hexdigest() != "2c477819310dfa740ec5b82e890409eba56afd5d3e270c18f9a36e97cf88809f":
        raise ValueError("离线 PDF 组件与核验版本不符")
    source = (SOURCE / "resume_import.js").read_text("utf-8")
    if source.count("__ZEGANG_PDFJS_GZIP__") != 1:
        raise ValueError("缺少唯一的 PDF 组件插入位置")
    return source.replace("__ZEGANG_PDFJS_GZIP__", b64encode(data).decode("ascii"))


def bundle(market=None):
    if market is None:
        feed, stats = build()
        if feed["scope"] != SCOPE or any(j['url'] or j["source"] != "demo" for j in feed["jobs"]):
            raise ValueError("只发布自编体验数据")
    else:
        if market["scope"] not in {"public-listings-v1","practice-v2"} or not market["jobs"]:
            raise ValueError("缺少离线岗位索引")
        feed, stats = market, {"count":len(market["jobs"])}
    output = {name: (SOURCE / name).read_text("utf-8") for name in FILES}
    output["catalog.js"] = "globalThis.DEMO_FEED=" + json.dumps(feed, ensure_ascii=False, separators=(",", ":")) + ";\n"
    output["browser.js"] = local_reader() + "\n" + output["browser.js"]
    app = output["app.js"]
    output["app.js"] = app[:app.index("async function api(")] + "const api=window.ZeGangDemo;\n" + app[app.index("function act("):]
    if any(x in "".join(output.values()) for x in ("/api/", "fetch(", "XMLHttpRequest", "sendBeacon", "indexedDB", "127.0.0.1")):
        raise ValueError("体验包包含未授权接口或存储")
    # Opt-in job tracking is the only persistent client data. Never store CVs or drafts.
    if any("localStorage" in text for key, text in output.items() if key != "journey.js"):
        raise ValueError("工作台存储范围越界")
    head = '<meta charset="UTF-8">'
    page = output["index.html"].replace(head, head + '\n<meta http-equiv="Content-Security-Policy" content="' + POLICY + '">')
    script = '<script src="/app.js" defer></script>'
    assert page.count(script) == 1
    output["index.html"] = page.replace(script, "".join(
        f'<script src="/{name}.js" defer></script>' for name in ("catalog", "browser", "app")
    )).replace("正在打开本地岗位库", "正在准备体验岗位" if market is None else "正在读取岗位目录")
    return output, stats


def publish_files():
    output, stats = bundle()
    target = SITE / "dist"
    if target.resolve() != target or SITE.resolve() != SITE:
        raise ValueError("发布目录不能是链接")
    target.mkdir(exist_ok=True, parents=True)
    for path in target.iterdir():
        if path.name not in output or not path.is_file() or path.resolve() != path:
            raise ValueError("存在非发布文件或链接")
    for name, code in output.items():
        (target / name).write_bytes(code.encode("utf-8"))
    return stats


if __name__ == "__main__":
    print(publish_files())
