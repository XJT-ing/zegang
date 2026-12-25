"""复核 history-v2 存档，分析验证集的候选差异、分数并列及分层误差。"""
import argparse
import json
from time import perf_counter

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.metrics import average_precision_score, roc_auc_score
from threadpoolctl import threadpool_limits

from . import history_data as D, history_metrics as M, history_v2 as H, model_io as io


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def original_files(out):
    manifest = read(out / "manifest.json")
    D.require(manifest["stages"] == [1, 2] and manifest["independent_test"] == "closed", "阶段不匹配")
    for path, h in {**manifest["source_sha256"], **manifest["files"]}.items():
        D.require(io.digest(H.ROOT / path) == h, f"存档校验失败 {path}")
    D.require(D.snapshot() == read(out / "inputs.json"), "旧文件摘要变化")
    return manifest


def verify(out, model_dir):
    manifest = original_files(out)
    scores = pd.read_parquet(out / "validation_scores.parquet")
    mapping = D.assignments()
    keys = D.partition_keys("validation", mapping)
    train = D.partition_keys("train", mapping)
    D.require(keys.equals(scores[D.KEYS]) and D.fingerprint(train) == manifest["keys"]["train"]
              and D.fingerprint(keys) == manifest["keys"]["validation"], "键摘要不符")
    rows = D.attach("validation", keys)
    D.require(rows.delivered.equals(scores.delivered) and D.fingerprint(scores[D.KEYS+["delivered"]])
              == manifest["validation_sha256"], "验证标签错位")
    x = D.cached("validation", keys)
    metrics = read(out / "metrics.json")
    ev = M.Evaluation(rows.user_id, rows.delivered)
    models, _ = io.load_bundle(model_dir / "negatives.json.gz", H.SCHEMA)
    plans = read(out / "training.json")
    D.require(models["plans"] == plans and len(plans) == 13, "缺少配置")
    with np.load(out / "train_indices.npz", allow_pickle=False) as indices:
        tr = D.attach("train", train)
        for name, idx, weight in H.S.plans(tr):
            if name == "N1" or name.startswith("M-"):
                np.testing.assert_array_equal(indices[name], idx)
            for k, val in H.S.audit(tr, idx, weight).items():
                D.require(plans[name][k] == val, f"权重或抽样复核失败 {name}")
            D.require(plans[name]["validation_sha256"] == manifest["validation_sha256"], "验证集变化")
    del tr
    refs, _ = D.baseline(read(out / "inputs.json"))
    for name, metric in metrics["validation"].items():
        p = models["models"][name] if name in plans else refs["models"][name]
        s = scores[name].to_numpy()
        io.check_scores(s, H.predict(p, x), ev.parts)
        measured, _ = ev.validation(s)
        D.require(measured == metric, f"存档指标复算不一致 {name}")
        with np.load(out / "curves" / f"{name}.npz", allow_pickle=False) as curve:
            np.testing.assert_allclose(np.trapezoid(curve["tpr"], curve["fpr"]), metric["auc"], atol=1e-12)
            np.testing.assert_allclose(-np.diff(curve["recall"]) @ curve["precision"][:-1], metric["ap"],
                                       rtol=0, atol=1e-12)
    return train, rows, x, scores, ev, metrics


def templates(train, rows):
    """只对这两区内的岗位比对标题和正文。分批读取，不输出文本或岗位编号。"""
    base, needed = set(train.jd_no), set(rows.jd_no)
    seen = rows.jd_no.isin(base).to_numpy()
    training_text, new_text = set(), {}
    table = pq.ParquetFile(D.F.DATA / "jobs.parquet")
    for batch in table.iter_batches(batch_size=8192, columns=["jd_no", "jd_title", "job_description"]):
        for key, title, body in batch.to_pandas().itertuples(index=False, name=None):
            if key in base:
                training_text.add((title or "", body or ""))
            elif key in needed:
                new_text[key] = (title or "", body or "")
    same = rows.jd_no.isin([k for k, item in new_text.items() if item in training_text]).to_numpy()
    return seen, same


def tie_counts(y, score):
    _, inv, n = np.unique(score, return_inverse=True, return_counts=True)
    pos = np.bincount(inv, weights=y)
    return int(pos @ (n - pos))


