"""Synthetic checks for frozen validation job strata. No local datasets required."""
import unittest
import numpy as np
from tools.job_seen import MODELS, summarize, top_weights


def evaluate(users, known, y, scores):
    return summarize(users, np.asarray(known, bool), y, {model: scores for model in MODELS})


class JobSeenTest(unittest.TestCase):
    def test_fractional_cross_layer_cutoff(self):
        # Nine strict leaders, three tied at rank ten. One positive in each layer in that tie.
        rows, checks = evaluate([0]*12, [1]*10+[0,0], [0]*9+[1,1,0], [0.8]*9+[0.5]*3)
        for name in MODELS:
            self.assertEqual(checks[name]["boundary_tie_users"], 1)
            self.assertAlmostEqual(rows["seen"][name+"_hits10"], 1/3)
            self.assertAlmostEqual(rows["unseen"][name+"_hits10"], 1/3)
            self.assertAlmostEqual(rows["all"][name+"_hits10"], 2/3)
            self.assertAlmostEqual(rows["all"][name+"_recall10"], 1/3)

    def test_unseen_rank_eleven_does_not_become_one(self):
        rows, _ = evaluate([0]*11, [1]*10+[0], [0]*10+[1], [0.7]*10+[0.2])
        self.assertEqual(rows["unseen"]["TREE_hits10"], 0)
        self.assertIsNone(rows["unseen"]["RF02_auc"])
        self.assertIsNone(rows["seen"]["TREE_ap"])
        self.assertIsNone(rows["seen"]["RF02_recall10"])

    def test_macro_uses_only_users_with_layer_positives(self):
        # First user hits 1 of 2. Second hits 1 of 1. Third has no positives.
        rows, _ = evaluate([0]*11+[1,2], [1]*12+[0], [1]+[0]*9+[1,1,0], list(range(11))+[0,0])
        self.assertEqual(rows["seen"]["recall_users"], 2)
        self.assertEqual(rows["unseen"]["recall_users"], 0)
        self.assertAlmostEqual(rows["seen"]["RF02_recall10"], .75)
        self.assertEqual(rows["seen"]["RF02_hits10"], 2)
        self.assertEqual(rows["seen"]["RF02_minus_TREE_ap"], 0.)

    def test_short_list_and_tied_scores(self):
        np.testing.assert_array_equal(top_weights(np.zeros(4)), np.ones(4))
        np.testing.assert_allclose(top_weights(np.zeros(20)), np.full(20, .5))
        with self.assertRaises(ValueError):
            top_weights(np.array([np.nan]))

    def test_direction_and_no_positive_stratum(self):
        labels = np.array([1]+[0]*10)
        rows, _ = summarize(np.zeros(11), np.ones(11, bool), labels,
                            {"TREE":1-labels, "RF02":labels})
        self.assertEqual(rows["all"]["RF02_minus_TREE_auc"], 1)
        self.assertEqual(rows["all"]["RF02_minus_TREE_recall10"], 1)
        self.assertIsNone(rows["unseen"]["RF02_minus_TREE_auc"])

    def test_split_user_rejected(self):
        with self.assertRaises(ValueError):
            evaluate([0,1,0], [1,1,0], [1,0,1], [1,0,1])
