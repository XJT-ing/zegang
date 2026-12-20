"""Synthetic source, release isolation and per-job evidence regression checks."""
import json
import unittest

from tools import demo_feed as feed
from tools.build_demo import bundle, FILES
from workbench.__main__ import inputs
from workbench.matcher import Ranker


class FeedTest(unittest.TestCase):
    def setUp(self):
        first, self.delta = feed.batches()
        self.rows, _ = feed.apply({}, first[:-3] + first[-2:])

    def test_upsert_tombstone_and_idempotence(self):
        rows, report = feed.apply(self.rows, self.delta)
        self.assertEqual(report, dict(added=1, updated=1, withdrawn=1, replayed=1, stale=1))
        self.assertEqual(feed.apply(rows, self.delta)[0], rows)
        self.assertEqual(rows["close"]["state"], "withdrawn")
        self.assertEqual(rows["fw"]["revision"], 2)
        self.assertEqual(feed.apply(rows, [self.rows["close"]])[0], rows)
        public, stats = feed.build()
        self.assertEqual(stats["active"], 13)
        self.assertEqual(stats["expired"], 1)
        cards = {item["id"]: item for item in public["jobs"]}
        self.assertFalse({"d_close", "d_past"} & cards.keys())
        self.assertEqual(cards["d_fw"]["days"], 3)

    def test_cutoff_is_inclusive(self):
        snapshots = [feed.release(self.rows, "2026-12-"+str(day)) for day in [17, 18]]
        self.assertEqual([s["expired"] for s in snapshots], [0, 1])
        self.assertNotEqual(snapshots[0]["version"], snapshots[1]["version"])

    def test_reject_wrong_scope_unexpected_columns_or_conflicting_versions(self):
        for change in [dict(scope="unapproved"), dict(person="extra"), dict(revision=0),
                       dict(revision=True), dict(seen="2026-02-30"), dict(description="版本相同但冲突")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                feed.apply(self.rows, [self.delta[1], dict(self.rows["fw"], **change)])
            self.assertEqual(self.rows["close"]["state"], "active")

    def test_package_has_no_client_submission_endpoint(self):
        output, _ = bundle()
        self.assertEqual(set(output), FILES | {"catalog.js"})
        self.assertIn("connect-src 'none'", output["index.html"])
        text = "".join(output.values())
        for term in ("/api/", "fetch(", "localhost", "XMLHttpRequest", "sendBeacon", "sessionStorage"):
            self.assertNotIn(term, text)
        catalog = json.loads(output["catalog.js"].split("=", 1)[1].strip(";\n"))
        self.assertEqual(catalog, feed.build()[0])
        self.assertTrue(all(not j["url"] and j["source"] == "demo" for j in catalog["jobs"]))


class EvidenceTest(unittest.TestCase):
    def test_scope_and_guard(self):
        jobs = [dict(id=f"c{i}", group=i, source="campus", title="嵌入式实习", company=str(i),
                     location="深圳", description="使用 STM32 实现通信与设备控制",
                     requirements="每周至少五天" if i == 2 else "每周至少三天",
                     skills=[], url="", seen="", end="") for i in range(3)]
        ranker = Ranker(jobs)
        prefs = dict(direction="嵌入式", days=3, facts=[
            dict(id="c1", text="我使用 STM32 调试设备。"), dict(id="c2", text="我用 STM32 检查通信。")])
        result = ranker.search("智能小车", prefs, [])
        by_id = {j["id"]: j for j in result["jobs"]}
        self.assertNotIn("STM32", by_id["c0"]["matched"])
        self.assertIn("STM32", by_id["c1"]["matched"])
        self.assertIn("STM32", by_id["c2"]["matched"])
        self.assertEqual(by_id["c2"]["conditions"]["status"], "条件冲突")
        self.assertEqual(result["jobs"][0]["id"], "c1")
        self.assertEqual(ranker.search("智能小车", dict(prefs, mode="strict"), [])["total"], 2)

    def test_reject_unscoped_or_oversized_facts(self):
        prefs = dict(source="all", degree="", mode="smart", days=0, city="", direction="嵌入式")
        for facts in (["test"], [dict(id="all", text="a")], [dict(id="c2", text="a"*1001)],
                      [dict(id="u2", text="a")]*13):
            with self.assertRaises(ValueError):
                inputs(dict(preferences=dict(prefs, facts=facts), imported=[]))
