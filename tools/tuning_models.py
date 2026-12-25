"""阶段四：预先列出搜索空间、确定性选模，保存可逐树回放的数值模型。"""
import gzip
import json
from itertools import product
from time import perf_counter

import lightgbm as lgb
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import ParameterSampler
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

from . import history_data as D, history_sampling as S, history_v2 as H, model_io as io


FIXED = {"LR": "ALL", "DT": "DT00", "RF": "RF00", "GB": "TREE"}
BASE = {
    "LR": dict(C=1., solver="lbfgs", max_iter=400, tol=1e-7),
    "DT": dict(criterion="gini", max_depth=8, min_samples_leaf=100, random_state=42),
    "RF": dict(n_estimators=100, max_depth=12, min_samples_leaf=100, max_features="sqrt",
               criterion="gini", bootstrap=True, n_jobs=2, random_state=42),
    "GB": S.PARAMS
}
GRID = {
    "LR": dict(C=[.01, .1, 10.]),
    "DT": dict(max_depth=[4, 8, 12, 16], min_samples_leaf=[30, 100, 300]),
    "RF": dict(n_estimators=[80, 160], max_depth=[8, 12, 16], min_samples_leaf=[50, 150],
               max_features=["sqrt", .5]),
    "GB": dict(n_estimators=[80, 160, 240], learning_rate=[.03, .055, .1], num_leaves=[15, 31, 63],
               min_child_samples=[60, 120, 240])
}
BUDGET = {"LR": 3, "DT": 6, "RF": 6, "GB": 12}
PRIOR = ("B2", "R", "N1", "N2", "N3")
COMBO = "GB_N3"


def schedule():
    rows = [dict(name=name, family=k, params=BASE[k], kind="fixed", weight="N0")
            for k, name in FIXED.items()]
    for k, grid in GRID.items():
        # 按实施方案的列顺序枚举笛卡尔积，先排除基准，再按编号无放回抽样。
        pool = []
        for values in product(*grid.values()):
            cfg = {**BASE[k], **dict(zip(grid, values))}
            if cfg != BASE[k]:
                pool.append({key: [value] for key, value in cfg.items()})
        draw = ParameterSampler(pool, n_iter=BUDGET[k], random_state=42)
        for j, params in enumerate(draw, 1):
            rows.append(dict(name=f"{k}{j:02d}", family=k, params=params, kind="search", weight="N0"))
    D.require(len({json.dumps(t["params"], sort_keys=True) for t in rows}) == len(rows) == 31,
              "搜索预算或配置去重不符")
    return rows


def rule():
    return dict(primary="auc", order=["auc desc", "ap desc", "ndcg10 desc", "schedule index asc"],
                guardrails=["ap >= TREE.ap", "ndcg10 >= TREE.ndcg10", "auc > TREE.auc"],
                fallback="TREE", seed=42, grid=GRID, budget=BUDGET,
                sampler="ParameterSampler, product in declared order, exclude fixed, no replacement",
                family_order=list(FIXED), fixed=FIXED, extra=COMBO, extra_weights="N3",
                prior=list(PRIOR), threshold="min cut maximizing validation F1, score >= cut",
                shortlist=["TREE", "best per family", "N1", "N2", "N3", COMBO],
                holdout=["B2", "R", "ALL", "TREE", "DT00", "RF00", "best per family", "N3", "primary"],
                comparisons=["primary vs TREE if different", "each fixed vs TREE",
                             "each best N0 vs its fixed", "each best N0 vs TREE", "N3 vs TREE",
                             "R vs B2", "ALL vs R"],
                bootstrap=dict(unit="user", seed=42, repeats=2000, paired=True, interval="percentile 95%"),
                training="train only, no refit with validation, no early stopping", test="closed")


def choose(names, metrics, order):
    D.require(bool(names), "候选列表为空")
    return min(names, key=lambda k: (-metrics[k]["auc"], -metrics[k]["ap"],
                                     -metrics[k]["ndcg10"], order.index(k)))


def winners(metrics, jobs):
    order = [t["name"] for t in jobs]
    return {k: choose([t["name"] for t in jobs if t["family"] == k and t["weight"] == "N0"],
                      metrics, order) for k in FIXED}


def combination(metrics, jobs):
    chosen = winners(metrics, jobs)["GB"]
    cfg = next(t["params"] for t in jobs if t["name"] == chosen)
    return dict(name=COMBO, family="GB", params=cfg, kind="combination", weight="N3", parent=chosen)


