"""预防把模板、缺失状态、候选规模产生的差异误读成岗位适配。"""
import json

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, ndcg_score

from eda_evaluate import load, diff, top_metrics, slices, fit, FULL, colnames, RESULTS, DATA, OUT


def check_rank():
    # 同分跨越前十截断点、候选只有1个、硬筛后空集、无正例、全并列、乱序不变。
    rng = np.random.default_rng(23)
    for n in [2, 5, 10, 11, 20, 250]:
        y = rng.integers(0, 2, n)
        y[0] = 1
        for pred in (rng.integers(0, 4, n), np.ones(n), rng.normal(size=n)):
            metric = top_metrics(y, pred, [slice(0,n)])[0]
            np.testing.assert_allclose(metric[0], ndcg_score([y], [pred], k=10))
            idx = rng.permutation(n)
            np.testing.assert_allclose(metric, top_metrics(y[idx], pred[idx], [slice(0,n)])[0])
    single = np.array([1])
    np.testing.assert_allclose(top_metrics(single,single,[slice(0,1)]),[[1,1,1]])
    assert top_metrics(1-single,single,[slice(0,1)]).size == 0
    y, s = np.array([1,0,1]), np.array([1,2,3])
    np.testing.assert_allclose(top_metrics(y,s,[slice(0,3)],np.zeros(3,bool)),[[0,0,0]])
    np.testing.assert_allclose(top_metrics(y,s,[slice(0,3)],np.array([1,0,0],bool)),
                               [[1/(1+1/np.log2(3)),.5,1]])
    np.testing.assert_allclose(top_metrics(np.r_[np.zeros(9),1,0], np.r_[np.arange(10,1,-1),1,1],
                                           [slice(0,11)])[0,1:], [.5,.5])


def duplicate_check(t, v, p):
    jobs = pd.read_parquet(DATA/"jobs.parquet",columns=["jd_no","jd_title","job_description"]).set_index("jd_no")
    jobs = jobs.loc[pd.unique(pd.concat([t.jd_no, v.jd_no],ignore_index=True))].fillna("")
    train = jobs.loc[t.jd_no.unique()]
    seen = v.jd_no.isin(train.index).to_numpy()
    exact = jobs.loc[v.jd_no].set_index(["jd_title","job_description"]).index.isin(
        train.set_index(["jd_title","job_description"]).index)
    names = v.jd_no.map(jobs.jd_title).isin(train.jd_title).to_numpy()
    cuts = {"seen_id":seen, "new_id_same_text":~seen & exact,
            "new_text":~exact, "new_title":~names}
    y = v.delivered.to_numpy(int)
    return {name:{"rows":int(idx.sum()), "positive":int(y[idx].sum()), "rate":float(y[idx].mean()),
                  "text_ap":float(average_precision_score(y[idx],p.B2.values[idx])),
                  "tree_ap":float(average_precision_score(y[idx],p.TREE.values[idx]))}
            for name, idx in cuts.items()}


def main():
    check_rank()
    t, v = load("train"), load("validation")
    p = pd.read_parquet(OUT/"validation_scores.parquet")
    assert p[["user_id","jd_no"]].equals(v[["user_id","jd_no"]])
    new = duplicate_check(t, v, p)
    parts = slices(v.user_id.to_numpy())
    d, j = v.delivered.to_numpy(int), v.joint_positive.to_numpy(int)
    yt, jt = t.delivered.to_numpy(int), t.joint_positive.to_numpy(int)
    # 整组移除可反映工龄的列，避免只删缺失标志后仍可由数值0反推。
    without = [c for c in colnames(FULL) if c not in
               ("years_gap","years_low","years_unknown","career_years","career_unknown","required_years")]
    sd, _ = fit(t[without],yt,v[without],True)
    sq, _ = fit(t.loc[yt==1,without],jt[yt==1],v[without],True)
    sj, _ = fit(t[without],jt,v[without],True)
    methods = {"all_D":p.TREE.values,"all_joint":p.feedback_DxQ.values,
               "no_year_D":sd,"no_year_joint":sd*sq,"no_year_direct":sj}
    def compare(label, key, ref):
        vals = {k:top_metrics(label,x,parts)[:,0] for k,x in methods.items()}
        return dict(**diff(vals[key], vals[ref]), first=vals[key].mean(), second=vals[ref].mean())
    tests = {"drop_year_d":compare(d,"no_year_D","all_D"),
             "drop_year_joint":compare(j,"no_year_joint","all_joint"),
             "other_feedback_lift":compare(j,"no_year_joint","no_year_D"),
             "other_direct_lift":compare(j,"no_year_direct","no_year_D")}
    lists = []
    for n in [1,10,50,100]:
        sub = [ix for ix in parts if ix.stop-ix.start >= n]
        before = top_metrics(d,p.B2.values,sub)[:,0]
        after = top_metrics(d,p.TREE.values,sub)[:,0]
        lists.append(dict(min_n=n,text=before.mean(),tree=after.mean(),**diff(after,before)))
    # 拆分训练集工龄未知原因，计算已投递对子中的认可记录率。
    paired = pd.read_parquet(DATA/"jobs.parquet", columns=["jd_no","min_years_code"]).set_index("jd_no")
    source = t.jd_no.map(paired.min_years_code)
    aligned = []
    for key, mask in [("empty",source.isna()), ("other_unknown",source.notna()&t.years_unknown.eq(1)),
                      ("known",t.years_unknown.eq(0))]:
        sub = t[mask]
        aligned.append(dict(name=key,pairs=len(sub),delivered=int(sub.delivered.sum()),
                            joint=int(sub.joint_positive.sum()),rate=sub.joint_positive.sum()/sub.delivered.sum()))
    # 在每个子集内部重算理想排序，两个方案使用完全相同的候选和用户。
    # 每人可能在两个子集中都出现，结果不加总，也不与全库 NDCG 直接比较。
    within = []
    for key, unknown in [("known",0), ("unknown",1)]:
        mask = v.years_unknown.eq(unknown).to_numpy()
        subparts = slices(v.user_id.to_numpy()[mask])
        keep_parts = [ix for ix in subparts if ix.stop - ix.start >= 10]
        target = j[mask]
        base = top_metrics(target,p.TREE.values[mask],keep_parts)[:,0]
        two = top_metrics(target,p.feedback_DxQ.values[mask],keep_parts)[:,0]
        within.append(dict(name=key, d=base.mean(), product=two.mean(), **diff(two,base)))
    out = {"cold":new,"robustness":tests,"min_candidates":lists,"train_year_diagnostics":aligned,
           "within_year_joint":within}
    (RESULTS/"stress.json").write_text(json.dumps(out,indent=2,allow_nan=False)+"\n",encoding="utf8")
    print("已验证并列、截断和空列表，已导出稳健性对照。")


if __name__ == "__main__":
    main()
