"""择岗历史投递实验 1–2。python -m tools.history_v2 --run-id <新目录名>"""
import argparse
import gc
import json
import re
import subprocess
from time import perf_counter

import lightgbm as lgb
import numpy as np
import pandas as pd
import psutil
from threadpoolctl import threadpool_limits

from . import history_data as D
from . import history_metrics as M
from . import history_sampling as S
from . import model_io as io


ROOT = D.F.ROOT
RESULTS = ROOT / "results" / "history-v2"
MODELS = ROOT / "models" / "history-v2"
SCHEMA = "history-v2-negatives"


def paths(run_id):
    D.require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", run_id), "无效运行编号")
    return RESULTS / run_id, MODELS / run_id


def sources():
    files = [*sorted((ROOT / "tools").glob("history_*.py")),
             *sorted((ROOT / "tests").glob("test_history_*.py"))]
    return {p.relative_to(ROOT).as_posix(): io.digest(p) for p in files}


def rss():
    info = psutil.Process().memory_info()
    return getattr(info, "peak_wset", info.rss) / 2**20


def predict(params, x):
    columns = params["columns"]
    if "booster" in params:
        D.require(columns == D.FULL, "树模型列不一致")
        booster = lgb.Booster(model_str=params["booster"])
        return booster.predict(x, num_threads=2, validate_features=True)
    return io.predict_linear(params, x[columns].to_numpy())


def rehearsal(mapping, meta, vectorizer):
    keys = D.partition_keys("validation", mapping)
    x = D.raw_features(vectorizer, keys)
    old = D.cached("validation", keys)
    error = float(np.max(np.abs(x.to_numpy() - old.to_numpy())))
    D.require(error <= 1e-6, "验证特征回放失败")
    models = meta["models"]
    locked = {k: (lambda k=k: predict(models[k], x), models[k]["classification"]["threshold"])
              for k in ("TREE", "B2", "R")}
    rows, scores, fixed = M.locked_replay(keys, locked, lambda: D.attach("validation", keys))
    # ALL 没有历史阈值，单独按本轮验证规则评价。
    scores["ALL"] = predict(models["ALL"], x)
    saved = pd.read_parquet(D.F.OUT / "validation_scores.parquet")
    D.require(saved[D.KEYS].equals(keys), "验证预测人岗键错位")
    ev = M.Evaluation(rows.user_id, rows.delivered)
    D.require((ev.counts["rank_users"], ev.counts["auc_users"]) == (671, 665), "用户分母不符")
    refs = json.loads((ROOT / "results/eda/validation.json").read_text(encoding="utf8"))
    ref = {r["model"]: r for r in refs["experiments"]}
    matches = {}
    for name, score in scores.items():
        matches[name] = io.check_scores(saved[name].to_numpy(), score, ev.parts)
        result, _ = ev.validation(score)
        for new, old_name in zip(M.METRICS[:4], ("auc", "ap", "ndcg", "recall")):
            np.testing.assert_allclose(result[new], ref[name][old_name], atol=1e-6, rtol=0)
        if name in fixed:
            for field, value in models[name]["classification"].items():
                np.testing.assert_allclose(fixed[name]["classification"][field], value, atol=1e-6, rtol=0)
    return x, rows, scores, ev, dict(feature_max_error=error, scores=matches, fixed_thresholds=fixed)


def fit(tr, x, idx, weights, va, ev):
    y = tr.delivered.to_numpy(int)[idx]
    sample = x.iloc[idx]
    D.validate_x(sample)
    clf = lgb.LGBMClassifier(**S.PARAMS)
    start = perf_counter()
    clf.fit(sample, y, sample_weight=weights)
    fit_seconds = perf_counter() - start
    start = perf_counter()
    s = clf.predict_proba(va)[:, 1]
    predict_seconds = perf_counter() - start
    params = dict(columns=D.FULL, target="delivered", booster=clf.booster_.model_to_string(),
                  train_rows=len(idx), classification=M.classify(ev.y, s, M.best_cut(ev.y, s)))
    return params, s, dict(fit_seconds=fit_seconds, predict_seconds=predict_seconds,
                           process_peak_mib_to_date=rss())


def compare_all(metrics, samples):
    pairs = {f"{g}_vs_N0": [(g, "N0")] for g in ("N1", "N2", "N3")}
    for a, b in [("M-B", "M-U"), ("M-B", "M-mix"), ("M-U", "M-mix")]:
        aligned = [(f"{a}-{s}", f"{b}-{s}") for s in S.SEEDS]
        pairs[f"{a}_vs_{b}"] = aligned
        for seed, pair in zip(S.SEEDS, aligned):
            pairs[f"{a}_vs_{b}_{seed}"] = [pair]
    summary = {}
    for group in S.MATCHED:
        summary[group] = {}
        for key in M.METRICS:
            values = [metrics[f"{group}-{s}"][key] for s in S.SEEDS]
            summary[group][key] = dict(mean=float(np.mean(values)), min=min(values), max=max(values))
    return dict(seed_summary=summary, comparisons={k: M.comparison(metrics, samples, v)
                                                 for k, v in pairs.items()})


