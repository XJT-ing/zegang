"""阶段 3。只解释 history-v1 的 TREE，固定验证分区和历史决策阈值。"""
import argparse
from pathlib import Path
from time import perf_counter

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.special import expit, logit
from threadpoolctl import threadpool_limits

from . import history_data as D, history_v2 as H, model_io as io, shap_analysis as A
from .diagnose_history import original_files, read


def locations(run_id, version):
    source, _ = H.paths(run_id)
    H.paths(version)  # 同样的目录名白名单
    return source, source / "explanations" / version


def inputs(source):
    meta = original_files(source)
    archive = read(source / "inputs.json")
    model, _ = D.baseline(archive)
    params = model["models"]["TREE"]
    D.require(params["target"] == "delivered" and model["versions"] == io.versions(), "基线或环境版本变化")
    tree = lgb.Booster(model_str=params["booster"])
    D.require(tree.feature_name() == D.FULL and tree.num_trees() == 110, "模型列顺序或树数不一致")
    keys = D.partition_keys("validation", D.assignments())
    x = D.cached("validation", keys)
    rows = pd.read_parquet(source / "validation_scores.parquet",
                           columns=D.KEYS + ["delivered", "TREE", "ALL"])
    D.require(keys.equals(rows[D.KEYS]) and len(keys) == 72894 and rows.user_id.nunique() == 674,
              "验证集键或行数不符")
    D.require(D.fingerprint(rows[D.KEYS + ["delivered"]]) == meta["validation_sha256"], "标签摘要不符")
    legacy = pd.read_parquet(D.F.OUT / "validation_scores.parquet", columns=D.KEYS + ["TREE"])
    D.require(rows[D.KEYS + ["TREE"]].equals(legacy), "两个版本的原 TREE 分数不一致")
    return meta, archive, tree, model["models"], x, rows


def explain_batch(tree, x, batch_size=2048):
    D.validate_x(x)
    values = np.empty((len(x), 36), dtype=np.float64)
    raw = np.empty(len(x), dtype=np.float64)
    for start in range(0, len(x), batch_size):
        part = slice(start, start+batch_size)
        df = x.iloc[part]
        values[part] = tree.predict(df, pred_contrib=True, num_threads=2, validate_features=True)
        raw[part] = tree.predict(df, raw_score=True, num_threads=2, validate_features=True)
        if start % (batch_size * 10) == 0 or start+batch_size >= len(x):
            print("TreeSHAP", min(start+batch_size, len(x)), "/", len(x), flush=True)
    return values, raw


def summarize(tree, models, x, rows, values, raw):
    scores, y = rows.TREE.to_numpy(), rows.delivered.to_numpy(bool)
    uid = pd.factorize(rows.user_id, sort=False)[0]
    fixed = models["TREE"]["classification"]
    cut = fixed["threshold"]
    errors = A.check_sum(values, raw, scores)
    direct = tree.predict(x, num_threads=2, validate_features=True)
    np.testing.assert_allclose(direct, scores, atol=1e-12, rtol=0)
    np.testing.assert_array_equal(direct >= cut, scores >= cut)
    errors["direct"] = float(np.max(np.abs(direct-scores)))
    errors["reconstructed_threshold_flips"] = int(((expit(values.sum(axis=1)) >= cut) != (scores >= cut)).sum())
    phi = values[:, :-1]
    grouped = A.group_values(phi)
    features = A.importance(phi, uid, D.FULL)
    groups = A.importance(grouped, uid, list(A.GROUPS))
    for i, name in enumerate(D.FULL):
        features[name].update(A.distribution(x[name].to_numpy(), phi[:, i]))
        features[name]["splits"] = int(tree.feature_importance(importance_type="split")[i])
        if features[name]["splits"] == 0:
            D.require(np.all(phi[:, i] == 0), "未使用列出现贡献")
    examples, ranking, indices = A.cases(uid, y, scores, cut, x, values, raw, models["ALL"], rows.ALL.to_numpy())
    D.require(all(v["count"] == fixed[k.lower()] for k, v in examples.items()), "混淆矩阵异常")
    body = A.body_analysis(tree, x, uid, y, scores, cut, raw, values)
    D.require((body["missing"]["n"], body["positive_missing"]["n"], body["missed_missing"]["n"])
              == (556, 37, 35), "与第二阶段正文缺失分层不一致")
    linear_ref = read(H.ROOT / "results/eda/validation.json")["ablation"]
    stats = dict(model="history-v1/TREE", target="delivered", split="validation",
                 n=len(x), users=len(np.unique(uid)), trees=tree.num_trees(), columns=D.FULL, errors=errors,
                 base=float(values[0, -1]), base_score=expit(values[0, -1]), threshold=cut, threshold_raw=logit(cut),
                 features=features, groups=groups, group_columns=A.GROUPS, examples=examples, ranking=ranking,
                 body=body, linear_ablation={g: {k: v[k] for k in ("delta","low","high","ap_delta")}
                                            for g, v in linear_ref.items()})
    return stats, indices


def run(run_id, version, verify=False):
    start = perf_counter()
    source, dest = locations(run_id, version)
    if not verify:
        D.require(not dest.exists(), "输出已存在。请选择新版本或使用 --verify")
    code = {Path(p).name: io.digest(p) for p in (__file__, A.__file__)}
    parent = io.digest(source / "manifest.json")
    meta, previous, tree, models, x, rows = inputs(source)
    values, raw = explain_batch(tree, x)
    report, private = summarize(tree, models, x, rows, values, raw)
    D.require(original_files(source) == meta and io.digest(source / "manifest.json") == parent,
              "上游存档发生变化")
    identity = dict(stage=3, split="validation", independent_test="closed", frozen=False,
                    model="history-v1/TREE", model_sha256=previous["models/history-v1.json.gz"],
                    run_id=run_id, version=version, versions=io.versions(), parent_sha256=parent,
                    validation_sha256=meta["validation_sha256"], source=code,
                    protected_files=len(previous), batch_size=2048, threads=2, tolerance=A.TOL)
    if verify:
        m = read(dest / "manifest.json")
        D.require(m["identity"] == identity and m["positions"] == private, "解释清单不符")
        for path, sha in m["files"].items():
            D.require(io.digest(dest / path) == sha, "解释产物校验失败")
        with np.load(dest / "contributions.npz", allow_pickle=False) as z:
            np.testing.assert_array_equal(z["contributions"], values)
            np.testing.assert_array_equal(z["raw"], raw)
            np.testing.assert_array_equal(z["columns"], np.asarray(D.FULL + ["base"]))
        D.require(report == read(dest / "summary.json"), "聚合指标或样本回放不符")
    else:
        dest.mkdir(parents=True, exist_ok=False)
        np.savez_compressed(dest / "contributions.npz", contributions=values, raw=raw,
                            columns=np.asarray(D.FULL + ["base"]))
        io.write_report(dest / "summary.json", report)
        files = {k: io.digest(dest / k) for k in ("contributions.npz", "summary.json")}
        io.write_report(dest / "manifest.json", dict(identity=identity, positions=private, files=files,
                        elapsed_seconds=perf_counter()-start, peak_mib=H.rss()))
    print("全量验证通过", report["errors"], flush=True)
    for k, f in sorted(report["features"].items(), key=lambda a: -a[1]["pair"])[:10]:
        print(k, *(round(f[t], 6) for t in ("pair","user","within")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--version", default="tree-v1")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        run(args.run_id, args.version, args.verify)
