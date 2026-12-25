"""仅对合成候选或临时目录检查最终评价，不访问项目的测试数据。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from tools import evaluate_holdout as E, history_data as D, history_metrics as M


class Holdout(unittest.TestCase):
    def setUp(self):
        self.keys = pd.DataFrame(dict(user_id=[1, 1, 1, 2, 2, 2], jd_no=list("abcdef")))
        self.data = self.keys.assign(delivered=[1, 0, 0, 1, 0, 0], browsed=[1, 1, 0, 1, 0, 1],
                                     event_rows=[1, 1, 2, 1, 2, 2], conflicting_flags=[False]*6)
        self.scores = self.keys.assign(**{k: [.5, .7, .4, .7, .2, .3] for k in E.NAMES})
        self.train = pd.DataFrame(dict(user_id=[9], jd_no=["a"]))
        self.missing = np.zeros(6, dtype=bool)

    def test_reject_duplicate_cross_split_and_missing_user(self):
        mapping = pd.Series({1:"test", 2:"test", 3:"validation", 9:"train"})
        val = pd.DataFrame(dict(user_id=[3], jd_no=["b"]))
        with patch.object(E, "SIZE", dict(pairs=6, users=2)), patch.object(pd,"read_parquet") as load:
            load.return_value = self.keys.iloc[::-1]
            pd.testing.assert_frame_equal(E.test_keys(mapping,self.train,val),self.keys)
            self.assertEqual(load.call_args.kwargs["columns"], D.KEYS)
            for bad in (self.keys.iloc[[0,0,2,3,4,5]], self.keys.replace({2:9}), self.keys.iloc[:3]):
                load.return_value = bad
                with self.assertRaises(ValueError):
                    E.test_keys(mapping, self.train, val)

    def test_guard_no_labels_before_all_scores_and_roundtrip(self):
        read = pd.read_parquet
        with TemporaryDirectory() as folder, patch.object(E,"SIZE",dict(pairs=6,users=2)):
            out = Path(folder)
            def load(path, **kwargs):
                if path.name == "pairs.parquet":
                    self.assertTrue((out/"predicted.json").is_file())
                    pd.testing.assert_frame_equal(read(out/"scores.parquet"), self.scores)
                    self.assertEqual(kwargs["columns"], D.KEYS+D.AUDIT)
                    return self.data.iloc[::-1]
                return read(path, **kwargs)
            with patch.object(pd, "read_parquet", side_effect=load) as reader:
                bad = [self.scores.drop(columns=["N3"]), self.scores.assign(RF02=np.nan),
                       self.scores.iloc[::-1], self.scores.iloc[:-1]]
                for scores in bad:
                    with self.assertRaises(ValueError):
                        E.save_then_attach(out, scores, self.train, self.missing)
                reader.assert_not_called()
                rows = E.save_then_attach(out, self.scores, self.train, self.missing)
                pd.testing.assert_frame_equal(rows[D.KEYS+D.AUDIT], self.data)
                self.assertEqual(sum(c.args[0].name=="pairs.parquet" for c in reader.call_args_list), 1)

    def test_invalid_joins(self):
        for flags in [self.data.iloc[:-1], self.data.iloc[[0,0,2,3,4,5]], self.data.assign(browsed=2),
                      self.data.assign(delivered=0.5), self.data.assign(jd_no=list("abcdeX"))]:
            with self.assertRaises(ValueError):
                E.labels(self.scores, flags, self.train, self.missing)

    def test_threshold_inclusive_no_selection_and_paired_zero(self):
        rows = E.labels(self.scores, self.data, self.train, self.missing)
        f = dict(models={k:dict(threshold=.5) for k in E.NAMES}, evaluation=dict(comparisons=[E.MAIN]))
        with patch.object(M,"best_cut",side_effect=AssertionError("不可重选阈值")), \
                patch.object(M,"user_draws",return_value=np.array([[1.,1.],[2.,0.],[0.,2.]])):
            result = E.measure(f, self.scores, rows)
        cls = result["metrics"]["RF02"]["classification"]
        self.assertEqual((cls["tp"],cls["fp"],cls["fn"],cls["tn"]), (2,1,0,3))
        for ci in result["comparisons"]["RF02_vs_TREE"].values():
            self.assertEqual((ci["delta"],ci["low"],ci["high"],ci["valid"]), (0,0,0,3))

    def test_no_overwrite_even_when_partial(self):
        with TemporaryDirectory() as folder, patch.object(E,"DEST",Path(folder)), \
                patch.object(E,"preflight") as preflight, patch.object(E,"predict") as predict:
            with self.assertRaises(ValueError):
                E.evaluate_once()
            preflight.assert_not_called()
            predict.assert_not_called()

    def test_missing_freeze_fails_before_prediction(self):
        with TemporaryDirectory() as folder, patch.object(E,"FROZEN",Path(folder)), \
                patch.object(E,"DEST",Path(folder)/"out"), patch.object(E,"test_keys") as keys:
            with self.assertRaises(ValueError):
                E.evaluate_once()
            keys.assert_not_called()
            self.assertFalse(E.DEST.exists())


if __name__ == "__main__":
    unittest.main()
