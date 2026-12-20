"""Synthetic unit checks and a read-only integration check of the local bundle."""
import json
from pathlib import Path
import unittest

import numpy as np
from sklearn.metrics import ndcg_score

from tools import eda_evaluate as E
from tools.campus_review import SCHEMA as REVIEW, metrics, validate
from tools.eda_features import normalize
from tools.model_io import components, linear_params, predict_linear
from workbench.__main__ import inputs
from workbench.matcher import AS_OF, METHODS, Ranker
from workbench.transfer import (BUNDLE, PLANS, Posting, Profile, SharedRanker, city_names,
                                direction_text, features, fit_vocabulary, optional_ranker, relationships)


def job(i, title, **overrides):
    return dict(dict(id=f"c{i}", group=i, source="campus", company=f"单位{i}", title=title,
                     location="深圳市 / 广州", description="图像处理实验，使用 Python 验证",
                     requirements="本科及以上", end="", seen="", skills=[], url=""), **overrides)


class Features(unittest.TestCase):
    def test_fields_missing_and_levels(self):
        p = Profile("图像处理", "项目", city_names("深圳市、 北京 / 不限"), "学士")
        j = Posting("算法岗", "", city_names("广州/深圳"), "研究生")
        self.assertEqual(relationships(p, j), (1, -1, 1, 0))
        self.assertEqual(relationships(p, Posting("", "", city_names("广州"), "本科")), (0, 0, 0, 0))
        missing = relationships(p, Posting("", "", city_names("全国"), "请选择"))
        self.assertTrue(np.isnan(missing[0]))
        self.assertEqual(missing[1:], (0, 0, 1))
        self.assertEqual(direction_text("图像处理、机器视觉"), "图像处理 机器视觉")
        self.assertEqual(normalize(" ＰＹTHON |  视觉 "), "python 视觉")

    def test_train_only_vocabulary_and_normalize_before_truncating(self):
        p = Profile("视觉图像", "视觉图像", frozenset(), None)
        j = Posting("视觉图像", " " * 150 + "视觉图像", frozenset(), None)
        v = fit_vocabulary([p], [j])
        jobs = [j, Posting("验证独有", "X"*96+"视觉图像", frozenset(), "本科")]
        x = features(v, [p], jobs, np.array([0, 0]), np.array([0, 1]), city_mean=.75)
        self.assertNotIn("验证", v.vocabulary_)
        np.testing.assert_allclose(x[0], [1, 1, 1, 1, .75, 0, 0, 1], atol=1e-6)
        np.testing.assert_allclose(x[1], [0, 0, 0, 0, .75, 0, 0, 1])

    def test_numeric_export_and_contributions(self):
        x = np.array([[0, 0], [1, 0], [0, .3], [.4, .7], [.9, .2]], dtype="float32")
        scaler, model = E.fit_linear(x, np.array([0, 1, 0, 1, 1]))
        params = json.loads(json.dumps(linear_params(["a", "b"], scaler, model)))
        np.testing.assert_allclose(predict_linear(params, x), model.predict_proba(scaler.transform(x))[:, 1])
        np.testing.assert_allclose(components(params, x).sum(axis=1) + params["intercept"],
                                   model.decision_function(scaler.transform(x)), atol=1e-12)

    def test_ties_across_cutoff_and_zero_positive(self):
        y, s = np.r_[np.zeros(9), 1, 0], np.r_[np.arange(10, 1, -1), 1, 1]
        score = E.top_metrics(y, s, [slice(None)])[0]
        self.assertAlmostEqual(score[0], ndcg_score([y], [s], k=10))
        np.testing.assert_allclose(score[1:], [.5, .5])
        self.assertEqual(E.top_metrics(y*0, s, [slice(None)]).size, 0)
        np.testing.assert_allclose(E.top_metrics(y, s, [slice(None)], y < 0), [[0, 0, 0]])

    def test_invalid_parameters_and_line_offsets(self):
        prefs = dict(degree="", days=0, city="", direction="", mode="smart", source="all")
        for invalid in (dict(strategy="x"), dict(experience_lines=[True]), dict(experience_lines=[-1]),
                        dict(experience_lines=[1]), dict(experience_lines=[0, 0])):
            with self.assertRaises(ValueError):
                inputs(dict(resume="一行\n", imported=[], preferences={**prefs, **invalid}))

    def test_missing_or_damaged_package(self):
        self.assertIsNone(optional_ranker(Path(__file__).with_name("absent-package"))[0])
        self.assertIsNone(optional_ranker(Path(__file__))[0])
        r = Ranker([job(1, "算法岗")])
        base = r.search("视觉", dict(direction="算法"), [])
        other = r.search("视觉", dict(direction="算法", strategy="shared"), [])
        self.assertIn("fallback", other["experiment"])
        self.assertEqual(base["jobs"], other["jobs"])


