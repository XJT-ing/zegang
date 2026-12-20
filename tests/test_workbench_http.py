"""Integration checks. In-memory, synthetic files and an ephemeral loopback port."""
from http.client import HTTPConnection
from io import BytesIO
import json
import threading
import unittest
from zipfile import ZipFile

from workbench.__main__ import make_server
from workbench.matcher import Ranker
from workbench.resume import extract_resume


class LocalDesk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server(0, {"groups": 0}, Ranker([]))
        cls.port = cls.server.server_port
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join(3)

    def request(self, path, payload=None, **extra):
        client = HTTPConnection("127.0.0.1", self.port, timeout=8)
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "X-Jobdesk": "local", **extra}
        body = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        try:
            client.request("POST" if body is not None else "GET", path, body, headers)
            response = client.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, response.read()
        finally:
            client.close()

    def test_allowlist_and_origin(self):
        for path in ["/", "/practice", "/api/catalog", "/app.js", "/flow.js", "/style.css"]:
            self.assertEqual(self.request(path)[0], 200)
        self.assertEqual(self.request("/README.md")[0], 404)
        self.assertEqual(self.request("/", Host="example.invalid")[0], 403)
        self.assertEqual(self.request("/api/resume", b"fake", Origin="null")[0], 403)
        self.assertEqual(self.request("/api/resume", b"fake", **{"X-Jobdesk": ""})[0], 403)
        # Multi-block bodies should also return a readable denial on Windows.
        status, body = self.request("/api/resume", b"x" * (256 * 1024), Origin="null")
        self.assertEqual(status, 403)
        self.assertIn("error", json.loads(body))

    def test_import_only_and_dedup(self):
        data = "示例学生\n使用 Python 与 OpenCV 做实验。".encode()
        status, result = self.request("/api/resume", data, **{"X-Format": "txt"})
        self.assertEqual(status, 200)
        prefs = dict(mode="smart", source="import", degree="", days=0, city="", direction="视觉")
        job = dict(title="实习生", company="虚构公司", location="深圳", url="https://example.com/job")
        jobs = [dict(job, id="u1", description="图像预处理，使用 Python 和 OpenCV。"),
                dict(job, id="u2", description="嵌入式开发，维护驱动程序和项目固件。")]
        query = dict(preferences=prefs, imported=jobs, resume=json.loads(result)["text"])
        status, result = self.request("/api/search", query)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(result)["total"], 2)
        self.assertEqual(json.loads(result)["jobs"][0]["id"], "u1")
        jobs[1]["url"] = "file:///local"
        self.assertEqual(self.request("/api/search", query)[0], 400)

    def test_intent_then_search_without_resume(self):
        status, data = self.request("/api/intent", dict(text="深圳 2027届 本科 嵌入式 每周三天"))
        self.assertEqual(status, 200)
        prefs = dict(json.loads(data), mode="strict", source="import")
        self.assertEqual((prefs["year"], prefs["days"], prefs["direction"]), (2027, 3, "嵌入式"))
        jobs = [dict(id=f"u{k}", title="嵌入式实习", company=f"公司{k}", location="深圳",
                     requirements=req) for k, req in enumerate(("每周出勤5天", "每周5天优先", "2028届本科生"))]
        obj = dict(preferences=prefs, imported=jobs)
        status, data = self.request("/api/search", obj)
        self.assertEqual(status, 200)
        self.assertEqual([j["id"] for j in json.loads(data)["jobs"]], ["u1"])
        prefs["days"] = 5
        self.assertEqual(json.loads(self.request("/api/search", obj)[1])["total"], 2)
        self.assertEqual(self.request("/api/intent", dict(text="x"*401))[0], 400)
        self.assertEqual(self.request("/api/intent", dict(text="深圳"), Origin="null")[0], 403)

    def test_zip_requires_separate_confirmation(self):
        versions = [dict(title=role, company="示例", highlights=[role+"补充内容"],
                         text="示例学生\n课程项目", confirmed=True) for role in ["视觉算法", "机电设计"]]
        versions[1]["confirmed"] = False
        payload = {"variants": versions}
        self.assertEqual(self.request("/api/export", payload)[0], 400)
        versions[1]["confirmed"] = True
        status, archive = self.request("/api/export", payload)
        self.assertEqual(status, 200)
        with ZipFile(BytesIO(archive)) as z:
            self.assertEqual(len(z.namelist()), 2)
            for i, name in enumerate(z.namelist()):
                text = extract_resume(z.read(name), name)
                self.assertIn(versions[i]["highlights"][0], text)
                self.assertNotIn(versions[1-i]["title"], text)
