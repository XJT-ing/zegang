"""原 TREE 的验证解释。所有贡献值和贡献差均在模型原始输出空间计算。"""
import numpy as np
import pandas as pd
from scipy.special import expit, logit

from . import history_data as D
from . import eda_evaluate as E
from .model_io import components


GROUPS = {"text": D.F.GROUPS["title"] + D.F.GROUPS["body96"],
          **{g: D.F.GROUPS[g] for g in E.REL + ["profile", "posting"]}}
BODY = ["intent_body96", "exp_body96", "body_chars_log", "body_missing"]
TOL = 1e-6


def check_sum(values, raw, score):
    D.require(values.shape == (len(raw), len(D.FULL) + 1) and raw.shape == score.shape == (len(raw),),
              "SHAP、原始输出或存档分数的行列不匹配")
    total = values.sum(axis=1)
    errors = dict(raw=float(np.max(np.abs(total - raw))),
                  score=float(np.max(np.abs(expit(total) - score))),
                  baseline_span=float(np.ptp(values[:, -1])))
    D.require(all(np.isfinite(x) and x <= TOL for x in errors.values()), "SHAP 加和或基准值检查失败")
    return errors


def group_values(phi):
    D.require(sum(GROUPS.values(), []) == D.FULL and len(GROUPS) == 7, "七组特征必须恰好覆盖原顺序")
    grouped = np.column_stack([phi[:, [D.FULL.index(k) for k in cols]].sum(axis=1)
                               for cols in GROUPS.values()])
    np.testing.assert_allclose(grouped.sum(axis=1), phi.sum(axis=1), rtol=0, atol=1e-12)
    return grouped


def importance(values, uid, names):
    """行平均、等权用户平均和同一用户内偏离个人平均贡献的程度。"""
    a = pd.DataFrame(values, columns=names)
    g = a.abs().groupby(uid, sort=False).mean()
    centered = a - a.groupby(uid, sort=False).transform("mean")
    vectors = {"pair": a.abs().mean(), "user": g.mean(),
               "within": centered.abs().groupby(uid, sort=False).mean().mean()}
    ranks = {k: v.rank(method="min", ascending=False) for k, v in vectors.items()}
    return {name: {**{k: float(v[name]) for k, v in vectors.items()},
                   **{k + "_rank": int(v[name]) for k, v in ranks.items()}} for name in names}


def distribution(values, attribution, bins=51):
    """保留所有行。以特征非重复值的频数加权中秩分色，相同取值不可拆开。"""
    levels, ix, counts = np.unique(values, return_inverse=True, return_counts=True)
    q = (counts.cumsum() - .5*counts) / len(values)
    band = np.minimum(2, np.floor(3*q).astype(int))[ix]
    radius = max(float(np.abs(attribution).max()), 1e-12)
    bucket = np.rint((attribution / radius + 1) * ((bins - 1) / 2)).astype(int)
    matrix = np.bincount(band * bins + bucket, minlength=3*bins).reshape(3, bins)
    D.require(matrix.sum() == len(values), "分布图漏行")
    bands = []
    for i in range(3):
        mask = band == i
        bands.append(dict(n=int(mask.sum()), lo=float(values[mask].min()), hi=float(values[mask].max()),
                          mean=float(attribution[mask].mean())) if mask.any() else None)
    return dict(min=float(levels[0]), max=float(levels[-1]), negative=int((attribution < 0).sum()),
                positive=int((attribution > 0).sum()), zero=int((attribution == 0).sum()),
                quantiles=np.quantile(attribution, [.05, .5, .95]).tolist(), bands=bands,
                radius=radius, counts=matrix.tolist())


