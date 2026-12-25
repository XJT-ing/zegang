"""Synthetic checks for validation-only SHAP explanations. No private inputs required."""
import unittest

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.special import expit

from tools import explain_tree as T, history_data as D, shap_analysis as A


class ExplanationTests(unittest.TestCase):
    def test_real_booster_batched_matches_single_pass(self):
        rng = np.random.default_rng(8)
        x = pd.DataFrame(rng.normal(size=(180, 35)).astype("float32"), columns=D.FULL)
        y = (x.iloc[:, 0] + x.iloc[:, 1] > 0).astype(int)
        clf = lgb.LGBMClassifier(n_estimators=6, num_leaves=4, min_child_samples=4,
                                 verbosity=-1, random_state=42, n_jobs=2).fit(x, y)
        phi, raw = T.explain_batch(clf.booster_, x, batch_size=23)
        np.testing.assert_array_equal(phi, clf.booster_.predict(x, pred_contrib=True, num_threads=2))
        scores = clf.predict_proba(x)[:, 1]
        errors = A.check_sum(phi, raw, scores)
        self.assertLess(errors["score"], 1e-12)
        with self.assertRaises(ValueError):
            T.explain_batch(clf.booster_, x[x.columns[::-1]])
        with self.assertRaises(ValueError):
            T.explain_batch(clf.booster_, x.assign(delivered=y))
        with self.assertRaises(ValueError):
            A.check_sum(phi + .001, raw, scores)
        with self.assertRaises(ValueError):
            A.check_sum(phi[:, :-1], raw, scores)

    def test_group_before_absolute_and_unequal_user_counts(self):
        phi = np.zeros((4, 35))
        phi[:, :2] = [[1,-1],[1,-1],[1,-1],[2,2]]
        grouped = A.group_values(phi)
        self.assertEqual(grouped.shape, (4, 7))
        np.testing.assert_array_equal(grouped[:, 0], [0,0,0,4])
        stats = A.importance(grouped, np.array([1,1,1,2]), list(A.GROUPS))
        self.assertEqual(stats["text"]["pair"], 1)
        self.assertEqual(stats["text"]["user"], 2)
        self.assertEqual(stats["text"]["within"], 0)

    def test_distribution_conserves_ties_and_zeros(self):
        z = np.zeros(5)
        info = A.distribution(z, z)
        self.assertEqual((info["negative"], info["positive"], info["zero"]), (0,0,5))
        self.assertEqual(info["counts"][1][25], 5)
        info = A.distribution(np.array([0,0,0,1,1]), np.array([-.1,0,0,.1,.2]))
        self.assertEqual([a["n"] if a else 0 for a in info["bands"]], [3,0,2])
        self.assertEqual(np.array(info["counts"]).sum(), 5)

    def test_decision_at_exact_threshold_uses_original(self):
        score = np.array([.1, .2, .4, .5])
        y = np.array([1,0,1,0], bool)
        cut = .4
        self.assertLess(np.nextafter(cut, 0), cut)
        self.assertEqual(A.confusion_examples(y, score, cut),
                         {"TP":(1,2),"FP":(1,3),"FN":(1,0),"TN":(1,1)})
        self.assertEqual(A.confusion_examples(y, score, 0)["FN"], (0,None))
        self.assertEqual(A.median_row(np.array([3,2,1,0]), score), 1)
        self.assertEqual(A.median_row(np.array([3,2,1,0]), np.array([.3,.2,.1,.9])), 0)

    def test_top10_tie_excluded_and_fixed_case(self):
        uid = np.repeat([1,2], 12)
        y = np.zeros(24, bool)
        y[[10, 23]] = True
        scores = np.tile(np.linspace(1, .1, 12), 2)
        scores[10] = scores[9]
        self.assertIsNone(A.ranking_example(uid[:12], y[:12], scores[:12]))
        r = A.ranking_example(uid, y, scores)
        self.assertEqual((r["eligible"], r["top"], r["actual"], r["rank_start"]), (1,12,23,12))

    def test_local_and_two_job_conservation(self):
        n = 12
        y = np.arange(n) == 11
        x = pd.DataFrame(np.zeros((n,35), dtype=np.float32), columns=D.FULL)
        raw = -np.arange(n)/10
        phi = np.zeros((n,36))
        phi[:, -1] = -1.
        phi[:, :10] = ((raw+1)/10)[:,None]
        linear = dict(mean=[0]*35, scale=[1]*35, weights=[0]*35, intercept=0.)
        samples, pair, _ = A.cases(np.zeros(n), y, expit(raw), .4, x, phi, raw, linear, np.full(n,.5))
        self.assertIsNone(samples["TP"]["example"])
        self.assertAlmostEqual(sum(k["delta"] for k in pair["waterfall"]), 1.1)
        self.assertAlmostEqual(sum(pair["difference"]), pair["raw_gap"])
        for a in (pair["higher"], pair["delivered"]):
            self.assertEqual(len(a["waterfall"]), 6)
            self.assertAlmostEqual(a["base"] + sum(k["delta"] for k in a["waterfall"]), a["raw"])
            self.assertEqual(a["linear"]["score"], .5)

    def test_empty_description_is_not_flag_only(self):
        x = pd.DataFrame(np.ones((2,35), dtype=np.float32), columns=D.FULL)
        x["body_missing"] = np.float32(0)
        copy = x.copy()
        z = A.without_body(x)
        pd.testing.assert_frame_equal(copy, x)
        pd.testing.assert_frame_equal(z.drop(columns=A.BODY), x.drop(columns=A.BODY))
        np.testing.assert_array_equal(z[A.BODY].to_numpy(), [[0,0,0,1],[0,0,0,1]])

    def test_no_path_or_test_override(self):
        for bad in ("../test", "a/b", ".", "X:"):
            with self.assertRaises(ValueError):
                T.locations("demo", bad)
        with self.assertRaises(PermissionError):
            D.development("test")


if __name__ == "__main__":
    unittest.main()
