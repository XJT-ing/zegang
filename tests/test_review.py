"""Use synthetic answers only. Real queues are inspected for identity and isolation."""
from copy import deepcopy
from http.client import HTTPConnection
import json
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import Mock, patch

import pandas as pd

from tools import campus_review as scoring, employment_rules as rules, review_protocol as p
from tools.review_server import make_server, ReviewStore, StaleDraft


def temporary_task(match=False):
    item = dict(key="fake-1", title="示例全职工程师", description="负责设备联调。",
                requirements="有实习经历者优先。", location="深圳")
    return dict(schema="campus-review-v1" if match else "employment-dev-v1",
                token="not-a-real-queue", items=[item])


def answer(match=False):
    task = temporary_task(match)
    row = dict(key="fake-1", evidence_text="全职工程师", flagged=False, reason="仅合成测试")
    if match:
        row.update(grade=1, conflict=False, unknown=True, date="2026-12-16")
    else:
        row.update(employment_type="全职", internship_type="不适用", reviewed_at="2026-12-16")
    return dict(schema=task["schema"], token=task["token"], status="final",
                cursor="fake-1", labels=[row], rubric=p.RUBRIC)


class FrozenProtocol(unittest.TestCase):
    def test_page_matches_manifests_and_uses_only_blind_items(self):
        _, tasks = p.load_page()
        self.assertEqual({name: len(t["items"]) for name, t in tasks.items()},
                         {"match": 30, "dev": 15, "types": 45})
        ids = set()
        for name, task in tasks.items():
            for item in task["items"]:
                self.assertEqual(set(item), {"key", "title", "location", "description", "requirements"} |
                                 ({"end", "profile"} if name == "match" else set()))
                self.assertNotIn(item["key"], ids)
                ids.add(item["key"])
        self.assertEqual(len({task["token"] for task in tasks.values()}), 3)
        self.assertEqual(tasks["dev"]["items"][-1]["key"], "JD-015")
        self.assertEqual(tasks["types"]["items"][0]["key"], "JD-016")

    def test_baselines_distinguish_role_from_experience(self):
        item = temporary_task()["items"][0]
        self.assertEqual(rules.predict(item, "title"), ("全职", "不适用"))
        self.assertEqual(rules.predict(item, "keyword"), ("实习", "未注明"))
        self.assertEqual(rules.predict(item, "context"), ("全职", "不适用"))
        self.assertEqual(rules.predict(dict(item, title="设备测试", description="全职实习"), "context"),
                         ("实习", "未注明"))
        self.assertEqual(rules.predict(dict(item, title="软件校招", description=""), "context"),
                         ("待核实", "不适用"))
        self.assertEqual(rules.predict(dict(item, title="日常实习生", description="也开放暑期实习"), "context"),
                         ("实习", "两者均明示"))

    def test_type_metrics_keep_uncertainty_and_denominator(self):
        items = [temporary_task()["items"][0]]
        labels = {"fake-1": answer()["labels"][0]}
        r = rules.compare(items, labels, "keyword")
        self.assertEqual((r["n"], r["full_as_intern"], r["correct"]), (1, 1, 0))
        r = rules.compare([dict(items[0], title="招聘")], labels, "title")
        self.assertIsNone(r["accuracy_decided"])
        self.assertEqual(r["coverage"], 0)

    def test_reject_foreign_keys_and_unfinished_answers(self):
        for match in (True, False):
            task, a = temporary_task(match), answer(match)
            p.validate_task(task, a, complete=True)
            with self.assertRaises(ValueError):
                p.validate_task(task, {**a, "token": "different"}, complete=False)
            with self.assertRaises(ValueError):
                p.validate_task(task, {**a, "labels": a["labels"]*2}, complete=False)
            for v in (dict(key="missing"), dict(evidence_text="不存在的证据"), dict(flagged=True),
                      {"date" if match else "reviewed_at": "2026-02-30"}):
                with self.assertRaises(ValueError):
                    p.validate_task(task, {**a, "labels": [{**a["labels"][0], **v}]}, complete=True)

    def test_conflicted_match_can_be_saved_but_not_finalized(self):
        a = answer(True)
        a["status"] = "draft"
        a["labels"][0]["conflict"] = True
        p.validate_task(temporary_task(True), a, complete=False)
        a["status"] = "final"
        with self.assertRaises(ValueError):
            p.validate_task(temporary_task(True), a, complete=True)
        a["labels"][0]["grade"] = 0
        p.validate_task(temporary_task(True), a, complete=True)

    def test_unknown_requires_evidence_or_an_explanation(self):
        a, task = answer(), temporary_task()
        row = a["labels"][0]
        row.update(employment_type="待核实", evidence_text="", reason="", no_evidence=True)
        with self.assertRaises(ValueError):
            p.validate_task(task, a, complete=True)
        row["reason"] = "合成样例缺少信息"
        p.validate_task(task, a, complete=True)
        row.update(employment_type="实习", internship_type="不适用", no_evidence=False,
                   evidence_text="实习经历")
        with self.assertRaises(ValueError):
            p.validate_task(task, a, complete=True)
        row.update(internship_type="未注明", days="4")
        with self.assertRaises(ValueError):
            p.validate_task(task, a, complete=True)
        row["days_kind"] = "优先"
        p.validate_task(task, a, complete=True)


