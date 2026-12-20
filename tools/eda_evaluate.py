"""特征消融和验证集诊断。不访问测试分区。"""
from itertools import chain
import json
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, precision_recall_curve
from sklearn.preprocessing import StandardScaler
from lightgbm import LGBMClassifier

if __package__:
    from .eda_features import COLS, GROUPS, DATA, OUT, ROOT, normalize
else:
    from eda_features import COLS, GROUPS, DATA, OUT, ROOT, normalize

RESULTS = ROOT / "results" / "eda"
TARGET = ["delivered", "joint_positive", "satisfied_given_delivery"]
BASE = ["title", "body96"]
REL = ["preference", "education", "experience", "salary"]
FULL = BASE + REL + ["profile", "posting"]


def load(part):
    assert part in ("train", "validation")
    x = pd.read_parquet(OUT / f"{part}.parquet")
    labels = pd.read_parquet(DATA / "pairs.parquet", columns=["user_id", "jd_no", *TARGET],
                             filters=[("split", "=", part)])
    assert list(x.columns[2:]) == COLS and len(x) == len(labels)
    x = x.merge(labels, how="left", on=["user_id", "jd_no"], validate="one_to_one", sort=False)
    assert x.delivered.notna().all() and x.user_id.is_monotonic_increasing
    assert x.satisfied_given_delivery.isna().equals(x.delivered.eq(0))
    return x


def slices(keys):
    bounds = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1], True])
    return [slice(a, b) for a, b in zip(bounds[:-1], bounds[1:])]


def top_metrics(y, score, parts, keep=None):
    """同分取并列组平均收益。硬筛也保留筛前正例和理想 DCG 的分母。"""
    discount = 1 / np.log2(np.arange(2, 12))
    dcg = np.cumsum(discount)
    out = []
    for ix in parts:
        sub, s = y[ix], score[ix]
        positives = int(sub.sum())
        if not positives:
            continue
        if keep is not None:
            sub, s = sub[keep[ix]], s[keep[ix]]
        if not len(sub):
            out.append((0., 0., 0.))
            continue
        order = np.argsort(-s, kind="stable")
        values = s[order]
        start = np.flatnonzero(np.r_[True, values[1:] != values[:-1]])
        counts = np.diff(np.r_[start, len(values)])
        mean = np.add.reduceat(sub[order].astype(float), start) / counts
        hit = np.repeat(mean, counts)[:10]
        out.append((hit @ discount[:len(hit)] / dcg[min(positives, 10)-1],
                    hit.sum()/positives, hit.sum()))
    return np.array(out)


def diff(x, ref):
    delta = np.asarray(x) - np.asarray(ref)
    rng = np.random.default_rng(42)
    estimates = rng.choice(delta, (2000, len(delta)), replace=True).mean(axis=1)
    return {"delta": float(delta.mean()), "low": float(np.quantile(estimates, .025)),
            "high": float(np.quantile(estimates, .975)), "users": len(delta),
            "wins": int((delta > 1e-10).sum()), "losses": int((delta < -1e-10).sum())}


def fit(x, y, z, tree=False):
    if tree:
        model = LGBMClassifier(n_estimators=110, learning_rate=.055, num_leaves=23, min_child_samples=120,
                               random_state=42, verbosity=-1, n_jobs=2, deterministic=True, force_col_wise=True)
        return model.fit(x, y).predict_proba(z)[:, 1], model
    scaler, model = fit_linear(x, y)
    return model.predict_proba(scaler.transform(z))[:, 1], model


def fit_linear(x, y):
    scaler = StandardScaler().fit(x)
    model = LogisticRegression(C=1, max_iter=400, tol=1e-7, solver="lbfgs")
    model.fit(scaler.transform(x), y)
    assert model.n_iter_.max() < 400
    return scaler, model


def colnames(groups):
    return list(chain.from_iterable(GROUPS[k] for k in groups))


def curves(y, score):
    p, r, _ = precision_recall_curve(y, score)
    # 按召回率取点。不要把绘图用的精度 1、召回 0 的终点当成实测值。
    inds = np.unique(np.searchsorted(-r, -np.linspace(1, .001, 501))).clip(max=len(p)-2)
    return [[round(float(r[i]), 6), round(float(p[i]), 6)] for i in inds]