@unittest.skipUnless(BUNDLE.is_file(), "先执行 python -B -m tools.train_transfer")
class Ranking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = SharedRanker()
        cls.ranker = Ranker([job(0, "运营", group=1), job(1, "视觉算法"),
                             job(2, "视觉算法", requirements="硕士及以上。每周至少四天。"),
                             job(3, "视觉算法", requirements="硕士在读优先", end="2026-12-15"),
                             job(4, "视觉算法", requirements="", location="", description="")], cls.model)
        cls.p = dict(city="深圳", degree="本科", days=3, direction="视觉算法")

    def test_candidates_freeze_ranks_and_ties(self):
        default = self.ranker.search("Python", self.p, [])
        self.assertNotIn("comparison", default["jobs"][0])
        ids = {"c1", "c2", "c3", "c4"}
        reference = {}
        for k in METHODS:
            r = self.ranker.search("Python", dict(self.p, strategy=k), [])
            self.assertEqual(r["experiment"]["as_of"], AS_OF.isoformat())
            self.assertEqual(set(j["id"] for j in r["jobs"]), ids)
            for i, j in enumerate(r["jobs"], 1):
                info = j["comparison"]
                self.assertEqual(info["ranks"][k], i)
                self.assertEqual(info, reference.setdefault(j["id"], info))
                for side in ("text", "shared"):
                    m = info[side]
                    self.assertAlmostEqual(sum(v["contribution"] for v in m["terms"])+m["intercept"], m["logit"])
        self.assertLess(reference["c1"]["ranks"]["text"], reference["c2"]["ranks"]["text"])
        self.assertLess(reference["c2"]["ranks"]["text"], reference["c3"]["ranks"]["text"])
        self.assertFalse(reference["c3"]["minimum"])
        self.assertTrue(reference["c2"]["quotes"])
        self.assertFalse(reference["c4"]["city_known"])

    def test_strict_and_empty_lists(self):
        for k in METHODS:
            p = dict(self.p, strategy=k, mode="strict")
            r = self.ranker.search("视觉", p, [])
            self.assertEqual([j["id"] for j in r["jobs"]], ["c1"])
            self.assertEqual(self.ranker.search("视觉", dict(p, source="import"), [])["total"], 0)

    def test_variants_and_fallback(self):
        for city, degree, expected in [("", "", "S4"), ("深圳", "", "S5"),
                                        ("", "本科", "S7"), ("深圳", "本科", "S8")]:
            p = dict(self.p, city=city, degree=degree, strategy="shared")
            r = self.ranker.search("视觉", p, [])
            for j in r["jobs"]:
                m = j["comparison"]["shared"]
                self.assertEqual(m["model"], expected)
                self.assertEqual([t["field"] for t in m["terms"]], PLANS[expected])
        self.assertIn("fallback", self.ranker.search("视觉", {"strategy": "text"}, [])["experiment"])

    def test_selected_original_lines_and_score_parity(self):
        p = dict(self.p, strategy="shared", experience_lines=[1, 2])
        cv = "图像处理实验\nPython\n不会 SQL"
        result = self.ranker.search(cv, p, [], candidate_ids={"c1"})
        j = result["jobs"][0]
        self.assertEqual(j["evidence"], ["Python"])
        profile = Profile("视觉算法", "Python", frozenset(["深圳"]), "本科")
        x, _ = self.model.one(profile, [self.ranker.entries[1].posting()])
        self.assertEqual(self.model.explain("S8", x[0]), j["comparison"]["shared"])


class IndependentEvaluation(unittest.TestCase):
    def test_grades_conflicts_and_undefined_metrics(self):
        labels = {str(i): dict(grade=g, conflict=i == 1, unknown=i == 2)
                  for i, g in enumerate([1, 0, 1, 2, 1, 2, 0, 0, 0, 0])}
        m = metrics(labels, list(labels))
        self.assertEqual((m["first_high"], m["conflicts5"], m["unknown5"]), (4, 1, 1))
        self.assertAlmostEqual(m["ndcg5"], ndcg_score([[v["grade"] for v in labels.values()]],
                                                      [np.arange(10, 0, -1)], k=5))
        none = metrics(labels, ["6", "7", "8", "9"])
        self.assertIsNone(none["ndcg5"])
        self.assertIsNone(none["first_high"])

    def test_incomplete_wrong_version_and_contradiction_are_rejected(self):
        sample = [dict(key="synthetic")]
        a = dict(key="synthetic", grade=2, reason="合成测试", conflict=False, unknown=False, date="2026-12-16")
        obj = dict(schema=REVIEW, token="demo", labels=[a])
        self.assertIn("synthetic", validate(obj, "demo", sample))
        for bad in (dict(token="other"), dict(labels=[]), dict(labels=[dict(a, grade=True)]),
                    dict(labels=[dict(a, conflict=True)]), dict(labels=[dict(a, reason=" ")])):
            with self.assertRaises(ValueError):
                validate({**obj, **bad}, "demo", sample)