def variation(x, rows, ev, scores):
    ids = rows.user_id
    varying = {}
    sizes = ids.value_counts(sort=False)
    for col in x:
        by_person = x[col].groupby(ids).nunique()
        peak = x[col].groupby(ids).value_counts().groupby(level=0).max()
        varying[col] = dict(constant_users=int(by_person.eq(1).sum()),
                            mode_ge_95_users=int((peak / sizes >= .95).sum()))
    duplicate = {}
    ties = {}
    y = ev.y
    total = sum(int(y[ix].sum()) * int((1-y[ix]).sum()) for ix in ev.parts)
    for name in ("B2", "R", "ALL", "TREE"):
        cols = D.PLANS["ALL" if name == "TREE" else name]
        z = pd.concat([rows[["user_id", "delivered"]], x[cols]], axis=1)
        g = z.groupby(["user_id"] + cols, sort=False).delivered
        mixed = g.transform("nunique").eq(2)
        duplicate[name] = dict(columns=len(cols), mixed_rows=int(mixed.sum()),
                               mixed_users=int(ids[mixed].nunique()), mixed_positive=int(y[mixed].sum()),
                               mixed_groups=int(g.nunique().eq(2).sum()))
        s = scores[name].to_numpy()
        within = sum(tie_counts(y[ix], s[ix]) for ix in ev.parts)
        ties[name] = dict(within_user_pairs=total, within_user_ties=within, within_user_rate=within/total,
                          global_rate=tie_counts(y, s) / int(y.sum() * (1-y).sum()))
    return dict(variation=varying, mixed_labels=duplicate, tied_scores=ties)


def slices(train, rows, x, scores, ev, metrics):
    pos, b, u = D.kinds(rows)
    y, s = ev.y, scores.TREE.to_numpy()
    seen, template = templates(train, rows)
    flags = {"repeated": rows.event_rows.gt(1).to_numpy(), "flags_changed": rows.conflicting_flags.to_numpy(),
             "body_missing": x.body_missing.eq(1).to_numpy(), "seen_job": seen}
    masks = {**flags, **{"not_" + k: ~mask for k, mask in flags.items()},
             "P_B": pos | b, "P_U": pos | u, "same_text_new_id": template, "new_text": ~seen & ~template}
    ref = metrics["validation"]["TREE"]
    cut = ref["classification"]["threshold"]
    results = {}
    for k, mask in masks.items():
        z, pred = y[mask], s[mask]
        c = M.classify(z, pred, cut)
        both = 0 < z.sum() < len(z)
        results[k] = dict(pairs=len(z), users=rows.user_id[mask].nunique(), positives=int(z.sum()),
                          negatives=int(len(z)-z.sum()), auc=roc_auc_score(z, pred) if both else None,
                          ap=average_precision_score(z, pred) if z.sum() else None, classification=c,
                          fpr=c["fp"] / (len(z)-z.sum()) if z.sum() < len(z) else None,
                          fnr=c["fn"] / z.sum() if z.sum() else None)
    old = read(H.ROOT / "results/eda/stress.json")["cold"]
    for k, old_key in [("same_text_new_id", "new_id_same_text"), ("new_text", "new_text"),
                       ("seen_job", "seen_id")]:
        D.require(results[k]["pairs"] == old[old_key]["rows"], "模板口径变化")
        np.testing.assert_allclose(results[k]["ap"], old[old_key]["tree_ap"], atol=1e-12, rtol=0)
    a, d = results["P_B"]["auc"], results["P_U"]["auc"]
    np.testing.assert_allclose((b.sum()*a+u.sum()*d)/(b.sum()+u.sum()), ref["auc"], atol=1e-12, rtol=0)
    calculators = [M.WeightedScores(ev.uid[m], y[m], s[m]) for m in (pos | b, pos | u)]
    diff = [calculators[0].calculate(w)[0] - calculators[1].calculate(w)[0]
            for w in M.user_draws(len(ev.parts))]
    return dict(slices=results, B_minus_U_auc=M.interval(a-d, np.asarray(diff)))


def run(run_id, verify_only):
    start = perf_counter()
    out, models = H.paths(run_id)
    dest = out / "diagnostics.json"
    if not verify_only:
        D.require(not dest.exists(), "诊断已存在，可用 --verify 校验")
    train, rows, x, scores, ev, metrics = verify(out, models)
    print("已复核原文件、抽样索引、权重、17 列分数、曲线面积和指标。", flush=True)
    data = {**variation(x, rows, ev, scores), **slices(train, rows, x, scores, ev, metrics)}
    original_files(out)
    if verify_only:
        saved = read(dest)
        D.require(data == saved["diagnostics"] and io.digest(__file__) == saved["code_sha256"],
                  "诊断或代码摘要发生变化")
    else:
        io.write_report(dest, dict(code_sha256=io.digest(__file__), diagnostics=data,
                                    seconds=perf_counter()-start, process_peak_mib=H.rss()))
    print("分层核查通过", data["B_minus_U_auc"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        run(args.run_id, args.verify)
