"""Regression checks with synthetic trees and no access to holdout records."""
import os
from functools import lru_cache
from math import comb
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from tools import rf02_kernel as K, rf02_nodes as N, rf02_pilot as P
from tools import rf02_comparison as C, rf02_local as L


@lru_cache(maxsize=12)
def subsets(d):
    # Subsets of all *other* distinct features on a path. SHAP's dummy axiom
    # lets us leave out the columns not used on that path.
    mask = (np.arange(2**(d-1))[:, None] >> np.arange(d-1)) & 1
    weight = [1/(d*comb(d-1, int(n))) for n in mask.sum(axis=1)]
    return mask.astype(bool), np.array(weight)


def exhaustive_path_sum(tree, x):
    """Independent leaf-wise subset enumeration, without the SHAP extension."""
    left, right, col, cut, p, count = tree
    result = np.zeros(len(x))

    def visit(node, features):
        if left[node] != -1:
            k = col[node]
            missing, present = features.get(k, (1., 1.))
            for child, follow in [(left[node], x[k] <= cut[node]), (right[node], x[k] > cut[node])]:
                branch = missing*count[child]/count[node], present*follow
                visit(child, {**features, k: branch})
            return
        z, o = np.array(list(features.values())).T
        mask, weights = subsets(len(z))
        for i, k in enumerate(features):
            others = np.arange(len(z)) != i
            path = np.where(mask, o[others], z[others]).prod(axis=1)
            result[k] += p[node]*(o[i]-z[i])*(weights @ path)

    visit(0, {})
    return result


