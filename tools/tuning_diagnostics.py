"""冻结后的验证诊断。只比较同一批历史案例和验证排序，不参与选模。"""
import argparse
import gzip
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.special import expit
from threadpoolctl import threadpool_limits

from . import history_data as D, history_v2 as H, history_metrics as M, model_io as io
from . import shap_analysis as A, explain_tree as E, freeze_classifiers as F
from .diagnose_history import read


def numeric(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def trace(trees, row, record_path=False):
    values, path = [], []
    for root in trees["starts"][:-1]:
        node = int(root)
        while trees["children_left"][node] != -1:
            j = int(trees["feature"][node])
            cut = float(trees["threshold"][node])
            left = float(row[j]) <= cut
            if record_path:
                path.append(dict(feature=D.FULL[j], value=float(row[j]), op="<=" if left else ">", cut=cut))
            node = int(trees["children_left" if left else "children_right"][node])
        values.append(float(trees["probability"][node, 1]))
    return dict(mean=sum(values)/len(values), count=len(values), path=path, tree_scores=values,
                quantiles=np.quantile(values,[0,.25,.5,.75,1]).tolist())


def run(run_id, verify):
    freeze = F.read_frozen(run_id)
    out, _ = H.paths(run_id)
    dest = out/"explanation"
    if not verify:
        D.require(not dest.exists(), "解释目录已存在，请用 --verify")
    parent,_ = H.paths(read(out/"plan.json")["parent"])
    folder = parent/"explanations/tree-v1"
    previous = read(folder/"manifest.json")
    D.require(previous["identity"]["validation_sha256"]==freeze["validation_sha256"],"上轮键或标签不同")
    for name,h in previous["files"].items():
        F.verify_hash(folder/name,h)
    old = read(folder/"summary.json")
    scores = pd.read_parquet(out/"frozen/validation_scores.parquet")
    keys = scores[D.KEYS]
    D.require(D.fingerprint(scores[D.KEYS+["delivered"]])==freeze["validation_sha256"],"验证行变化")
    x = D.cached("validation", keys)
    ev = M.Evaluation(scores.user_id, scores.delivered)
    w = freeze["decisions"]["winners"]
    main = freeze["decisions"]["primary"]
    gb = main if main=="GB_N3" else w["GB"]
    def file(k):
        return H.ROOT/freeze["models"][k]["file"]
    tree = lgb.Booster(model_str=numeric(file(gb))["booster"])
    values, raw = E.explain_batch(tree,x)
    errors = A.check_sum(values,raw,scores[gb].to_numpy())
    attrs = A.importance(values[:,:-1],ev.uid,D.FULL)
    for k,v in attrs.items():
        v["old_pair"] = old["features"][k]["pair"]
        v["old_rank"] = old["features"][k]["pair_rank"]
    group = A.importance(A.group_values(values[:,:-1]),ev.uid,list(A.GROUPS))
    cases = {}
    with np.load(file(w["RF"]),allow_pickle=False) as z:
        rf = dict(z)
    with np.load(file(w["DT"]),allow_pickle=False) as z:
        dt = dict(z)
    lr = numeric(file(w["LR"]))
    for label, i in previous["positions"].items():
        if i is None:
            continue
        row = x.iloc[i].to_numpy()
        decision = trace(dt,row,True)
        forest = trace(rf,row)
        terms = io.components(lr,row[None,:])[0]
        linear = expit(terms.sum()+lr["intercept"])
        for k,s in [(w["LR"],linear),(w["RF"],forest["mean"]),(w["DT"],decision["mean"])]:
            np.testing.assert_allclose(s,scores[k].iloc[i],rtol=0,atol=1e-12)
        cases[label] = dict(label=int(ev.y[i]),scores={k:float(scores[k].iloc[i])
                             for k in dict.fromkeys(["TREE",*w.values(),main,gb])},
                             linear=dict(intercept=lr["intercept"],terms=terms.tolist()),
                             tree=decision,forest=forest,boosted=dict(base=values[i,-1],phi=values[i,:-1].tolist()))
    ranks = {}
    for k in dict.fromkeys(["TREE",main,*w.values()]):
        z = M.E.top_metrics(ev.y,scores[k].to_numpy(),ev.parts)
        ranks[k] = z[:,0]
    changes = ranks[main]-ranks["TREE"]
    diffs = dict(better=int((changes>1e-10).sum()),worse=int((changes< -1e-10).sum()),
                 same=int((np.abs(changes)<=1e-10).sum()),denominator=len(changes))
    stats = dict(model=gb,primary=main,base=values[0,-1],old_base=old["base"],features=attrs,
                 groups=group,error=errors,cases=cases,ndcg_change=diffs,source=io.digest(Path(__file__)),
                 parent_sha256=io.digest(folder/"manifest.json"),frozen_sha256=io.digest(out/"frozen/manifest.json"))
    if verify:
        F.same(stats,read(dest/"diagnostics.json"),"验证诊断复核失败")
        with np.load(dest/"boosted.npz",allow_pickle=False) as z:
            np.testing.assert_array_equal(z["contributions"],values)
            np.testing.assert_array_equal(z["raw"],raw)
    else:
        dest.mkdir()
        np.savez_compressed(dest/"boosted.npz",contributions=values,raw=raw,columns=np.asarray(D.FULL+["base"]))
        io.write_report(dest/"diagnostics.json",stats)
    print("验证诊断",gb,errors,diffs,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id",required=True)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    with threadpool_limits(limits=2):
        run(args.run_id,args.verify)
