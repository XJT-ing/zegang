"""验证同一模型对正文置空的反应，分开报告整体排序和原阈值分类。"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import expit
from threadpoolctl import threadpool_limits

from . import explain_tree as T, history_data as D, history_metrics as M, model_io as io, shap_analysis as A
from .diagnose_history import read


def read_validated(dest):
    m = read(dest / "manifest.json")
    for name, h in m["files"].items():
        D.require(io.digest(dest / name) == h, f"阶段三文件发生变化 {name}")
    return read(dest / "summary.json"), m


def blank_check(rows, x, archive):
    """从验证原始岗位表抽样清空描述，验证快速转换覆盖全部间接受影响的列。"""
    ids = np.random.default_rng(42).choice(np.flatnonzero(x.body_missing.eq(0)), size=256, replace=False)
    ids.sort()
    keys = rows.iloc[ids][D.KEYS].reset_index(drop=True)
    _, vec = D.baseline(archive)

    def fields(table, key, cols):
        return pd.read_parquet(D.F.DATA / (table + ".parquet"), columns=[key] + cols,
                               filters=[(key, "in", keys[key].unique().tolist())]).set_index(key)[cols]

    users = fields("users", "user_id", D.USER)
    jobs = fields("jobs", "jd_no", D.JOB)
    old = D.transform(vec, keys, users, jobs)
    np.testing.assert_allclose(old.to_numpy(), x.iloc[ids].to_numpy(), atol=1e-6, rtol=0)
    actual = D.transform(vec, keys, users, jobs.assign(job_description=""))
    reduced = A.without_body(old)
    np.testing.assert_array_equal(reduced.to_numpy(), actual.to_numpy())
    return len(keys)


def run(run_id, version, verify):
    source, dest = T.locations(run_id, version)
    target = dest / "sensitivity.json"
    if not verify:
        D.require(not target.exists(), "补充实验已存在，使用 --verify 复核")
    s, m = read_validated(dest)
    meta, archive, tree, models, x, rows = T.inputs(source)
    D.require(meta["validation_sha256"] == m["identity"]["validation_sha256"], "非原始验证集")
    n = blank_check(rows, x, archive)
    with np.load(dest / "contributions.npz", allow_pickle=False) as z:
        values = z["contributions"]
        A.check_sum(values, z["raw"], rows.TREE.to_numpy())
    cut = models["TREE"]["classification"]["threshold"]
    original = rows.TREE.to_numpy()
    recomputed = expit(values.sum(axis=1))
    boundary = (original >= cut) != (recomputed >= cut)
    D.require(np.all(original[boundary] == cut), "非边界样本发生翻转")
    ev = M.Evaluation(rows.user_id, rows.delivered)
    baseline, _ = ev.measure(original, threshold=cut)
    D.require(baseline == read(source / "metrics.json")["validation"]["TREE"], "基线未复现")
    masked = tree.predict(A.without_body(x), num_threads=2, validate_features=True)
    changed, _ = ev.measure(masked, threshold=cut)
    b = s["body"]
    D.require(changed["classification"]["tp"] == b["masked_positive"]["after_hits"] +
              b["positive_missing"]["predicted"], "置空验证出现不一致")
    # 单独翻转缺失标志只用于核对模型确实未使用这列，不把无效输入视作真实岗位。
    toggled = x.assign(body_missing=np.float32(1) - x.body_missing)
    flag = tree.predict(toggled, num_threads=2, validate_features=True)
    np.testing.assert_array_equal(flag, original)
    slices = {}
    for name, masks in {
        "pay_overlap": {"yes": x.pay_overlap.eq(1), "no": x.pay_unknown.eq(0) & x.pay_overlap.eq(0),
                        "unknown": x.pay_unknown.eq(1)},
        "degree_gap": {"below": x.degree_gap.lt(0), "equal": x.degree_gap.eq(0) & x.degree_unknown.eq(0),
                       "above": x.degree_gap.gt(0), "unknown": x.degree_unknown.eq(1)}
    }.items():
        np.testing.assert_array_equal(np.stack(list(masks.values())).sum(axis=0), np.ones(len(x)))
        slices[name] = {k: dict(n=int(mask.sum()), mean=float(values[mask, D.FULL.index(name)].mean()))
                        for k, mask in masks.items()}
    report = dict(model=s["model"], split="validation", script_sha256=io.digest(Path(__file__)),
                  summary_sha256=m["files"]["summary.json"], blank_crosscheck=n, threshold=cut,
                  flag_only_max_error=float(np.max(np.abs(flag-original))), status_changes=int(boundary.sum()),
                  exact_threshold_count=int((original == cut).sum()),
                  boundary_max_error=float(np.max(np.abs(original[boundary]-recomputed[boundary]), initial=0)),
                  original=baseline, all_blank=changed, slices=slices)
    if verify:
        D.require(report == read(target), "补充实验复算不符")
    else:
        io.write_report(target, report)
    print(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-id", required=True)
    p.add_argument("--version", default="tree-v1")
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    with threadpool_limits(limits=2):
        run(args.run_id, args.version, args.verify)