class IndependentScoring(unittest.TestCase):
    def test_current_exports_require_confirmation_and_a_matching_rubric(self):
        for match in (True, False):
            for change in ({"status": "draft"}, {"status": None}, {"rubric": "unknown"}):
                obj = {**answer(match), **change}
                with self.assertRaises(ValueError):
                    p.validate_task(temporary_task(match), obj, complete=True)
            for status in ("draft", None):
                obj = answer(match)
                if status:
                    obj["status"] = status
                else:
                    del obj["status"]
                src = Mock()
                src.read_text.return_value = json.dumps(obj)
                with patch.object(scoring, "prepare") as prepare, self.assertRaises(ValueError):
                    scoring.evaluate(src)
                prepare.assert_not_called()

    def test_type_report_keeps_random_and_challenge_separate(self):
        item, row = temporary_task()["items"][0], answer()["labels"][0]
        # Interleave two groups with opposite error rates. Dev items are never in this task.
        groups = ["random", "challenge", "random"] * 15
        keys = [f"synthetic-{i}" for i in range(len(groups))]
        task = dict(schema="employment-types-v1", token="test-only",
                    items=[dict(item, key=key, title="全职工程师" if group == "random"
                                else "实习生") for key, group in zip(keys, groups)])
        labels = [dict(row, key=k, evidence_text="设备联调") for k in keys]
        response = dict(rubric=p.RUBRIC, status="final", schema=task["schema"], token=task["token"],
                        cursor=keys[-1], labels=labels)
        roles = pd.DataFrame({"annotation_id": keys+["synthetic-dev"], "annotation_role": groups+["dev"]})
        with (patch.object(scoring.pd, "read_parquet", return_value=roles),
              patch.object(scoring, "digest", return_value="synthetic"),
              patch.object(scoring, "write_report") as write, patch("builtins.print")):
            scoring.evaluate_types(response, task, "types", Path("test-only"))
        write.assert_called_once()
        results = write.call_args.args[1]["results"]
        self.assertEqual(set(results), {"random", "challenge"})
        self.assertEqual(set(results["random"]), set(rules.METHODS))
        self.assertEqual(results["random"]["title"]["n"], 30)
        self.assertEqual(results["random"]["title"]["correct"], 30)
        self.assertEqual(results["challenge"]["title"]["n"], 15)
        self.assertEqual(results["challenge"]["title"]["full_as_intern"], 15)


class LocalReview(unittest.TestCase):
    def setUp(self):
        # No real project labels or filesystem writes.
        folder = Path(__file__).resolve().parent
        self.store = ReviewStore(folder, folder, {"dev": temporary_task()})
        self.state = {"response": None, "revision": ""}
        self.read = patch.object(self.store, "read", side_effect=lambda name: self.state)
        self.write = patch.object(self.store, "_write")
        self.read.start()
        self.save = self.write.start()
        self.addCleanup(self.read.stop)
        self.addCleanup(self.write.stop)

    def test_mismatched_revision_and_duplicate_delivery(self):
        req = dict(task="dev", revision="", response=answer())
        result = self.store.save(req)
        self.assertEqual(self.save.call_count, 2)
        self.state.update(revision=result["revision"], response=req["response"])
        payload = self.save.call_args_list[0].args[1]
        with patch.object(Path, "exists", return_value=True), patch.object(Path, "read_bytes", return_value=payload):
            self.assertEqual(self.store.save(req), result)
        self.assertEqual(self.save.call_count, 2)
        changed = deepcopy(req)
        changed["response"]["labels"][0]["reason"] = "另一个窗口"
        with self.assertRaises(StaleDraft):
            self.store.save(changed)
        self.assertEqual(self.save.call_count, 2)
        changed["revision"] = result["revision"]
        later = self.store.save(changed)
        self.assertNotEqual(result["saved"], later["saved"])

    def test_http_is_loopback_only_and_rejects_unrelated_submissions(self):
        with make_server(0, self.store, "<main>test</main>") as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()

            def request(path, obj=None, **headers):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    conn.request("GET" if obj is None else "POST", path,
                                 None if obj is None else json.dumps(obj), headers)
                    r = conn.getresponse()
                    self.assertEqual(r.getheader("Cache-Control"), "no-store")
                    r.read()
                    return r.status
                finally:
                    conn.close()

            try:
                headers = {"X-Review": "local", "Origin": f"http://127.0.0.1:{server.server_port}"}
                self.assertEqual(request("/"), 200)
                self.assertEqual(request("/dataset"), 404)
                self.assertEqual(request("/state"), 403)
                self.assertEqual(request("/state", **headers), 200)
                req = dict(task="dev", revision="", response=answer())
                self.assertEqual(request("/state", req, **{**headers, "Origin": "null"}), 403)
                self.assertEqual(request("/state", {**req, "task": "practice"}, **headers), 400)
                self.assertFalse(self.save.called)
                self.assertEqual(request("/state", req, **headers), 200)
            finally:
                server.shutdown()
                worker.join(3)
