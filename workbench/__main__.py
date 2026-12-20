"""Local, stateless HTTP adapter for the job desk. No project-directory server."""
from __future__ import annotations

import argparse
from functools import partial
import io
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import socket
import time
from urllib.parse import urlsplit
import webbrowser
import zipfile

STATIC = Path(__file__).resolve().parent
ASSETS = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/bay.svg": ("bay.svg", "image/svg+xml"),
          "/documents.js": ("documents.js", "text/javascript"), "/journey.js": ("journey.js", "text/javascript"), "/evidence.js": ("evidence.js", "text/javascript"),
          "/diagnosis.js": ("diagnosis.js", "text/javascript"),
          "/practice": ("../extension/tests/jobs.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/flow.js": ("flow.js", "text/javascript")}
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_FILE = 8 * 1024 * 1024


def configure():
    logging.getLogger("pypdf").setLevel(logging.CRITICAL + 1)
    if os.name == "nt":
        root = Path(r"D:\AI\temp")
        folder = Path(os.getenv("TEMP") or root).resolve()
        if root not in folder.parents:
            folder = root / "jobmatch_workbench"
        if root.resolve() != root or folder.resolve() != folder:
            raise RuntimeError("请检查 D 盘临时目录是否被重定向。")
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("TEMP", "TMP", "TMPDIR", "XDG_CACHE_HOME", "JOBLIB_TEMP_FOLDER",
                     "PYTHONPYCACHEPREFIX", "MPLCONFIGDIR", "NUMBA_CACHE_DIR"):
            os.environ[name] = str(folder)
    for name in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ.setdefault(name, "2")


def context(*, policy="v2", current=False):
    from tools.build_job_preview import load_snapshot
    from .matcher import AS_OF, Ranker, skill_terms
    from .transfer import optional_ranker

    data = load_snapshot()
    keys = ("group", "company", "title", "location", "url", "seen", "end",
            "description", "requirements", "skills")
    jobs = [dict(zip(keys, row, strict=True), id=f"c{i}", source="campus")
            for i, row in enumerate(data.pop("jobs"))]
    shared, message = optional_ranker()
    ranker = Ranker(jobs, shared, policy=policy)
    if current:
        from tools.market_snapshot import CURRENT, CHINA
        from datetime import datetime, timedelta
        if CURRENT.exists() and shared:
            from tools.diagnosis_model import public_feed
            market = public_feed()
            today = datetime.now(CHINA).date()
            cutoff = (today - timedelta(days=market["ttl"])).isoformat()
            active = [dict(j, group=j["id"]) for j in market["jobs"] if j["seen"] > cutoff
                      and (not j["end"] or j["end"] >= today.isoformat())]
            ranker.market = Ranker(active, shared, policy=policy)
            data["market"] = market
    return dict(data, records=len(jobs), aliases=skill_terms(), model=shared.version if shared else "",
                example=(STATIC / "sample.txt").read_text(encoding="utf8").strip(),
                model_message=message, as_of=AS_OF.isoformat()), ranker


def string(value, limit, required=False):
    if (not isinstance(value, str) or len(value) > limit
            or (required and not value.strip()) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value)):
        raise ValueError(f"请检查必填项、异常字符或文本长度（上限 {limit} 字）。")
    value.encode("utf8")
    return value.strip()


