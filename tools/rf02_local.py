"""Steps 5 and 6. Validation-only direction summaries and the original six cases."""
import numpy as np

from . import rf02_figures as plots, shap_analysis as A
from .rf02_nodes import D, OUT, read, require
from .rf02_results import TITLE, csv, finish


def valid_length(x):
    # exp_chars_log is float32 log(1+length); recover the integer for display only.
    size = np.rint(np.expm1(x.exp_chars_log.to_numpy(dtype=float))).astype(int)
    np.testing.assert_array_equal(np.log1p(size).astype(np.float32), x.exp_chars_log.to_numpy())
    np.testing.assert_array_equal(size == 0, x.exp_missing.to_numpy(bool))
    return size


def partitions(x):
    u = x.exp_missing.to_numpy(bool)
    b = x.body_missing.to_numpy(bool)
    missing = u | b
    sim = x.exp_body96.to_numpy(dtype=float)
    size = valid_length(x)
    require(np.all((sim >= 0) & (sim <= 1)) and np.all(sim[missing] == 0), "相似度或缺失标志异常")
    pay = x.pay_unknown.to_numpy(bool)
    overlap = x.pay_overlap.to_numpy(bool)
    require(not np.any(pay & overlap), "未知薪资误记为重叠")
    deg, years = x.degree_gap.to_numpy(), x.years_gap.to_numpy()
    du, yu = x.degree_unknown.to_numpy(bool), x.years_unknown.to_numpy(bool)
    for gap, flag, low in [(deg, du, x.degree_low), (years, yu, x.years_low)]:
        require((gap[flag] == 0).all() and np.array_equal(gap < 0, low.to_numpy(bool)), "条件差或缺失不一致")
    # First bucket is always the unavailable stratum. All other buckets are known values.
    return {
        "exp_body96": [("任一文本缺失", missing), ("两段都有，取值为 0", ~missing & (sim == 0)),
                       ("(0, 0.01]", ~missing & (sim > 0) & (sim <= .01)),
                       ("(0.01, 0.03]", ~missing & (sim > .01) & (sim <= .03)),
                       ("(0.03, 0.06]", ~missing & (sim > .03) & (sim <= .06)),
                       ("大于 0.06", ~missing & (sim > .06))],
        "pay_overlap": [("薪资未知", pay), ("已知且不重叠", ~pay & ~overlap), ("区间重叠", ~pay & overlap)],
        "exp_chars_log": [("经历缺失", u), ("1 至 50 字符", (size >= 1) & (size <= 50)),
                          ("51 至 100 字符", (size > 50) & (size <= 100)),
                          ("101 至 200 字符", (size > 100) & (size <= 200)),
                          ("201 至 300 字符", (size > 200) & (size <= 300)), ("超过 300 字符", size > 300)],
        "degree_gap": [("学历未知", du), ("低于要求", ~du & (deg < 0)),
                       ("等于要求", ~du & (deg == 0)), ("高于要求", ~du & (deg > 0))],
        "years_gap": [("年限未知", yu), ("年限不足", ~yu & (years < 0)), ("达到或超过要求", ~yu & (years >= 0))]
    }


def directions(x, matrix):
    table, checks = [], {}
    for feature, buckets in partitions(x).items():
        phi = matrix[:, D.FULL.index(feature)]
        np.testing.assert_array_equal(np.sum([m for _, m in buckets], axis=0), np.ones(len(x), dtype=int))
        rows = []
        for j, (name, mask) in enumerate(buckets):
            require(mask.any(), "固定验证集出现空档")
            values = phi[mask]
            rows.append(dict(feature=feature, label=TITLE[feature], bucket=name, missing=int(j == 0),
                             n=len(values), mean_signed=values.mean(), mean_abs=np.abs(values).mean(),
                             negative=(values < 0).sum(), zero=(values == 0).sum(), positive=(values > 0).sum()))
        # The same known input must not fall into more than one interval.
        known = ~buckets[0][1]
        require(sum(x.loc[m, feature].nunique() for _, m in buckets[1:]) == x.loc[known, feature].nunique(),
                "相同有效值被拆档")
        np.testing.assert_allclose(sum(r["mean_signed"]*r["n"] for r in rows)/len(x), phi.mean(),
                                   rtol=0, atol=1e-12)
        checks[feature] = dict(missing=rows[0]["n"], valid=int(known.sum()), total=sum(r["n"] for r in rows))
        table += rows
    return table, checks


