"""阶段四回归。使用合成数据，不读取项目的行为数据。"""
from collections import Counter
import json
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.tree import DecisionTreeClassifier

from tools import tuning_models as T, history_data as D, freeze_classifiers as F


class Search(unittest.TestCase):
    def setUp(self):
        self.jobs = T.schedule()
        self.names = [r["name"] for r in self.jobs] + [*T.PRIOR,T.COMBO]
        self.m = {k:dict(auc=.51, ap=.10, ndcg10=.22) for k in self.names}
        self.m["TREE"].update(auc=.57,ap=.17,ndcg10=.25)

    def test_budget_seeds_and_domains(self):
        self.assertEqual(T.schedule(), self.jobs)
        self.assertEqual([r["name"] for r in self.jobs[:4]], list(T.FIXED.values()))
        self.assertEqual(Counter(t["family"] for t in self.jobs[4:]), T.BUDGET)
        self.assertEqual(len({json.dumps(t["params"],sort_keys=True) for t in self.jobs}),31)
        for item in self.jobs[4:]:
            self.assertEqual(item["weight"],"N0")
            grid = T.GRID[item["family"]]
            for name,value in item["params"].items():
                if name in grid:
                    self.assertIn(value, grid[name])
                else:
                    self.assertEqual(value,T.BASE[item["family"]][name])

    def test_no_rounding_and_tie_order(self):
        self.m["DT02"].update(auc=.555,ap=.2,ndcg10=.3)
        self.m["DT06"].update(auc=.555,ap=.2,ndcg10=.3)
        self.assertEqual(T.winners(self.m,self.jobs)["DT"],"DT02")
        self.m["DT06"]["ndcg10"] += 1e-11
        self.assertEqual(T.winners(self.m,self.jobs)["DT"],"DT06")
        self.m["DT02"]["ap"] += 1e-11
        self.assertEqual(T.winners(self.m,self.jobs)["DT"],"DT02")
        self.m["DT06"]["auc"] += 1e-11
        self.assertEqual(T.winners(self.m,self.jobs)["DT"],"DT06")

    def test_original_can_win_and_duplicates_removed(self):
        self.m["RF00"].update(auc=.60,ap=.169999999,ndcg10=.26)
        self.m["N2"].update(auc=.58,ap=.2,ndcg10=.249999999)
        d=T.selection(self.m,self.jobs)
        self.assertEqual(d["unrestricted"],"RF00")
        self.assertEqual(d["primary"],"TREE")
        self.assertNotIn(T.COMBO,d["pool"])
        self.assertEqual(len(d["holdout"]),len(set(d["holdout"])))
        self.assertTrue(all(a!=b for a,b in d["comparisons"]))
        self.assertEqual(T.combination(self.m,self.jobs)["params"],T.BASE["GB"])

    def test_strict_auc_improvement_and_equal_guardrails(self):
        self.m["N1"].update(auc=.57,ap=.20,ndcg10=.26)
        self.assertEqual(T.selection(self.m,self.jobs)["primary"],"TREE")
        self.m["RF03"].update(auc=.571,ap=.17,ndcg10=.25)
        self.assertEqual(T.selection(self.m,self.jobs)["primary"],"RF03")
        self.m["N2"].update(auc=.572,ap=.171,ndcg10=.25)
        self.assertIn("N2",T.selection(self.m,self.jobs)["holdout"])

    def test_combo_uses_best_n0_and_can_be_selected(self):
        self.m["GB05"].update(auc=.59,ap=.16,ndcg10=.24)
        self.m[T.COMBO].update(auc=.58,ap=.17,ndcg10=.26)
        combo=T.combination(self.m,self.jobs)
        self.assertEqual((combo["weight"],combo["parent"]),("N3","GB05"))
        self.assertEqual(combo["params"],next(r["params"] for r in self.jobs if r["name"]=="GB05"))
        d=T.selection(self.m,self.jobs)
        self.assertEqual(d["primary"],T.COMBO)
        self.assertEqual(d["unrestricted"],"GB05")


class Replay(unittest.TestCase):
    def test_single_tree_and_forest_roundtrip(self):
        rng=np.random.default_rng(42)
        x=pd.DataFrame(rng.normal(size=(1000,35)).astype("float32"),columns=D.FULL)
        y=(x.iloc[:,0]+.2*x.iloc[:,2] > .3).astype(int)
        for model in [DecisionTreeClassifier(random_state=42,max_depth=16),
                      RandomForestClassifier(n_estimators=8,random_state=42,max_depth=8,n_jobs=1)]:
            model.fit(x,y)
            parts=T.numeric_trees(getattr(model,"estimators_",[model]))
            np.testing.assert_array_equal(T.tree_score(parts,x),model.predict_proba(x)[:,1])
            with self.assertRaises(ValueError):
                T.tree_score(parts,x[x.columns[::-1]])
            with self.assertRaises(ValueError):
                T.tree_score(parts,x.assign(browsed=1))

    def test_split_at_exact_threshold_and_invalid_child(self):
        x=pd.DataFrame(np.zeros((3,35),dtype="float32"),columns=D.FULL)
        x.iloc[:,0]=np.array([0,1,2],dtype="float32")
        f=dict(starts=np.array([0,3]), children_left=np.array([1,-1,-1]),
               children_right=np.array([2,-1,-1]), feature=np.array([0,-2,-2]),
               threshold=np.array([1.,-2.,-2.]),probability=np.array([[.5,.5],[1.,0.],[0.,1.]]))
        np.testing.assert_array_equal(T.tree_score(f,x),[0.,0.,1.])
        f["children_right"][0]=3
        with self.assertRaises(ValueError):
            T.tree_score(f,x)

    def test_test_gate_and_unfrozen_plan(self):
        with patch.object(pd,"read_parquet") as read:
            with self.assertRaises(PermissionError):
                D.attach("test",None)
            read.assert_not_called()
        with self.assertRaises(ValueError):
            F.validate_manifest(dict(schema="history-v2-stage4",frozen=False))
        with self.assertRaises(ValueError):
            F.validate_manifest(dict(schema="history-v2-stage4",frozen=True,thresholds_locked=True,
                                     independent_test="pending",test_access=True))


if __name__=="__main__":
    unittest.main()
