"""把本机 history-v2 汇总和曲线转换成可离线阅读的验证页，不嵌入逐行数据。"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from threadpoolctl import threadpool_limits

from . import history_data as D, history_metrics as M, history_v2 as H, model_io as io
from .diagnose_history import original_files, read


TEMPLATE = Path(__file__).with_name("negative_results.html")


def split_auc(out, metrics):
    scores = pd.read_parquet(out / "validation_scores.parquet")
    rows = D.attach("validation", scores[D.KEYS])
    D.require(rows.delivered.equals(scores.delivered), "验证标签不一致")
    pos, b, u = D.kinds(rows)
    y = rows.delivered.to_numpy(int)
    uid, users = pd.factorize(rows.user_id)
    draws = M.user_draws(len(users))
    summary, trials = {}, {"B": {}, "U": {}}
    weight = b.sum() / (b.sum()+u.sum())
    for name, values in metrics["validation"].items():
        s = scores[name].to_numpy()
        summary[name] = {}
        for key, negative in (("B", b), ("U", u)):
            mask = pos | negative
            summary[name][key] = float(roc_auc_score(y[mask], s[mask]))
            if name.startswith(("N", "M-")):
                calc = M.WeightedScores(uid[mask], y[mask], s[mask])
                trials[key][name] = np.array([calc.calculate(w)[0] for w in draws])
        np.testing.assert_allclose(summary[name]["B"], metrics["browsed"][name]["auc"], rtol=0, atol=1e-12)
        np.testing.assert_allclose(summary[name]["B"]*weight + summary[name]["U"]*(1-weight),
                                   values["auc"], rtol=0, atol=1e-12)
    pairs = {f"{g}_vs_N0": [(g, "N0")] for g in ("N1", "N2", "N3")}
    pairs["M-B_vs_M-U"] = [(f"M-B-{seed}", f"M-U-{seed}") for seed in H.S.SEEDS]
    differences = {}
    for name, matches in pairs.items():
        differences[name] = {}
        for key, series in trials.items():
            point = np.mean([summary[a][key]-summary[b_][key] for a, b_ in matches])
            dist = np.mean([series[a]-series[b_] for a, b_ in matches], axis=0)
            differences[name][key] = M.interval(point, dist)
    return dict(positive=int(pos.sum()), B=int(b.sum()), U=int(u.sum()), B_share=weight,
                by_run=summary, subgroup_deltas=differences)


def points(x, y):
    """图形抽点。细分左端，另保留每一段的上下包络。度量均取完整数据。"""
    if x[0] > x[-1]:
        x, y = x[::-1], y[::-1]
    bins = np.searchsorted(np.linspace(0, 1, 480)**1.5, x)
    edges = np.r_[0, np.flatnonzero(np.diff(bins)) + 1, len(x)]
    take = []
    for a, b in zip(edges[:-1], edges[1:]):
        take.extend((a, a + np.argmin(y[a:b]), a + np.argmax(y[a:b]), b-1))
    idx = np.unique(take)
    return np.column_stack((x[idx], y[idx])).round(6).tolist()


def render(run_id, verify=False):
    out, _ = H.paths(run_id)
    manifest = original_files(out)
    metrics = read(out / "metrics.json")
    dest = out / "负样本实验结果.html"
    slices = out / "subgroups.json"
    if not verify:
        D.require(not dest.exists() and not slices.exists(), "已有结果，请使用 --verify 核对")
    sub = split_auc(out, metrics)
    traces = {}
    for name in metrics["validation"]:
        with np.load(out / "curves" / f"{name}.npz", allow_pickle=False) as f:
            traces[name] = [points(f["fpr"], f["tpr"]), points(f["recall"][:-1], f["precision"][:-1])]
    data = dict(metrics=metrics, training=read(out / "training.json"), sub=sub, curves=traces,
                diagnostics=read(out / "diagnostics.json")["diagnostics"], costs=manifest["costs"],
                run=run_id, hashes=manifest["old_files_unchanged"])
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    html = TEMPLATE.read_text(encoding="utf8").replace("/*DATA*/", text.replace("<", r"\u003c"))
    D.require(all(field not in html for field in ("user_id", "jd_no", "job_description",
                                                 "validation_scores.parquet", "fetch(")), "页面包含非汇总信息")
    if verify:
        D.require(read(slices) == sub and dest.read_text(encoding="utf8") == html, "页面或分层指标已变化")
    else:
        io.write_report(slices, sub)
        dest.write_text(html, encoding="utf8")
    print("页面与分组 AUC 完成", dest.name, sub["subgroup_deltas"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        render(args.run_id, args.verify)