def evaluate(out, va, ev, scores):
    metrics, conditional, samples = {}, {}, {}
    draws = M.user_draws(len(ev.parts))
    mask = va.browsed.to_numpy(bool)
    sub = M.Evaluation(va.user_id.to_numpy()[mask], ev.y[mask])
    D.require(sub.counts["pairs"] == 20721 and sub.counts["positives"] == 9802, "浏览子组分母变化")
    (out / "curves").mkdir()
    for name, score in scores.items():
        metrics[name], user = ev.validation(score)
        cut = metrics[name]["classification"]["threshold"]
        conditional[name] = sub.measure(score[mask], threshold=cut)[0]
        np.savez_compressed(out / "curves" / f"{name}.npz", **M.curves(ev.y, score))
        if name.startswith(("N", "M-")):
            samples[name] = M.bootstrap(ev, score, metrics[name], user, draws)
            print("用户配对重抽完成", name, flush=True)
    np.savez_compressed(out / "bootstrap.npz", **samples)
    report = dict(counts=ev.counts, validation=metrics, browsed_counts=sub.counts, browsed=conditional,
                  bootstrap=dict(seed=42, repeats=M.REPEATS, columns=M.METRICS, unit="user",
                                 interval="paired percentile 95%, validation, fixed training seeds"),
                  **compare_all(metrics, samples))
    io.write_report(out / "metrics.json", report)
    return report


def run(run_id):
    start = perf_counter()
    out, model_dir = paths(run_id)
    D.require(not out.exists() and not model_dir.exists(), "运行编号已存在，禁止覆盖")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    before, source = D.snapshot(), sources()
    meta, vectorizer = D.baseline(before)
    mapping = D.assignments()
    print("旧模型与特征摘要通过，开始验证回放", head[:8], flush=True)
    va_x, va, scores, ev, replay = rehearsal(mapping, meta, vectorizer)
    print("TREE", replay["scores"]["TREE"], flush=True)
    train_keys = D.partition_keys("train", mapping)
    tr, x = D.attach("train", train_keys), D.cached("train", train_keys)
    D.require(set(tr.user_id).isdisjoint(va.user_id), "跨区用户")
    keys = {k: D.fingerprint(t[D.KEYS]) for k, t in (("train", tr), ("validation", va))}
    labels = D.fingerprint(va[D.KEYS + ["delivered"]])
    out.mkdir(parents=True, exist_ok=False)
    model_dir.mkdir(parents=True, exist_ok=False)
    io.write_report(out / "replay.json", replay)
    io.write_report(out / "inputs.json", before)
    costs = dict(replay_and_input_seconds=perf_counter()-start, initial_peak_mib=rss())
    plans, params, selected = {}, {}, {}
    for name, idx, weights in S.plans(tr):
        info = S.audit(tr, idx, weights)
        if name.startswith("M-"):
            D.require((info["users"], info["P"]["count"], info["B"]["count"]+info["U"]["count"])
                      == (2946, 41972, 46825), "匹配组规模不符")
            selected[name] = idx.astype("int32")
        elif name == "N1":
            selected[name] = idx.astype("int32")
        params[name], scores[name], timing = fit(tr, x, idx, weights, va_x, ev)
        plans[name] = dict(**info, **timing, validation_sha256=labels,
                           sampling_seed=int(name.rsplit("-", 1)[-1]) if name.startswith("M-") else None)
        if name == "N0":
            replay["N0_vs_TREE"] = io.check_scores(scores["TREE"], scores[name], ev.parts)
        print(f"{name:10s}  AUC {M.roc_auc_score(ev.y, scores[name]):.7f}  {timing['fit_seconds']:.2f}s", flush=True)
    D.require(len(plans) == 13 and D.fingerprint(va[D.KEYS + ["delivered"]]) == labels, "对照不完整")
    np.savez_compressed(out / "train_indices.npz", **selected)
    bundle = model_dir / "negatives.json.gz"
    io.save_bundle(bundle, io.package(SCHEMA, vectorizer, params, tree_params=S.PARAMS, plans=plans,
                   source_sha256=before["models/history-v1.json.gz"], train_keys=keys["train"],
                   validation_sha256=labels, classification_rule="max validation F1; lowest cut; score >= cut"))
    restored, _ = io.load_bundle(bundle, SCHEMA)
    replay["reloaded"] = {}
    for name, model in restored["models"].items():
        again = predict(model, va_x)
        replay["reloaded"][name] = io.check_scores(scores[name], again, ev.parts)
        D.require(M.classify(ev.y, again, model["classification"]["threshold"]) == model["classification"],
                  "数值模型回放后混淆矩阵变化")
    io.write_report(out / "replay.json", replay)
    io.write_report(out / "training.json", plans)
    pd.concat([va[D.KEYS + ["delivered"]], pd.DataFrame(scores)], axis=1).to_parquet(
        out / "validation_scores.parquet", index=False, compression="zstd")
    del x, tr, train_keys, selected, params, restored, vectorizer, meta
    gc.collect()
    start_eval = perf_counter()
    report = evaluate(out, va, ev, scores)
    costs["metrics_seconds"] = perf_counter()-start_eval
    print("N3 - N0", report["comparisons"]["N3_vs_N0"]["auc"], flush=True)
    print("M-B - M-U", report["comparisons"]["M-B_vs_M-U"]["auc"], flush=True)
    D.require(before == D.snapshot(), "旧数据、模型或发布文件发生了变化")
    D.require(source == sources(), "运行中源码变化")
    files = {p.relative_to(ROOT).as_posix(): io.digest(p)
             for folder in (out, model_dir) for p in folder.rglob("*") if p.is_file()}
    costs.update(total_seconds=perf_counter()-start, process_peak_mib=rss())
    io.write_report(out / "manifest.json", dict(run_id=run_id, git_base=head, source_sha256=source,
                    versions={**io.versions(), "psutil": psutil.__version__}, columns=D.FULL, keys=keys,
                    validation_sha256=labels, train_sizes=D.SIZES, model_parameters=S.PARAMS,
                    costs=costs, old_files_unchanged=len(before), files=files,
                    stages=[1, 2], independent_test="closed", frozen=False))
    print("验证完成", costs, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    args = parser.parse_args()
    try:
        D.development(args.split)
    except PermissionError as exc:
        parser.error(str(exc))
    with threadpool_limits(limits=2):
        run(args.run_id)


if __name__ == "__main__":
    main()
