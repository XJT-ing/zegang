"""Local unit and data-quality regressions. No online calls."""
from datetime import date
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import shutil
import subprocess
import unittest
from zipfile import ZipFile

from tools.market_collect import extract_row
from tools.market_snapshot import category, compose, read_snapshot
from tools.build_portable import ZIP, OFFLINE
from workbench.__main__ import inputs

URL="https://bambulab.jobs.feishu.cn/campus/position/1234567890123456789/detail"


def batch(day="2026-12-20",suffix="1"):
    item = extract_row("拓竹科技",URL[:-8]+suffix+"/detail",
                       f"设备测试实习生{suffix}\n深圳实习\n每周至少三天，使用 Python 调试串口和传感器。")
    return dict(company="拓竹科技",observed=day+"T08:00:00+08:00",rows=[item],
                pages=1,errors=[])


class Market(unittest.TestCase):
    def test_detail_progress_counts_actual_selection_and_skips(self):
        from tools import market_details
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            packet = batch()
            packet["rows"].extend(batch(suffix=s)["rows"][0] for s in ("2", "3", "4"))
            (root/"list.json").write_text(json.dumps(packet), encoding="utf8")
            log = StringIO()
            with (patch.object(market_details, "browser", return_value=nullcontext(None)),
                  patch.object(market_details, "CURRENT", root/"missing.json"),
                  patch.object(market_details, "allowed", return_value=True),
                  patch.object(market_details, "verify", side_effect=["unverified", "blocked"]) as fetch,
                  patch.object(market_details.time, "sleep"), redirect_stdout(log)):
                market_details.enhance([root], root/"verified", maximum=3)
            self.assertEqual(fetch.call_count, 2)
            self.assertIn("详情 1/3", log.getvalue())
            self.assertIn("暂未核实详情", log.getvalue())
            self.assertIn("详情 3/3", log.getvalue())
            self.assertIn("跳过 1 条", log.getvalue())

    @unittest.skipUnless(shutil.which("node"), "需要 Node.js 核对浏览器推理")
    def test_browser_projection_matches_s4(self):
        """Use the actual serialized JS bundle, without the diagnostic rules or stated intent."""
        import numpy as np
        from tools.campus_review import PROFILES
        from tools.eda_features import normalize
        from workbench.transfer import SharedRanker, Posting, Profile

        js = r"""
        const fs = require("node:fs"), vm = require("node:vm");
        const scripts = [...fs.readFileSync(process.argv[1],"utf8").matchAll(/<script>([\s\S]*?)<\/script>/g)];
        const ctx = vm.createContext({URL});
        vm.runInContext("globalThis.window=globalThis",ctx);
        for (const [,script] of scripts.slice(0,-1)) vm.runInContext(script,ctx);
        const docs = JSON.parse(fs.readFileSync(0,"utf8"));
        const scores = docs.map(text => {
            const q = ctx.gramCounts(text);
            return ctx.DEMO_FEED.model.rows.map(w => ctx.s4Contribution(q,w));
        });
        process.stdout.write(JSON.stringify(scores));
        """
        texts = [p["resume"] for p in PROFILES.values()]
        out = subprocess.run(["node", "-e", js, str(OFFLINE)], input=json.dumps(texts),
                             check=True, capture_output=True, text=True, timeout=30)
        model = SharedRanker()
        postings = [Posting(j["title"], j["description"], frozenset(), None) for j in read_snapshot()["jobs"]]
        for text, raw in zip(texts, json.loads(out.stdout), strict=True):
            _, pred = model.one(Profile("",normalize(text),frozenset(),None), postings)
            ref = np.log(pred["S4"] / (1 - pred["S4"]))
            # The omitted offset and the input norm are constant across jobs.
            def relative(a):
                a = np.asarray(a) - np.mean(a)
                return a / (np.linalg.norm(a) or 1)
            np.testing.assert_allclose(relative(raw), relative(ref), atol=1e-6, rtol=0)
            self.assertEqual(set(np.argsort(-np.array(raw), kind="stable")[:10]),
                             set(np.argsort(-ref, kind="stable")[:10]))

    def test_source_boundaries(self):
        for link in (URL+"?token=xyz", "https://example.com/position/1234567890123456789/detail",
                     URL.replace("https://","http://")):
            self.assertIsNone(extract_row("拓竹科技",link,"测试实习\n深圳实习\n编写测试报告"))
        for label in ("广州实习","深圳正式","深圳实习已下线"):
            self.assertIsNone(extract_row("拓竹科技",URL,"设备测试\n"+label+"\n测试报告"))

    def test_expired_or_withdrawn(self):
        s=compose([batch()],{},date(2026,12,20))
        self.assertEqual(s["jobs"][0]["days"],3)
        again=compose([batch()],s,date(2026,12,20))
        self.assertEqual(s["version"],again["version"])
        same=batch(suffix="2")
        same["rows"][0]["title"]=batch()["rows"][0]["title"]
        dup=compose([batch(),same],{},date(2026,12,20))
        self.assertEqual(dup["stats"]["duplicate"],1)
        another=batch("2027-01-02","2")
        merged=compose([another],s,date(2027,1,2))
        self.assertEqual(merged["stats"]["kept"],1)
        expired=compose([batch("2027-01-03","2")],merged,date(2027,1,3))
        self.assertEqual(expired["stats"]["expired"],1)
        removed=compose([another],s,date(2027,1,2),[s["jobs"][0]["id"]])
        self.assertEqual(len(removed["jobs"]),1)
        self.assertTrue(removed["withdrawn"])
        with self.assertRaises(ValueError):
            compose([],s,date(2026,12,20))

    def test_titles(self):
        self.assertEqual(category("视觉设计实习生"),"市场与内容")
        self.assertEqual(category("硬件招聘HR实习生"),"综合支持")
        self.assertEqual(category("机器人硬件研发实习生"),"硬件与嵌入式")
        self.assertEqual(category("计算机视觉算法实习生"),"视觉与影像")
        self.assertEqual(category("多模态大模型数据工程实习生"),"数据分析")

    def test_bundles(self):
        feed=read_snapshot()
        self.assertEqual(len(set(j["id"] for j in feed["jobs"])),len(feed["jobs"]))
        self.assertEqual(len(set(j["company"] for j in feed["jobs"])),feed["stats"]["employers"])
        with ZipFile(ZIP) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()),{"index.html","bay.svg","app.js","catalog.js","diagnosis.js",
                                                "style.css","flow.js","browser.js","documents.js","evidence.js","journey.js"})
            raw=z.read("catalog.js").decode().split("=",1)[1].strip(";\n")
            packet=json.loads(raw)
            self.assertEqual(packet["jobs"],feed["jobs"])
            self.assertEqual(len(packet["model"]["rows"]),len(feed["jobs"]))
            for j,w in zip(packet["jobs"],packet["model"]["rows"],strict=True):
                self.assertNotIn("body",j)
                self.assertTrue(all(len(g) in (2,3) for g in w))
        text=OFFLINE.read_text("utf8")
        for token in ("jobszu.jysd.com","模拟面试","chatgpt.site","/api/","fetch(","http://localhost"):
            self.assertNotIn(token,text)
        self.assertIn("connect-src 'none'",text)

    def test_supported_profile(self):
        attrs = dict(source='market',degree='本科',mode='smart',days=3,city='深圳',direction='',
                     facts=[dict(id="m1234567890123456789",text="我负责设备调试")])
        self.assertEqual(inputs(dict(preferences=attrs, imported=[]))[1]["source"],"market")
