"""One-click local review with atomic project saves. Only the blind page and its state are served."""
import argparse
from functools import partial
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
from threading import Lock
import webbrowser

from .review_protocol import ROOT, check, load_page, validate_task


class StaleDraft(ValueError):
    pass


class ReviewStore:
    def __init__(self, folder, scratch, tasks):
        self.folder = Path(folder).absolute()
        self.scratch = Path(scratch).absolute()
        self.tasks = tasks
        self.lock = Lock()
        check(self.folder.resolve() == self.folder and self.scratch.resolve() == self.scratch,
              "请检查保存路径是否重定向")

    def read(self, name):
        check(name in self.tasks, "任务无效")
        path = self.folder / f"{name}-progress.json"
        if not path.exists():
            return {"revision": "", "response": None}
        check(path.resolve() == path, "请检查进度文件路径")
        buf = path.read_bytes()
        response = json.loads(buf)
        validate_task(self.tasks[name], response, complete=response["status"] == "final")
        return dict(revision=sha256(buf).hexdigest(), response=response)

    def states(self):
        with self.lock:
            return {k: self.read(k) for k in self.tasks}

    def _write(self, path, buf):
        check(path.parent == self.folder and path.resolve() == path, "保存路径无效")
        # Keep partially written data outside the project, on the same volume.
        with tempfile.NamedTemporaryFile(dir=self.scratch, prefix="review-", suffix=".part",
                                         delete=False) as f:
            tmp = Path(f.name)
            f.write(buf)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(tmp, path)
        finally:
            if (tmp.exists() and tmp.resolve() == tmp and tmp.parent == self.scratch
                    and not tmp.is_symlink() and tmp.stat().st_nlink == 1):
                tmp.unlink()

    def save(self, req):
        name, previous, state = req["task"], req["revision"], req["response"]
        check(name in self.tasks and state["status"] in ("draft", "final"), "任务或保存类型无效")
        final = state["status"] == "final"
        validate_task(self.tasks[name], state, complete=final)
        buf = (json.dumps(state, indent=2, ensure_ascii=False, allow_nan=False)+"\n").encode()
        rev = sha256(buf).hexdigest()
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            old = self.read(name)["revision"]
            if old not in (previous, rev):
                raise StaleDraft("进度已在另一个窗口更新。请先下载本页备份，再刷新查看已保存版本。")
            saved = ""
            if final:
                saved = f"{name}-final-{rev[:12]}.json"
                snapshot = self.folder / saved
                if snapshot.exists():
                    check(snapshot.read_bytes() == buf, "答案摘要冲突，原文件保留")
                else:
                    self._write(snapshot, buf)
            if old != rev:
                self._write(self.folder / f"{name}-progress.json", buf)
            return dict(revision=rev, saved=saved)


class ReviewHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, store, html, **kwargs):
        self.store, self.html = store, html
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass

    def send_data(self, data, status=200):
        is_page = isinstance(data, bytes)
        buf = data if is_page else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if is_page else "application/json")+"; charset=utf-8")
        self.send_header("Content-Length", str(len(buf)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(buf)

    def handle_review(self, post=False):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host:
            return self.send_data({"error": "仅限本机"}, 403)
        if not post and self.path == "/":
            return self.send_data(self.html)
        if self.path != "/state":
            return self.send_data({"error": "无此内容"}, 404)
        try:
            if self.headers.get("X-Review") != "local" or (post and self.headers.get("Origin") != "http://"+host):
                # Avoid closing a Windows socket with unread POST bytes.
                if post:
                    size = self.headers.get("Content-Length", "")
                    if size.isdecimal() and len(size) <= 7 and 0 < int(size) <= 1_000_000:
                        self.connection.settimeout(.2)
                        try:
                            self.rfile.read(int(size))
                        except OSError:
                            pass
                return self.send_data({"error": "请从本机评价页操作"}, 403)
            if not post:
                return self.send_data(self.store.states())
            self.connection.settimeout(8)
            size = int(self.headers.get("Content-Length", "-1"))
            check(0 < size <= 1_000_000 and not self.headers.get("Transfer-Encoding"), "文件太大或内容为空")
            request = json.loads(self.rfile.read(size).decode())
            return self.send_data(self.store.save(request))
        except StaleDraft as exc:
            self.send_data({"error": str(exc)}, 409)
        except (KeyError, TypeError, json.JSONDecodeError, AttributeError, RecursionError, UnicodeError):
            self.send_data({"error": "进度格式不符，原文件已保留。"}, 400)
        except ValueError as exc:
            self.send_data({"error": str(exc)[:150]}, 400)
        except OSError:
            self.send_data({"error": "磁盘读写失败。请下载备份，检查目录权限和空间。"}, 500)

    def do_GET(self):
        self.handle_review()

    def do_POST(self):
        self.handle_review(True)


def make_server(port, store, html):
    return ThreadingHTTPServer(("127.0.0.1", port),
                               partial(ReviewHandler, store=store, html=html.encode()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    html, tasks = load_page()
    if args.check:
        print("已核对页面、清单和评分规则。", {k: len(t["items"]) for k, t in tasks.items()})
        return
    scratch = Path(os.environ["TEMP"]).absolute()
    if os.name == "nt":
        check(Path(r"D:\AI\temp") in scratch.parents, "请用项目内的打开人工评价.cmd启动")
    scratch.mkdir(parents=True, exist_ok=True)
    store = ReviewStore(ROOT/"Dataset/labels/review-v1", scratch, tasks)
    with make_server(args.port, store, html) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print("校园人工评价", url, "\n保留此窗口。看到页面显示已保存后，可按 Ctrl+C 退出。", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("评价服务已关闭。")


if __name__ == "__main__":
    main()
