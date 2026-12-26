"""RF02 step 2: stratify saved validation predictions by training job ID overlap."""
import argparse
import csv
from io import StringIO
from pathlib import Path

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from . import eda_evaluate as E, model_io as io, verify_rf02_inputs as V
from .diagnose_history import read
from .history_data import require


MODELS = ("TREE", "RF02")
METRICS = ("auc", "ap", "recall10")
LAYERS = ("seen", "unseen", "all")


def top_weights(s, k=10):
    """Expected inclusion probability at a tied cutoff in the full candidate set."""
    require(k > 0 and s.ndim == 1 and np.isfinite(s).all(), "无效分数或截断值")
    if len(s) <= k:
        return np.ones(len(s))
    cut = np.partition(s, len(s)-k)[len(s)-k]
    above, tied = s > cut, s == cut
    return above.astype(float) + tied * ((k - above.sum()) / tied.sum())


def ranking(y, score, parts):
    weights = np.zeros(len(y))
    boundary = 0
    for ix in parts:
        w = top_weights(score[ix])
        np.testing.assert_allclose(w.sum(), min(10, len(w)), atol=1e-12, rtol=0)
        boundary += int(((w > 0) & (w < 1)).any())
        weights[ix] = w
    ref = E.top_metrics(y, score, parts)
    return weights, ref, boundary


def summarize(uid, seen, y, predictions):
    """No retraining, pair filtering, within-layer reranking or per-user outcome grouping."""
    uid, seen, y = np.asarray(uid), np.asarray(seen), np.asarray(y, dtype=int)
    require(len(y) and uid.shape == y.shape == seen.shape and seen.dtype == bool and
            np.isin(y, [0, 1]).all() and y.any(), "分层或标签错误")
    parts = E.slices(uid)
    require(len(parts) == len(np.unique(uid)), "同一用户的候选未连续存放")
    starts = np.array([sl.start for sl in parts])
    def per_user(values):
        return np.add.reduceat(values, starts)
    masks = {"seen": seen, "unseen": ~seen, "all": np.ones_like(seen)}
    positives = {g: per_user(y * mask) for g, mask in masks.items()}
    np.testing.assert_array_equal(positives["seen"] + positives["unseen"], positives["all"])
    rows, checks = {}, {}
    for g, mask in masks.items():
        pairs = int(mask.sum())
        pos = int(positives[g].sum())
        rows[g] = dict(layer=g, pairs=pairs, users=int((per_user(mask.astype(int)) > 0).sum()),
                       positives=pos, positive_rate=pos/pairs if pairs else None,
                       recall_users=int((positives[g] > 0).sum()))
    for name in MODELS:
        score = np.asarray(predictions[name], dtype=float)
        require(score.shape == y.shape and np.isfinite(score).all(), "冻结分数错误")
        weights, ref, tied = ranking(y, score, parts)
        hits = {}
        for g, mask in masks.items():
            # Equal scores can span both strata. Compute tie weights before applying mask.
            hits[g] = per_user(weights * y * mask)
            labels, scores = y[mask], score[mask]
            valid = positives[g] > 0
            recall = hits[g][valid] / positives[g][valid]
            rows[g].update({
                name+"_auc": float(roc_auc_score(labels, scores)) if np.unique(labels).size == 2 else None,
                name+"_ap": float(average_precision_score(labels, scores)) if labels.any() else None,
                name+"_hits10": float(hits[g].sum()),
                name+"_recall10": float(recall.mean()) if valid.any() else None,
            })
            if g == "all":
                np.testing.assert_allclose(recall, ref[:, 1], rtol=0, atol=1e-12)
                np.testing.assert_allclose(hits[g][valid], ref[:, 2], rtol=0, atol=1e-12)
        expected = np.zeros(len(parts))
        expected[positives["all"] > 0] = ref[:, 2]
        residual = hits["seen"] + hits["unseen"] - expected
        np.testing.assert_allclose(residual, 0, rtol=0, atol=1e-12)
        checks[name] = dict(users_checked=len(parts), boundary_tie_users=tied,
                            max_user_hit_error=float(np.max(np.abs(residual))))
    for row in rows.values():
        for field in METRICS:
            a, b = (row[m+"_"+field] for m in MODELS)
            row["RF02_minus_TREE_"+field] = None if a is None or b is None else b-a
    return rows, checks


def evaluate():
    manifest = read(V.DEST / "manifest.json")
    require(manifest["source_sha256"] == io.digest(Path(V.__file__)) and
            manifest["frozen_sha256"] == io.digest(V.FROZEN / "manifest.json"),
            "步骤一脚本或冻结清单变化")
    frozen = V.F.read_frozen(V.RUN)
    train, scores = V.aligned(frozen)
    seen = scores.jd_no.isin(train.jd_no).to_numpy()
    rows, checks = summarize(scores.user_id.to_numpy(), seen, scores.delivered.to_numpy(),
                             {k:scores[k].to_numpy() for k in MODELS})
    for g, mask in zip(LAYERS, (seen, ~seen, np.ones(len(seen), dtype=bool))):
        rows[g]["jobs"] = int(scores.jd_no[mask].nunique())
    for g, n, jobs in (("seen",41166,27148), ("unseen",31728,30337), ("all",72894,57485)):
        require((rows[g]["pairs"], rows[g]["jobs"]) == (n, jobs), "岗位分组不符")
    require(rows["seen"]["positives"]+rows["unseen"]["positives"] == 9802 and
            rows["all"]["recall_users"] == 671, "有效用户或投递数不符")
    for name in MODELS:
        for field in METRICS:
            np.testing.assert_allclose(rows["all"][name+"_"+field], frozen["validation"][name][field],
                                       atol=1e-12, rtol=0)
    checks.update(definition="seen iff matching jd_no occurs in train; validation only",
                  ranking="expected top-10 inclusion in full user pool; macro over users with positives in stratum",
                  source_sha256=io.digest(Path(__file__)), step1_sha256=io.digest(V.DEST / "manifest.json"),
                  validation_scores_sha256=io.digest(V.SCORES),
                  delta="RF02 minus TREE", counts_reconciled=True, overall_metrics_match_frozen=True)
    return rows, checks


def run(verify):
    dest, log = V.DEST / "job_seen.csv", V.DEST / "job_seen_checks.json"
    require(verify or not (dest.exists() or log.exists()), "已有分层输出，请改用 --verify")
    rows, checks = evaluate()
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(rows["all"]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows.values())
    data = out.getvalue().encode("utf-8-sig")
    if not verify:
        with dest.open("xb") as f:
            f.write(data)
    require(dest.read_bytes() == data, "分层表与复算不符")
    checks["csv_sha256"] = io.digest(dest)
    if verify:
        require(read(log) == checks, "指标校验记录不同")
    else:
        io.write_report(log, checks)
    print(out.getvalue(), end="")
    print("逐人核对与冻结验证指标复核通过。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    run(parser.parse_args().verify)