def selection(metrics, jobs):
    best = winners(metrics, jobs)
    # 最优参数恰好为原 TREE 时，加权组合与 N3 是同一配置。
    extra = COMBO if best["GB"] != "TREE" else "N3"
    order = [t["name"] for t in jobs] + ["N1", "N2", "N3", COMBO]
    pool = list(dict.fromkeys(["TREE", *best.values(), "N1", "N2", "N3", extra]))
    eligible = [k for k in pool if all(metrics[k][q] >= metrics["TREE"][q] for q in ("ap", "ndcg10"))]
    top = choose(eligible, metrics, order)
    primary = top if metrics[top]["auc"] > metrics["TREE"]["auc"] else "TREE"
    holdout = list(dict.fromkeys(["B2", "R", "ALL", "TREE", "DT00", "RF00", *best.values(), "N3", primary]))
    pairs = [(primary, "TREE"), *((v,"TREE") for v in FIXED.values()),
             *((v, FIXED[k]) for k,v in best.items()), *((v,"TREE") for v in best.values()),
             ("N3","TREE"), ("R","B2"), ("ALL","R")]
    return dict(winners=best, pool=pool, eligible=eligible, primary=primary, holdout=holdout,
                unrestricted=choose(pool, metrics, order),
                comparisons=[list(pair) for pair in dict.fromkeys(pairs) if pair[0] != pair[1]])


def numeric_trees(estimators):
    """Retain both leaf class fractions. Children use absolute indices into a flat forest."""
    trees = [model.tree_ for model in estimators]
    starts = np.cumsum([0] + [tree.node_count for tree in trees], dtype=np.int32)
    fields = dict(starts=starts)
    for key in ("children_left", "children_right", "feature", "threshold"):
        pieces = []
        for offset, tree in zip(starts, trees):
            a = getattr(tree, key)
            if key.startswith("children_"):
                a = np.where(a >= 0, a + offset, -1)
            pieces.append(a)
        fields[key] = np.concatenate(pieces).astype("float64" if key == "threshold" else "int32")
    probs = np.concatenate([tree.value[:, 0, :] for tree in trees])
    D.require(probs.shape == (starts[-1], 2), "期望二分类树")
    np.testing.assert_allclose(probs.sum(axis=1), 1., atol=1e-12, rtol=0)
    return dict(**fields, probability=probs)


def tree_score(fields, x):
    D.validate_x(x)
    matrix = np.ascontiguousarray(x.to_numpy(), dtype=np.float32)
    rows = np.arange(len(x))
    out = np.zeros(len(x))
    left, right = fields["children_left"], fields["children_right"]
    col, cut, roots = fields["feature"], fields["threshold"], fields["starts"]
    for root, end in zip(roots[:-1], roots[1:]):
        node = np.full(len(x), root, dtype=np.int32)
        active = rows
        for _ in range(17):  # depth <= 16, including the final leaf check
            active = active[left[node[active]] != -1]
            if not len(active):
                break
            current = node[active]
            go_left = matrix[active, col[current]] <= cut[current]
            node[active] = np.where(go_left, left[current], right[current])
            D.require(node[active].min() >= root and node[active].max() < end, "树子节点越界")
        else:
            raise ValueError("树深度超限")
        out += fields["probability"][node, 1]
    return out / (len(roots)-1)


def filename(job):
    return job["name"] + (".npz" if job["family"] in ("DT","RF") else ".json.gz")


def replay(path, x):
    if path.suffix == ".npz":
        with np.load(path, allow_pickle=False) as f:
            tree = dict(f)
        return tree_score(tree, x)
    model = json.loads(gzip.decompress(path.read_bytes()))
    return H.predict(model, x)


def fit(job, x, y, va, path, weights=None):
    D.validate_x(x)
    D.validate_x(va)
    family, cfg = job["family"], job["params"]
    D.require((weights is None and job["weight"] == "N0") or
              (weights is not None and job["weight"] == "N3" and family == "GB"), "错误的权重组合")
    start = perf_counter()
    clf = dict(LR=LogisticRegression, DT=DecisionTreeClassifier,
               RF=RandomForestClassifier, GB=lgb.LGBMClassifier)[family](**cfg)
    if family == "LR":
        scaler = StandardScaler().fit(x)
        clf.fit(scaler.transform(x), y)
        D.require(clf.n_iter_.max() < cfg["max_iter"], "逻辑回归未收敛")
    elif family == "GB":
        clf.fit(x, y, sample_weight=weights)
    else:
        clf.fit(x, y)
    trained = perf_counter()
    if family == "RF":
        # 固定推理时树的累加顺序，消除并行求和造成的同分漂移。
        clf.set_params(n_jobs=1)
    expected = clf.predict_proba(scaler.transform(va) if family == "LR" else va)[:,1]
    predicted = perf_counter()
    if family in ("RF","DT"):
        fields = numeric_trees(clf.estimators_ if family == "RF" else [clf])
        details = dict(nodes=int(fields["starts"][-1]), trees=len(fields["starts"])-1)
        np.savez_compressed(path, **fields)
    elif family == "GB":
        io.save_bundle(path, dict(columns=D.FULL, target="delivered", booster=clf.booster_.model_to_string()))
        details = dict(trees=clf.booster_.num_trees())
    else:
        params = io.linear_params(D.FULL, scaler, clf)
        params.update(cfg)
        io.save_bundle(path, params)
        details = dict(iterations=int(clf.n_iter_[0]))
    return expected, dict(fit_seconds=trained-start, predict_seconds=predicted-trained,
                          process_peak_mib_to_date=H.rss(), bytes=path.stat().st_size, **details)
