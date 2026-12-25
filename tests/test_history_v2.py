"""All checks use synthetic data. No corpus, labels or training artifacts are required."""
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, ndcg_score, roc_auc_score

from tools import history_data as D, history_metrics as M, history_sampling as S


def fake():
    return pd.DataFrame({"user_id": list("aaaaabbbbcc"), "jd_no": list("12345123412"),
                         "delivered": [1,0,0,0,1,1,0,0,0,1,0],
                         "browsed":   [0,1,1,0,1,1,0,0,1,1,0]})


class DataBoundary(unittest.TestCase):
    def test_test_partition_blocked_before_io(self):
        with patch.object(pd, "read_parquet") as read:
            for call in (D.partition_keys, D.attach, D.cached):
                for part in ("test", "anything"):
                    with self.assertRaises(PermissionError):
                        call(part, None)
            read.assert_not_called()

    def test_reject_duplicate_unknown_and_unsorted(self):
        keys = fake()[D.KEYS]
        for bad in (fake(), keys.iloc[::-1], pd.concat([keys, keys]), keys.assign(jd_no=None)):
            with self.assertRaises(ValueError):
                D.check_keys(bad)
        x = pd.DataFrame(np.zeros((2, 35), dtype="float32"), columns=D.FULL)
        D.validate_x(x)
        for bad in (x.assign(browsed=0), x[x.columns[::-1]], x.astype(float),
                    x.assign(intent_title=np.float32(np.nan))):
            with self.assertRaises(ValueError):
                D.validate_x(bad)

    def test_transform_uses_trained_vocabulary_only(self):
        keys = fake()[D.KEYS].iloc[:1]
        users = pd.DataFrame([[["A"], ["编程"], "A", "编程", "本科", 2020, "未知", "代码"]],
                             columns=D.USER, index=pd.Index(["a"], name="user_id"))
        jobs = pd.DataFrame([["工程师", "A", "编程", "硕士", 5000, 6000, pd.Timestamp("2024-01-01"),
                              "305", "代码" * 90, 3]], columns=D.JOB, index=pd.Index(["1"], name="jd_no"))
        vec = D.F.new_vectorizer().fit(["编程 代码"] * 3)
        with patch.object(vec, "fit", side_effect=AssertionError), patch.object(
                vec, "fit_transform", side_effect=AssertionError):
            x = D.transform(vec, keys, users, jobs)
        self.assertEqual(x.loc[0, "degree_gap"], -1)
        self.assertEqual(x.loc[0, "pay_unknown"], 1)
        self.assertEqual(x.loc[0, "years_gap"], 1)
        self.assertNotIn("exp_body256", x)
        with self.assertRaises(ValueError):
            D.transform(vec, keys, users.assign(delivered=1), jobs)

    def test_locked_predictions_before_labels(self):
        rows = fake()
        order = []

        def predict(name):
            order.append(name)
            return np.full(len(rows), .25)

        def labels():
            order.append("labels")
            return rows

        models = {"low": (lambda: predict("low"), .25), "high": (lambda: predict("high"), .6)}
        with patch.object(M, "best_cut", side_effect=AssertionError):
            _, _, result = M.locked_replay(rows[D.KEYS], models, labels)
        self.assertEqual(order, ["low", "high", "labels"])
        self.assertEqual(result["high"]["classification"]["tp"], 0)
        self.assertEqual(result["low"]["classification"]["tp"], 4)
        with self.assertRaises(ValueError):
            M.locked_replay(rows[D.KEYS], models, lambda: rows.iloc[::-1])


class Sampling(unittest.TestCase):
    def test_weights_and_positive_without_browse(self):
        rows = fake()
        p, b, u = D.kinds(rows)
        self.assertTrue(p[0] and not b[0] and not u[0])
        groups = {k: (i, w) for k, i, w in S.full_groups(rows)}
        self.assertIn(0, groups["N1"][0])
        np.testing.assert_array_equal(groups["N1"][0], np.flatnonzero(p | b))
        w = groups["N2"][1]
        self.assertAlmostEqual(w[p].sum(), w[~p].sum())
        w = groups["N3"][1]
        self.assertAlmostEqual(w[p].sum(), p.sum())
        self.assertAlmostEqual(w[~p].sum(), (~p).sum())
        self.assertAlmostEqual(w[b].mean() / w[u].mean(), 4.)

    def test_matched_users_reproducible_per_user(self):
        rows = fake()
        for seed in S.SEEDS:
            a = list(S.matched_groups(rows, seed))
            b = list(S.matched_groups(rows, seed))
            for (name, idx, _), (_, other, _) in zip(a, b):
                np.testing.assert_array_equal(idx, other)
                z = rows.iloc[idx]
                self.assertTrue(z.index.is_unique)
                self.assertEqual(z[z.delivered == 0].groupby("user_id").size().to_dict(), {"a": 1, "b": 1})
                self.assertEqual(z.index[z.delivered == 1].tolist(), [0, 4, 5])
                if not name.startswith("M-mix"):
                    self.assertTrue(z.browsed[z.delivered == 0].eq(int(name.startswith("M-B"))).all())


class Metrics(unittest.TestCase):
    def test_ties_and_denominators(self):
        y = np.r_[np.zeros(9), 1, 0, 1, 0]
        score = np.r_[np.arange(11, 2, -1), 1, 1, 3, 5] / 11
        ev = M.Evaluation(np.r_[np.zeros(11), 1, 2], y)
        met, (ranks, _) = ev.validation(score)
        self.assertEqual((ev.counts["auc_users"], ev.counts["rank_users"], ev.counts["users"]), (1,2,3))
        self.assertAlmostEqual(ranks[0, 0], ndcg_score([y[:11]], [score[:11]], k=10))
        self.assertEqual(ranks[0, 1], .5)
        self.assertAlmostEqual(met["user_auc"], roc_auc_score(y[:11], score[:11]))
        self.assertEqual(M.best_cut(np.array([1,0,0,1]), np.array([.1,.2,.3,.4])), .1)

    def test_bootstrap_vs_expanded_rows_with_ties(self):
        rng = np.random.default_rng(48)
        uid = np.repeat(np.arange(6), [3,6,5,8,4,7])
        y = np.arange(len(uid)) % 2
        s = rng.integers(0, 6, size=len(y)) / 5
        ev = M.Evaluation(uid, y)
        draws = M.user_draws(6, repeats=20)
        actual = M.bootstrap(ev, s, *ev.validation(s), draws)
        for w, trial in zip(draws.astype(int), actual):
            people = np.repeat(np.arange(6), w)
            rows = np.concatenate([np.flatnonzero(uid == i) for i in people])
            expanded = np.repeat(np.arange(6), np.bincount(uid)[people])
            measured = M.Evaluation(expanded, y[rows]).validation(s[rows])[0]
            wanted = [roc_auc_score(y[rows], s[rows]), average_precision_score(y[rows], s[rows]),
                      measured["ndcg10"], measured["recall10"], measured["user_auc"]]
            np.testing.assert_allclose(trial, wanted, rtol=0, atol=1e-12)


if __name__ == "__main__":
    unittest.main()