def inputs(obj):
    from .matcher import METHODS

    prefs = obj["preferences"]
    if (not isinstance(prefs, dict) or prefs.get("mode") not in ("smart", "strict")
            or prefs.get("source") not in ("all", "import", "campus", "market")
            or prefs.get("degree") not in ("", "大专", "本科", "硕士", "博士")
            or type(prefs.get("days")) is not int or not 0 <= prefs["days"] <= 7
            or type(prefs.get("year", 0)) is not int
            or type(prefs.get("months", 0)) is not int or not 0 <= prefs.get("months", 0) <= 12
            or (prefs.get("year") and not 2000 <= prefs["year"] <= 2099)):
        raise ValueError("请重新选择筛选条件。")
    p = {key: prefs[key] for key in ("days", "source", "mode", "degree")}
    p.update(direction=string(prefs["direction"], 120), city=string(prefs["city"], 80))
    p["year"] = prefs.get("year", 0)
    p["months"] = prefs.get("months", 0)
    facts = prefs.get("facts", [])
    if not isinstance(facts, list) or len(facts) > 12:
        raise ValueError("请检查已确认的补充经历。")
    p["facts"] = []
    for fact in facts:
        if (not isinstance(fact, dict) or not isinstance(fact.get("id"), str)
                or not re.fullmatch(r"(?:[cu]\d{1,10}|m\d{12,24})", fact["id"])):
            raise ValueError("补充经历须关联具体岗位。")
        p["facts"].append(dict(id=fact["id"], text=string(fact["text"], 1000, True)))
    resume = string(obj.get("resume", ""), 40000)
    if not (resume or p["direction"] or p["city"] or p["degree"] or p["days"] or p["year"]
            or p["source"] == "market" or (p["source"] == "import" and obj.get("imported"))):
        raise ValueError("请填写一个求职条件，或添加简历。")
    p["strategy"] = prefs.get("strategy", "default")
    if p["strategy"] not in ("default", *METHODS):
        raise ValueError("请选择有效的排序方法。")
    lines = prefs.get("experience_lines")
    if lines is not None:
        count = resume.count("\n") + 1
        if (not isinstance(lines, list) or len(lines) > count
                or any(type(i) is not int or not 0 <= i < count for i in lines)
                or lines != sorted(set(lines))):
            raise ValueError("请重新勾选简历中的经历原句。")
        p["experience_lines"] = lines
    jobs = obj["imported"]
    if not isinstance(jobs, list) or len(jobs) > 100:
        raise ValueError("一次最多导入 100 个岗位。")
    imported = []
    known = set()
    for item in jobs:
        ident = string(item["id"], 12)
        if not re.fullmatch(r"u\d+", ident) or ident in known:
            raise ValueError("导入的岗位编号不正确。")
        known.add(ident)
        job = {k: string(item.get(k, ""), cap, k == "title") for k, cap in (
            ("title", 200), ("company", 200), ("location", 200), ("url", 2000),
            ("description", 12000), ("requirements", 12000))}
        url = urlsplit(job["url"])
        if job["url"] and (url.scheme not in ("https", "http") or not url.hostname or url.username is not None):
            raise ValueError("请检查岗位来源链接。")
        imported.append(dict(job, id=ident, group=ident, source="import", seen="", end="", skills=[]))
    return resume, p, imported


def export(obj):
    from .resume import make_docx

    variants = obj["variants"]
    if not isinstance(variants, list) or not 1 <= len(variants) <= 3:
        raise ValueError("请选 1 至 3 个版本导出。")
    files = {}
    for i, version in enumerate(variants, 1):
        if version["confirmed"] is not True:
            raise ValueError("请先逐份核对简历。")
        title = string(version["title"], 200, True)
        company = string(version["company"], 200)
        facts = version["highlights"]
        if not isinstance(facts, list) or len(facts) > 20:
            raise ValueError("每份最多 20 条补充经历。")
        content = make_docx(string(version["text"], 40000, True), title, company,
                            [string(f, 1000, True) for f in facts])
        name = re.sub(r'[^\w.()（）-]+', "_", f"{company}_{title}")[:80]
        files[f"{i:02d}_{name}.docx"] = content
    if len(files) == 1:
        return DOCX, next(iter(files.values()))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return "application/zip", buffer.getvalue()


class DeskHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, catalog, ranker, **kwargs):
        self.catalog = catalog
        self.ranker = ranker
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass  # No paths, request bodies or attached filenames in logs.

    def reply(self, mime, content, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; base-uri 'none'; object-src 'none'; "
                         "frame-ancestors 'none'; form-action 'none'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(content)

    def respond(self, payload, status=200):
        self.reply("application/json; charset=utf-8",
                   json.dumps(payload, ensure_ascii=False, allow_nan=False).encode(), status)

    def allowed(self, post=False):
        host = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get("Host") == host and (
            not post or (self.headers.get("Origin") == f"http://{host}"
                         and self.headers.get("X-Jobdesk") == "local"))

    def do_GET(self):
        if not self.allowed():
            return self.respond({"error": "仅限本机。"}, 403)
        if self.path == "/api/catalog":
            return self.respond(self.catalog)
        if self.path in ASSETS:
            name, mime = ASSETS[self.path]
            return self.reply(mime + "; charset=utf-8", (STATIC / name).read_bytes())
        return self.respond({"error": "无此内容。"}, 404)

    def do_POST(self):
        if not self.allowed(post=True):
            # Closing with unread POST bytes can reset the connection on
            # Windows before the browser receives the denial. Send 403 first,
            # then discard bounded input without parsing, logging or routing it.
            self.close_connection = True
            try:
                self.respond({"error": "请在工作台操作。"}, 403)
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                remaining = min(MAX_FILE, int(self.headers.get("Content-Length", "0")))
                deadline = time.monotonic() + .5
                while remaining > 0 and time.monotonic() < deadline:
                    self.connection.settimeout(.1)
                    chunk = self.rfile.read1(min(remaining, 65536))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except (ValueError, OSError):
                pass
            return
        try:
            self.connection.settimeout(30)
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 < size <= MAX_FILE or self.headers.get("Transfer-Encoding"):
                return self.respond({"error": "请选择非空文件，单次不超过 8 MB。"}, 413)
            raw = self.rfile.read(size)
            if self.path == "/api/resume":
                from .resume import extract_resume
                ext = self.headers.get("X-Format", "")
                if ext not in ("pdf", "docx", "txt"):
                    raise ValueError("仅支持 PDF、DOCX 和 TXT。")
                return self.respond({"text": extract_resume(raw, "resume." + ext)})
            obj = json.loads(raw.decode())
            if self.path == "/api/intent":
                from .conditions import parse_intent
                return self.respond(parse_intent(string(obj["text"], 400, True)))
            if self.path == "/api/search":
                resume, prefs, imported = inputs(obj)
                if prefs["source"] == "market":
                    if not hasattr(self.ranker, "market"):
                        raise ValueError("未安装近期岗位索引。")
                    result = self.ranker.market.search(resume, prefs, [], limit=max(500, len(self.ranker.market.entries)))
                    for j in result["jobs"]:
                        if j.get("conditions"):
                            j["conditions"] = dict(j["info"], status=j["conditions"]["status"])
                    return self.respond(result)
                return self.respond(self.ranker.search(resume, prefs, imported, limit=100))
            if self.path == "/api/export":
                return self.reply(*export(obj))
            return self.respond({"error": "无此操作。"}, 404)
        except (KeyError, TypeError, UnicodeError, AttributeError, json.JSONDecodeError, RecursionError):
            self.respond({"error": "输入格式有误，请检查文件或重新导入。"}, 400)
        except ValueError as exc:
            self.respond({"error": str(exc)[:180]}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            print("处理请求失败", type(exc).__name__, flush=True)
            self.respond({"error": "本次操作未完成，请检查材料格式或终端提示。"}, 500)


def make_server(port, catalog, ranker):
    return ThreadingHTTPServer(("127.0.0.1", port),
                               partial(DeskHandler, catalog=catalog, ranker=ranker))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--check", action="store_true", help="检查本地数据及导出功能后退出")
    args = parser.parse_args()
    configure()
    print("正在建立本地岗位索引，请稍等…", flush=True)
    catalog, ranker = context(current=True)
    if args.check:
        from .resume import extract_resume
        for path, _ in ASSETS.values():
            (STATIC / path).read_bytes()
        sample = "虚构样例\n使用 Python 和 OpenCV 完成图像处理实验。"
        results = ranker.search(sample, {"direction": "视觉算法"}, [], limit=1)
        if not results["jobs"]:
            raise RuntimeError("校招岗位库为空。")
        if ranker.shared:
            check = ranker.search(sample, dict(strategy="shared", direction="视觉算法",
                                               degree="本科", city="深圳"), [], limit=1)
            if check["jobs"][0]["comparison"]["ranks"]["shared"] != 1:
                raise RuntimeError("共享模型名次异常。")
            print("共享模型与工作台对照通过。", catalog["model"])
        else:
            print(catalog["model_message"])
        _, word = export({"variants": [dict(text=sample, title="视觉算法实习", company="示例单位",
                                           highlights=[], confirmed=True)]})
        if "OpenCV" not in extract_resume(word, "test.docx"):
            raise RuntimeError("Word 文件回读失败。")
        print(f"工作台自检通过。{catalog['records']} 条记录，{catalog['groups']} 组岗位，"
              f"{catalog['companies']} 家单位，{len(catalog['aliases'])} 个技能及方向词。")
        return
    try:
        server = make_server(18327 if args.port is None else args.port, catalog, ranker)
    except OSError:
        if args.port is not None:
            raise
        print("默认端口被占用。切换临时地址后看不到原地址的本机收藏，关闭旧工作台再重启可恢复。")
        server = make_server(0, catalog, ranker)
    with server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print("择岗工作台", url, "\n保留此窗口，完成后按 Ctrl+C 退出。", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("已退出工作台。")


if __name__ == "__main__":
    main()