class NodeTests(unittest.TestCase):
    def setUp(self):
        self.tree = dict(starts=np.array([0, 3, 6]), children_left=np.array([1, -1, -1, 4, -1, -1]),
                         children_right=np.array([2, -1, -1, 5, -1, -1]),
                         feature=np.array([0, -2, -2, 1, -2, -2]),
                         threshold=np.array([.5, -2, -2, 1., -2, -2]))

    def test_offsets(self):
        left, right, _, _ = N.local(self.tree, 1)
        np.testing.assert_array_equal(left, [1, -1, -1])
        np.testing.assert_array_equal(right, [2, -1, -1])

    def test_cross_tree_and_duplicate_child(self):
        for bad in (2, 5, 6):
            self.tree["children_left"][3] = bad
            with self.assertRaises(ValueError):
                N.local(self.tree, 1)

    def test_bootstrap_duplicates_and_equal_threshold(self):
        x = np.array([[0., 1.], [0., 2.], [1., 2.], [.5, 0.]]*8, dtype=np.float32)
        y = np.array([1, 0, 1, 0]*8, dtype=np.int32)
        seed = 42
        draws = np.random.RandomState(seed).randint(len(x), size=len(x), dtype=np.int32)
        self.assertLess(len(set(draws)), len(x))
        for t, col, cut in [(0, 0, .5), (1, 1, 1.)]:
            got = N.restore_one(self.tree, t, seed, x, y)
            branch = x[draws, col] <= cut
            for i, indices in enumerate((draws, draws[branch], draws[~branch])):
                np.testing.assert_array_equal(got[i], np.bincount(y[indices], minlength=2))

    def test_rng_order(self):
        seeds = N.tree_seeds()
        self.assertEqual(len(seeds), 160)
        self.assertEqual(seeds[0], 1608637542)
        np.testing.assert_array_equal(seeds, np.random.RandomState(42).randint(2**31-1, size=160))

    @unittest.skipUnless((Path(os.getenv("TEMP", "."))/K.PYD).is_file(), "需先在临时目录准备官方 SHAP 扩展")
    def test_hand_calculated_tree(self):
        self.assertLessEqual(K.toy()["max_abs_error"], 1e-12)

    @unittest.skipUnless(N.NODE_FILE.is_file() and (Path(os.getenv("TEMP", "."))/K.PYD).is_file(),
                         "仅在本机节点存档和 SHAP 扩展同时存在时验证真实树")
    def test_actual_probes_by_subset_enumeration(self):
        identity, _, forest, counts, _, _, x = P.context()
        row = x.iloc[identity["positions"]["TP"]].to_numpy()
        for t in N.PROBES:
            a, b = forest["starts"][t:t+2]
            tree = (*N.local(forest, t), forest["probability"][a:b, 1], counts[a:b].sum(axis=1))
            independent = exhaustive_path_sum(tree, row)
            values = K.explain(K.dense([tree]), row[None, :])[0, :-1]
            np.testing.assert_allclose(values, independent, rtol=0, atol=1e-12)

    def test_wrong_base_not_masked_by_zero_sum(self):
        values = np.zeros((1, 36))
        values[0, -1] = .12
        expected = np.array([.12])
        P.score_errors(values, expected, .12)
        values[0, -1], values[0, 0] = .125, -.005
        with self.assertRaises(ValueError):
            P.score_errors(values, expected, .12)

    def test_reconstruction_and_nonfinite(self):
        values = np.zeros((2, 36))
        for error in (1.1e-6, np.nan, np.inf):
            values[1, 0] = error
            with self.assertRaises(ValueError):
                P.score_errors(values, np.zeros(2), 0)

    def test_preserve_previous_results(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/"data.json"
            N.save(file, b"original")
            N.save(file, b"original", True)
            with self.assertRaises(ValueError):
                N.save(file, b"altered")
            self.assertEqual(file.read_bytes(), b"original")


class AnalysisTests(unittest.TestCase):
    def test_missing_vs_valid_zero(self):
        x = pd.DataFrame(np.zeros((4, 35), np.float32), columns=N.D.FULL)
        x.loc[0, ["body_missing", "pay_unknown", "degree_unknown", "years_unknown"]] = 1
        x.loc[1, "exp_missing"] = 1
        x.loc[2, "exp_body96"] = .02
        x.loc[3, "pay_overlap"] = 1
        x["exp_chars_log"] = np.log1p([50, 0, 51, 301]).astype(np.float32)
        masks = L.partitions(x)
        for pairs in masks.values():
            np.testing.assert_array_equal(np.sum([m for _, m in pairs], axis=0), 1)
        np.testing.assert_array_equal(masks["exp_body96"][0][1], [1, 1, 0, 0])
        np.testing.assert_array_equal(masks["exp_body96"][1][1], [0, 0, 0, 1])
        np.testing.assert_array_equal(masks["pay_overlap"][1][1], [0, 1, 1, 0])
        np.testing.assert_array_equal(masks["degree_gap"][2][1], [0, 1, 1, 1])
        np.testing.assert_array_equal(masks["exp_chars_log"][1][1], [1, 0, 0, 0])
        np.testing.assert_array_equal(masks["exp_chars_log"][2][1], [0, 0, 1, 0])

    def test_classification_tie_and_ranking_bounds(self):
        score = .1261745847056361
        pool = np.array([score, np.nextafter(score, 0.), score, .20])
        self.assertEqual(L.rank_interval(pool, score), [2, 3])
        np.testing.assert_array_equal(pool >= score, [True, False, True, True])

    def test_group_membership(self):
        mask = C.group_masks()
        np.testing.assert_array_equal(mask[0], False)
        np.testing.assert_array_equal(mask[-1], True)
        for j, col in enumerate(N.D.FULL):
            flag = next(1 << i for i, group in enumerate(C.A.GROUPS.values()) if col in group)
            np.testing.assert_array_equal(mask[:, j], (np.arange(128) & flag) > 0)

    def test_shapley_main_effect_and_interaction(self):
        idx = np.arange(128)
        game = 2.+3.*((idx & 1) != 0)-4.*((idx & 6) == 6)
        values, _ = C.group_shapley(np.stack((game, 5.-game), axis=-1)[None, :, :])
        np.testing.assert_allclose(values[0, :, 0], [3, -2, -2, 0, 0, 0, 0], rtol=0, atol=1e-12)
        np.testing.assert_allclose(values[0, :, 1], -values[0, :, 0], rtol=0, atol=1e-12)

    def test_incomplete_game_rejected(self):
        with self.assertRaises(ValueError):
            C.group_shapley(np.zeros((1, 127, 2)))


if __name__ == "__main__":
    unittest.main()
