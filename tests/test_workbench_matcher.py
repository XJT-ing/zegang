"""Self-contained regression tests using invented jobs and resume excerpts."""
import unittest

from workbench.matcher import Ranker


def job(i, title="图像处理", need="", desc="", **fields):
    return dict(dict(id=i, group=i, source="campus", title=title, company=f"公司{i}",
                     location="深圳", description=desc, requirements=need,
                     url="", seen="", end="", skills=[]), **fields)


class TestMatcher(unittest.TestCase):
    def test_aliases_expansions_and_negation(self):
        ranker = Ranker([job(1, "图像理解", "Python、OpenCV、C++、SQL、Java、YOLO、图像分割")])
        cv = ("用 cv2 处理数据，利用 Ｃ＋＋ 读取图像。\n"
              "使用 MySQL 和 JavaScript。\n不会 Python，未接触 YOLO。\n"
              "邮箱 Python@example.org")
        result = ranker.search(cv, dict(direction="视觉感知"), [])
        r = result["jobs"][0]
        self.assertIn("相近方向", r["reasons"][0])
        self.assertEqual(set(r["matched"]), {"C++", "OpenCV"})
        self.assertTrue({"SQL", "Python", "Java", "YOLO", "图像理解"}.issubset(r["missing"]))
        self.assertEqual(r["evidence"], [cv.splitlines()[0]])
        self.assertEqual(ranker.search(cv, dict(direction="视觉感知", mode="strict"), [])["total"], 0)

    def test_preference_vs_minimum_and_strict_filtering(self):
        jobs = [
            job(1, need="本科或硕士在读。每周三至五天。"),
            job(2, need="硕士及以上学历。每周至少四天。"),
            job(3, need="硕士在读优先；每周5天者优先。"),
            job(4, location="上海"),
            job(5, end="2000-01-01"),
            job(6, location=""),
            job(7, need="每周出勤4天半"),
        ]
        prefs = dict(direction="图像处理实习生、机器人", city="深圳市", degree="本科", days=3)
        r = Ranker(jobs)
        smart = r.search("图像处理", prefs, [])
        self.assertEqual(smart["total"], 7)
        warnings = {j["id"]: j["warnings"] for j in smart["jobs"]}
        self.assertEqual(len(warnings[2]), 2)
        self.assertTrue(all(warnings[i] for i in [4, 5, 6, 7]))
        strict = r.search("图像处理", dict(prefs, mode="strict"), [])
        self.assertEqual({j["id"] for j in strict["jobs"]}, {1, 3})

    def test_source_and_dedup_keep_best_relevant_record(self):
        jobs = [job(1, "方向待定", group=0), job(2, "机器人感知", group=0)]
        imported = [job(3, "图像理解", source="import", group=0),
                    job(4, "图像理解", source="import", company="公司3")]
        r = Ranker(jobs)
        prefs = dict(direction="机器人感知")
        self.assertEqual(r.search("", prefs, imported, limit=1)["total"], 2)
        top = r.search("", prefs, imported, limit=1)["jobs"]
        self.assertEqual([j["id"] for j in top], [2])
        for source in ("campus", "import"):
            one = r.search("", dict(prefs, source=source), imported)
            self.assertEqual(one["total"], 1)
            self.assertEqual(one["jobs"][0]["source"], source)

    def test_cv_and_imports_never_change_shared_vocabulary(self):
        r = Ranker([job(1, "嵌入式开发", "Python"), job(2, "图像处理", "OpenCV")])
        before = r.model.vocabulary_.copy()
        a = r.search("用 cv2 进行图像处理", {}, [job(3, "长尾词", source="import")])
        b = r.search("使用 Python 实现嵌入式开发", {}, [])
        self.assertEqual(before, r.model.vocabulary_)
        self.assertEqual(a["jobs"][0]["id"], 2)
        self.assertEqual(b["jobs"][0]["id"], 1)
        self.assertEqual(b["total"], 2)
        self.assertEqual(b["jobs"][1]["evidence"], [])

    def test_major_match_not_overweighted(self):
        r = Ranker([job(1, "营销", "电子信息、自动化等相关专业"), job(2, "硬件开发", "熟悉 STM32")])
        out = r.search("数字电路", dict(direction="电子信息"), [])["jobs"]
        self.assertEqual(out[0]["id"], 2)
        self.assertEqual(out[0]["missing"][0], "STM32")
        self.assertIn("专业描述", out[1]["reasons"][0])

    def test_empty_or_import_only(self):
        r = Ranker([])
        self.assertEqual(r.search("", {}, []), {"total": 0, "jobs": []})
        extra = [job(1, "图像处理", source="import")]
        out = r.search("图像处理", dict(direction="image processing", mode="strict"), extra)
        self.assertEqual(out["total"], 1)
        self.assertGreater(out["jobs"][0]["score"], 0)
        self.assertLessEqual(out["jobs"][0]["score"], 100)
        self.assertIsNone(r.model)


if __name__ == "__main__":
    unittest.main()