def directions_step(data, verify):
    _, _, _, _, scores, x, matrix = data
    rows, by_feature = directions(x, matrix)
    top = read(OUT/"step4_checks.json")["checks"]["top10"]
    require(all(r["valid"]+r["missing"] == r["total"] == 72894 for r in by_feature.values()), "分组覆盖错误")
    checks = dict(features=by_feature, total_buckets=len(rows), exp_and_body_missing=int((x.exp_missing*x.body_missing).sum()),
                  length="original characters; model input log1p", body_chars=96, swarm_points=len(x)*len(top),
                  swarm_color="normalized midrank of valid values per feature; grey if unavailable", seed=42)
    finish(5, {"directions.csv": csv(rows)},
           {"03_beeswarm": lambda: plots.beeswarm(x, matrix, top),
            "04_directions": lambda: plots.directions(rows)}, checks, verify)


def rank_interval(pool, score):
    return [int((pool > score).sum())+1, int((pool >= score).sum())]


def cases(data):
    identity, _, _, _, scores, x, matrix = data
    positions = identity["positions"]
    base = identity["base"]
    cut = identity["thresholds"]["RF02"]["cut"]
    result = {}
    for name, i in positions.items():
        row = scores.iloc[i]
        y, score, phi = int(row.delivered), float(row.RF02), matrix[i]
        pred = int(score >= cut)
        if name in ("TP", "FP", "TN", "FN"):
            require(name == ("T" if y == pred else "F")+("P" if pred else "N"), "固定案例分类已变")
        parts = A.breakdown(phi)
        np.testing.assert_allclose([base+phi.sum(), base+sum(v["delta"] for v in parts)], score,
                                   rtol=0, atol=1e-12)
        result[name] = dict(position=i, key_sha256=D.fingerprint(scores[D.KEYS].iloc[[i]]),
                            label=y, predicted=pred, score=score, threshold=cut, margin=score-cut,
                            base=base, x=x.iloc[i].tolist(), phi=phi.tolist(), waterfall=parts,
                            reconstruction_error=abs(base+phi.sum()-score))
    a, b = positions["higher"], positions["delivered"]
    pool = scores[scores.user_id == scores.user_id.iloc[a]]
    ranks = {k: [rank_interval(pool[k], scores[k].iloc[i]) for i in (a, b)] for k in ["RF02", "TREE"]}
    require(ranks["RF02"][0][1] < ranks["RF02"][1][0], "两岗次序未核实")
    gap = float(scores.RF02.iloc[a]-scores.RF02.iloc[b])
    delta = matrix[a]-matrix[b]
    np.testing.assert_allclose(gap, .01420142, atol=5e-9, rtol=0)
    np.testing.assert_allclose(delta.sum(), gap, atol=1e-12, rtol=0)
    difference = dict(A="higher", B="delivered", candidates=len(pool), deliveries=int(pool.delivered.sum()),
                      rank_bounds=ranks, score_gap=gap, difference=delta.tolist(), waterfall=A.breakdown(delta),
                      reconstruction_error=abs(delta.sum()-gap))
    return dict(columns=D.FULL, unit="RF02 positive-class score", selected_by="stage 3 history-v1/TREE",
                cases=result, A_minus_B=difference)


def cases_step(data, verify):
    obj = cases(data)
    gap = obj["A_minus_B"]
    checks = dict(max_error=max(r["reconstruction_error"] for r in obj["cases"].values()),
                  gap_error=gap["reconstruction_error"], positions_verified=6,
                  base_cancels=True, gap=gap["score_gap"], rank_bounds=gap["rank_bounds"])
    figures = {f"{n:02d}_{k}": (lambda k=k: plots.waterfall(k, obj))
               for n, k in enumerate(("TP", "FP", "TN", "FN", "gap"), 5)}
    finish(6, {"cases.json": obj}, figures, checks, verify)