def median_row(indices, scores):
    if not len(indices):
        return None
    ids = np.sort(indices)
    vals = scores[ids]
    # 对偶数行，在居中的两个实际分数之间取距离相同的样本，按键序决定。
    ordered = np.sort(vals)
    lo, hi = ordered[(len(ids)-1)//2], ordered[len(ids)//2]
    return int(ids[np.flatnonzero((vals == lo) | (vals == hi))[0]])


def confusion_examples(y, score, cut):
    pred = score >= cut
    masks = {"TP": y & pred, "FP": ~y & pred, "TN": ~y & ~pred, "FN": y & ~pred}
    return {k: (int(mask.sum()), median_row(np.flatnonzero(mask), score)) for k, mask in masks.items()}


def ranking_example(uid, y, scores):
    """限第十名严格高于投递最高分的用户。按第一名与最高投递分差取中位案例。"""
    candidates = []
    for ix in E.slices(uid):
        if not y[ix].any() or ix.stop - ix.start <= 10:
            continue
        order = ix.start + np.argsort(-scores[ix], kind="stable")
        first = np.flatnonzero(y[order])[0]
        if first < 10 or scores[order[9]] <= scores[order[first]]:
            continue
        top, actual = order[0], order[first]
        candidates.append((top, actual, int(first+1), int((scores[ix] >= scores[actual]).sum()),
                           len(order), int(y[ix].sum()), scores[top]-scores[actual]))
    if not candidates:
        return None
    gaps = np.array([r[-1] for r in candidates])
    k = median_row(np.arange(len(gaps)), gaps)
    top, actual, start, end, n, positives, gap = candidates[k]
    return dict(eligible=len(candidates), candidates=n, positives=positives, score_gap=gap,
                top=int(top), actual=int(actual), rank_start=start, rank_end=end)


def breakdown(phi):
    order = np.argsort(-np.abs(phi), kind="stable")
    shown = [dict(name=D.FULL[i], delta=float(phi[i])) for i in order[:5]]
    shown.append(dict(name="rest", delta=float(phi[order[5:]].sum())))
    np.testing.assert_allclose(sum(z["delta"] for z in shown), phi.sum(), atol=1e-12, rtol=0)
    return shown


def cases(uid, y, scores, cut, x, values, raw, linear, all_scores):
    def explain(i):
        if i is None:
            return None
        row = x.iloc[[i]].to_numpy()
        terms = components(linear, row)[0]
        intercept = float(linear["intercept"])
        linear_score = expit(terms.sum() + intercept)
        np.testing.assert_allclose(linear_score, all_scores[i], atol=TOL, rtol=0)
        phi = values[i, :-1]
        return dict(score=scores[i], raw=raw[i], base=values[i, -1], label=int(y[i]),
                    predicted=int(scores[i] >= cut), x=row[0].tolist(), phi=phi.tolist(),
                    waterfall=breakdown(phi), margin=raw[i]-logit(cut),
                    linear=dict(terms=terms.tolist(), intercept=intercept, score=linear_score))

    selected = confusion_examples(y, scores, cut)
    examples = {name: dict(count=n, example=explain(i)) for name, (n, i) in selected.items()}
    ranking = ranking_example(uid, y, scores)
    private_indices = {k: i for k, (_, i) in selected.items()}
    if ranking:
        a, b = ranking.pop("top"), ranking.pop("actual")
        D.require(uid[a] == uid[b] and not y[a] and y[b], "同人排序案例选取错误")
        difference = values[a, :-1] - values[b, :-1]
        np.testing.assert_allclose(difference.sum(), raw[a]-raw[b], atol=1e-10, rtol=0)
        ranking.update(higher=explain(a), delivered=explain(b), raw_gap=raw[a]-raw[b],
                       difference=difference.tolist(), waterfall=breakdown(difference))
        private_indices.update(higher=a, delivered=b)
    return examples, ranking, private_indices


def without_body(x):
    """按原 numeric_features 规则置空职责正文，标题等其他字段保持不变。"""
    D.validate_x(x)
    masked = x.copy()
    for k in BODY:
        masked[k] = np.float32(k == "body_missing")
    D.validate_x(masked)
    return masked


def body_analysis(booster, x, uid, y, scores, cut, raw, values):
    missing = x.body_missing.to_numpy(bool)
    phi = values[:, :-1]
    cols = [D.FULL.index(k) for k in BODY]
    total = phi[:, cols].sum(axis=1)
    masked = without_body(x)
    np.testing.assert_array_equal(x.to_numpy()[missing], masked.to_numpy()[missing])
    new_raw = booster.predict(masked, raw_score=True, num_threads=2, validate_features=True)
    np.testing.assert_allclose(new_raw[missing], raw[missing], atol=1e-12, rtol=0)
    new_scores = expit(new_raw)

    def cohort(mask):
        n = int(mask.sum())
        if n == 0:
            return dict(n=0)
        return dict(n=n, users=len(np.unique(uid[mask])), predicted=int((scores[mask] >= cut).sum()),
                    mean_raw=raw[mask].mean(), mean_score=scores[mask].mean(),
                    mean_body=total[mask].mean(), feature_means=phi[mask].mean(axis=0).tolist())

    def sensitivity(mask):
        before, after = scores[mask], new_scores[mask]
        delta = after - before
        return dict(n=len(before), before=before.mean(), after=after.mean(), mean_change=delta.mean(),
                    median_change=np.median(delta), lower=int((delta < -1e-12).sum()),
                    higher=int((delta > 1e-12).sum()), before_hits=int((before >= cut).sum()),
                    after_hits=int((after >= cut).sum()), downward=int(((before >= cut) & (after < cut)).sum()),
                    upward=int(((before < cut) & (after >= cut)).sum()))

    # 同一用户、意向城市命中状态与学历是否不足/未知相同，比较已投递岗位。
    # 每个缺失正例等权，对侧候选取均值，可重复使用。只汇总，不保存匹配键。
    keys = list(zip(uid, x.city_match, x.degree_low, x.degree_unknown))
    controls = {}
    for i in np.flatnonzero(y & ~missing):
        controls.setdefault(keys[i], []).append(i)
    treated = [i for i in np.flatnonzero(y & missing) if keys[i] in controls]
    matched = dict(n=len(treated))
    if treated:
        pools = [controls[keys[i]] for i in treated]
        z = np.column_stack([scores, raw, total, (scores >= cut).astype(float), phi])
        lhs = z[treated].mean(axis=0)
        rhs = np.mean([z[pool].mean(axis=0) for pool in pools], axis=0)
        np.testing.assert_allclose((lhs-rhs)[4:].sum(), (lhs-rhs)[1], rtol=0, atol=1e-10)
        matched.update(users=len(np.unique(uid[treated])), distinct_controls=len(set(sum(pools, []))),
                       labels=["score", "raw", "body_phi", "hit_rate", *D.FULL],
                       missing=lhs.tolist(), present=rhs.tolist(), delta=(lhs-rhs).tolist())
    return dict(missing=cohort(missing), positive_missing=cohort(missing & y),
                missed_missing=cohort(missing & y & (scores < cut)), positive_present=cohort(~missing & y),
                matched=matched, masked_positive=sensitivity(~missing & y), masked_negative=sensitivity(~missing & ~y))