def plan_checks(va, y, tr, yt, parts, scores):
    """手工重合规则，及原计划的窄特征集，均不改变候选列表。"""
    u = pd.read_parquet(DATA/"users.parquet",columns=["user_id","desired_roles","experience"])
    j = pd.read_parquet(DATA/"jobs.parquet",columns=["jd_no","jd_title","jd_sub_type"])
    u = u.set_index("user_id").loc[va.user_id.unique()]
    j = j.set_index("jd_no").loc[va.jd_no.unique()]
    def grams(text):
        clean = normalize(text)
        return {clean[i:i+2] for i in range(len(clean)-1)}
    def jac(a, b):
        return len(a & b)/max(1, len(a | b))
    user_terms = {i:(grams(" ".join(r)),grams(e)) for i,r,e in u.itertuples(name=None)}
    job_terms = {i:grams(f"{title} {role or ''}") for i,title,role in j.itertuples(name=None)}
    raw = np.array([sum(jac(a, job_terms[jid]) for a in user_terms[uid])/2
                    for uid,jid in zip(va.user_id,va.jd_no)])
    cols = colnames(BASE) + ["city_match","role_match","role_unknown"] + GROUPS["education"]
    plans = {"E1":cols, "E1_no_city":[c for c in cols if c!="city_match"],
             "E1_no_role":[c for c in cols if c not in ("role_match","role_unknown")], "E2":cols}
    refs = {"Jaccard":"B1","E1":"B2","E1_no_city":"E1","E1_no_role":"E1","E2":"E1"}
    preds = {"Jaccard":raw, **{k:fit(tr[a], yt, va[a], tree=k=="E2")[0] for k,a in plans.items()}}
    out = {}
    for k,pred in preds.items():
        m = top_metrics(y,pred,parts)
        scores[k] = m[:,0]
        out[k] = dict(columns=plans.get(k,[]), ap=average_precision_score(y,pred),
                      ndcg=m[:,0].mean(), recall=m[:,1].mean(), ref=refs[k],
                      vs_ref=diff(m[:,0],scores[refs[k]]))
    return out


def threshold(y, score):
    p, r, cuts = precision_recall_curve(y, score)
    fs = 2 * p[:-1] * r[:-1] / np.maximum(p[:-1]+r[:-1], 1e-15)
    best = int(np.argmax(fs))
    pred = score >= cuts[best]
    return dict(threshold=cuts[best], precision=p[best], recall=r[best], f1=fs[best],
                tp=int(y[pred].sum()), fp=int((1-y[pred]).sum()),
                fn=int(y[~pred].sum()), tn=int((1-y[~pred]).sum()))


