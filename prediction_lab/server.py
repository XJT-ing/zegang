"""Loopback-only API. No filesystem paths, model names or case indices from clients."""
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from threading import Lock
import time

from .engine import setup

HOST = "127.0.0.1"
STATIC = Path(__file__).with_name("static")
ASSETS = {"/": ("index.html", "text/html"), "/lab.css": ("lab.css", "text/css"),
          "/study.js": ("study.js", "text/javascript"), "/features.js": ("features.js", "text/javascript"),
          "/study.css": ("study.css", "text/css"), "/review.js": ("review.js", "text/javascript"),
          "/views.js": ("views.js", "text/javascript"),
          "/lab.js": ("lab.js", "text/javascript"), "/mark.svg": ("mark.svg", "image/svg+xml")}


class Session:
    def __init__(self, lab):
        self.lab = lab
        self.lock = Lock()
        self.pending = {}
        self.decks = {}

    @staticmethod
    def _put(store, item):
        now = time.monotonic()
        for key in list(store):
            if store[key][0] <= now:
                del store[key]
        if len(store) >= 64:
            del store[next(iter(store))]
        token = secrets.token_urlsafe(24)
        store[token] = now + 900, item
        return token

    def preview(self):
        # Ordinals belong only to this shuffle. They never address a row in the archive.
        keys = list(self.lab._cases)
        secrets.SystemRandom().shuffle(keys)
        deck = {f"{i:02d}": key for i, key in enumerate(keys, 1)}
        return dict(deck=self._put(self.decks, deck),
                    samples=[dict(code=c, facts=self.lab.preview(k)) for c, k in deck.items()])

    def predict(self, data, batch):
        expires, deck = self.decks.get(data["deck"], (0, {}))
        if expires <= time.monotonic() or (not batch and data["code"] not in deck):
            return 409, dict(error="本轮已过期，请重新回放。")
        if batch:
            models = {code: self.lab.history(k) for code, k in deck.items()}
            selected = deck
        else:
            selected = deck[data["code"]]
            models = self.lab.history(selected)
        return 200, dict(models=models, ticket=self._put(self.pending, selected))

    def reveal(self, selected):
        if isinstance(selected, str):
            return self.lab.reveal(selected)
        codes = {key: code for code, key in selected.items()}
        return dict(answers={code: self.lab.reveal(key) for code, key in selected.items()},
                    comparison=dict(self.lab.pair, codes=[codes["higher"], codes["delivered"]]))

    def call(self, path, data):
        with self.lock:
            if path == "/api/setup" and data == {}:
                return 200, setup()
            if path == "/api/study" and data == {}:
                return 200, self.lab.study
            if path == "/api/compare" and set(data) == {"degree", "pay"}:
                return 200, self.lab.compare(**data)
            if path == "/api/preview" and data == {}:
                return 200, self.preview()
            if path == "/api/predict" and set(data) == {"deck", "code"}:
                return self.predict(data, False)
            if path == "/api/predict-all" and set(data) == {"deck"}:
                return self.predict(data, True)
            if path in ("/api/reveal", "/api/discard"):
                if set(data) == {"ticket"}:
                    expires, selected = self.pending.pop(data["ticket"], (0, None))
                    if expires > time.monotonic():
                        return 200, self.reveal(selected) if path == "/api/reveal" else {}
                return 409, dict(error="请重新运行模型，再揭示记录。")
            return 400, dict(error="请求的操作或字段无效。")


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, session, **kwargs):
        self.session = session
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass

    def send_data(self, status, data, mime="application/json"):
        payload = data if isinstance(data, bytes) else json.dumps(
            data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; "
                         "frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def dispatch(self):
        host = f"{HOST}:{self.server.server_port}"
        post = self.command == "POST"
        request = b""
        if post:
            length = self.headers.get("Content-Length", "")
            if (not length.isdecimal() or len(length) > 4 or not 0 < int(length) <= 1024
                    or self.headers.get("Transfer-Encoding")):
                return self.send_data(400, {"error": "请求长度无效。"})
            self.connection.settimeout(3)
            request = self.rfile.read(int(length))
        if self.headers.get_all("Host") != [host] or (post and (
                self.headers.get_all("Origin") != ["http://" + host]
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("X-Lab") != "local")):
            return self.send_data(403, {"error": "请从本机实验室页面操作。"})
        if not post:
            asset = ASSETS.get(self.path)
            if not asset:
                return self.send_data(404, {"error": "无此页面。"})
            return self.send_data(200, (STATIC / asset[0]).read_bytes(), asset[1])
        try:
            data = json.loads(request.decode("utf8"))
            if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
                raise ValueError
        except (ValueError, RecursionError):
            return self.send_data(400, {"error": "输入格式错误。"})
        try:
            status, response = self.session.call(self.path, data)
        except ValueError:
            return self.send_data(400, {"error": "请检查输入选项和模型版本后重试。"})
        self.send_data(status, response)

    def handle_request(self):
        try:
            self.dispatch()
        except (ConnectionError, TimeoutError):
            pass  # A superseded edit may cancel the request.
        except Exception:
            self.send_data(500, {"error": "无法完成计算，请重启实验室并检查本机存档。"})

    do_GET = do_POST = handle_request


def make_server(lab, port=0):
    return ThreadingHTTPServer((HOST, port), partial(Handler, session=Session(lab)))