def run():
    tr, va = load("train"), load("validation")
    assert set(tr.user_id).isdisjoint(va.user_id)
    parts = slices(va.user_id.values)
    d, j = va.delivered.to_numpy(int), va.joint_positive.to_numpy(int)
    yt, jt = tr.delivered.to_numpy(int), tr.joint_positive.to_numpy(int)
    predictions, user_scores, joint_scores = {}, {}, {}
    rows, weights = [], {}
    plans = {"B0": [], "B1": ["title"], "B2": BASE, "B256": ["title","body256"],
             "P": BASE+["preference"], "R": BASE+REL, "ALL": FULL, "TREE": FULL,
             "CONTEXT": ["profile", "posting"]}
    for k in REL + ["profile", "posting", "body96", "title"]:
        plans["minus_"+k] = [g for g in FULL if g != k]
    for key, groups in plans.items():
        cols = colnames(groups)
        if key == "B0":
            s = np.full(len(d), yt.mean())
        else:
            s, model = fit(tr[cols], yt, va[cols], tree=key=="TREE")
            if key == "ALL":
                weights = dict(zip(cols, model.coef_[0].tolist()))
        predictions[key] = s
        ranks = top_metrics(d, s, parts)
        user_scores[key] = ranks[:, 0]
        jr = top_metrics(j, s, parts)
        joint_scores[key] = jr[:, 0]
        rows.append(dict(model=key, n_features=len(cols), ap=average_precision_score(d, s),
                         auc=roc_auc_score(d, s), ndcg=ranks[:, 0].mean(), recall=ranks[:, 1].mean(),
                         hits=ranks[:, 2].mean(), joint_ndcg=jr[:, 0].mean()))
        print(key, np.round([rows[-1][c] for c in ("ap","ndcg","recall")], 5), flush=True)

    comparisons = {a+"_vs_"+b: diff(user_scores[a], user_scores[b]) for a,b in [
        ("B2","B1"), ("B256","B2"), ("P","B2"), ("R","B2"), ("ALL","R"),
        ("ALL","B2"), ("TREE","ALL"), ("TREE","R"), ("TREE","B2"), ("ALL","CONTEXT")]}
    importance = {k[6:]: dict(**diff(user_scores["ALL"], user_scores[k]),
                  ap_delta=next(r["ap"] for r in rows if r["model"]=="ALL")-next(r["ap"] for r in rows if r["model"]==k))
                  for k in plans if k.startswith("minus_")}

    # 固定完整的候选集合，用同一套结构和同一个目标 J 比较反馈的用途。
    fullcols = colnames(FULL)
    q, _ = fit(tr.loc[yt == 1,fullcols], jt[yt==1], va[fullcols], tree=True)
    direct, _ = fit(tr[fullcols], jt, va[fullcols], tree=True)
    joint = []
    for name, s in [("D",predictions["TREE"]), ("J",direct), ("DxQ",predictions["TREE"]*q)]:
        predictions["feedback_"+name] = s
        ranks = top_metrics(j, s, parts)
        joint.append(dict(method=name, ap=average_precision_score(j,s), ndcg=ranks[:,0].mean(),
                          recall=ranks[:,1].mean(), d_ndcg=top_metrics(d,s,parts)[:,0].mean(),
                          vs_D=diff(ranks[:,0],joint_scores["TREE"])))
    product_direct = diff(top_metrics(j, predictions["feedback_DxQ"], parts)[:,0],
                          top_metrics(j, direct, parts)[:,0])
    hard = []
    for name, keep in [("none",np.ones(len(d),bool)), ("city", va.city_match.eq(1).to_numpy()),
                       ("role",va.role_match.eq(1).to_numpy()),
                       ("both",(va.city_match.eq(1)&va.role_match.eq(1)).to_numpy())]:
        m = top_metrics(d, predictions["B2"], parts, keep)
        hard.append(dict(rule=name, kept=int(keep.sum()), positives=int(d[keep].sum()),
                         retention=d[keep].sum()/d.sum(), ndcg=m[:,0].mean(), recall=m[:,1].mean(),
                         empty=sum(not keep[ix].any() for ix in parts),
                         zero_hit_possible=sum(d[ix].any() and not d[ix][keep[ix]].any() for ix in parts)))

    seen = va.jd_no.isin(tr.jd_no).to_numpy()
    cuts = {}
    for title, idx in [("seen",seen), ("new",~seen), ("city",va.city_match==1),
                       ("away",va.city_match==0), ("body_missing",va.body_missing==1),
                       ("both",(va.city_match==1)&(va.role_match==1))]:
        cuts[title] = {"n":int(idx.sum()),"positive":int(d[idx].sum()),"base_rate":float(d[idx].mean()),
                       "ap":{k:average_precision_score(d[idx],predictions[k][idx]) for k in ("B2","R","ALL","TREE")}}
    # 用不带人名、公司、正文和 ID 的成功与失败实例复查排序。
    cases = []
    diffs = user_scores["TREE"] - user_scores["B2"]
    valid_parts = [ix for ix in parts if d[ix].sum() > 0]
    for sign in [1, -1]:
        k = next(i for i in np.argsort(-sign*diffs) if 30 <= len(d[valid_parts[i]]) <= 200)
        ix = valid_parts[k]
        best = np.argmax(predictions["TREE"][ix]) + ix.start
        base = np.argmax(predictions["B2"][ix]) + ix.start
        info = {"n":ix.stop-ix.start,"d":int(d[ix].sum()),"before":user_scores["B2"][k],
                "after":user_scores["TREE"][k]}
        for side, pos in [("text_first",base),("tree_first",best)]:
            info[side] = {v:float(va[v].iloc[pos]) for v in ["city_match","role_match","degree_gap",
                "degree_unknown","years_gap","years_unknown","pay_overlap","pay_unknown","intent_title",
                "exp_title","intent_body96","exp_body96","delivered","joint_positive"]}
        cases.append(info)

    info = {"validation":{"n":len(d),"users":len(parts),"d":int(d.sum()),"j":int(j.sum()),
                          "d_users":len(valid_parts),"j_users":len(joint_scores["TREE"])},
            "experiments":rows, "groups":plans, "comparisons":comparisons, "ablation":importance,
            "lr_coefficients":weights, "hard":hard, "slices":cuts, "cases":cases, "joint":joint,
            "conditional_ap":average_precision_score(j[d==1],q[d==1]),
            "conditional_rate":float(j[d==1].mean()), "product_vs_direct":product_direct,
            "pr":{k:curves(d,predictions[k]) for k in ["B2","R","TREE"]},
            "plan":plan_checks(va,d,tr,yt,parts,user_scores),
            "thresholds":{k:threshold(d,predictions[k]) for k in ["B2","R","TREE"]}}
    scores = va[["user_id","jd_no"]].copy()
    for name in ["B2","R","ALL","TREE","feedback_J","feedback_DxQ"]:
        scores[name] = predictions[name]
    scores.to_parquet(OUT / "validation_scores.parquet",index=False,compression="zstd")
    RESULTS.mkdir(parents=True,exist_ok=True)
    (RESULTS / "validation.json").write_text(json.dumps(info, ensure_ascii=False, indent=2,
        allow_nan=False,default=lambda x:x.item())+"\n",encoding="utf-8")


if __name__ == "__main__":
    run()
