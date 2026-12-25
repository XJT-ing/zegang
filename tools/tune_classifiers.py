"""固定配置 → 27 组离散搜索 → 一次 N3 组合。仅读取训练、验证数据。"""
import argparse
import gc
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
import psutil
from threadpoolctl import threadpool_limits

from . import history_data as D, history_metrics as M, history_sampling as S, history_v2 as H
from . import model_io as io, tuning_models as T
from .diagnose_history import original_files, read


def input_state(parent_id):
    source, upstream = H.paths(parent_id)
    m = original_files(source)
    explanation = source / "explanations/tree-v1/manifest.json"
    audit = read(explanation)
    D.require(audit["identity"]["parent_sha256"] == io.digest(source / "manifest.json"), "解释版本错位")
    for name, h in audit["files"].items():
        D.require(io.digest(explanation.parent / name) == h, "阶段三结果已变化")
    D.require(io.versions() == {k:m["versions"][k] for k in io.versions()}, "环境版本变化")
    base, _ = D.baseline(read(source / "inputs.json"))
    weights, _ = io.load_bundle(upstream/"negatives.json.gz", H.SCHEMA)
    users = D.assignments()
    parts = {}
    for split in ("train", "validation"):
        keys = D.partition_keys(split, users)
        D.require(D.fingerprint(keys) == m["keys"][split], "分区键不一致")
        parts[split] = (D.attach(split, keys), D.cached(split, keys))
    tr, x = parts["train"]
    va, xv = parts["validation"]
    D.require(D.fingerprint(va[D.KEYS+["delivered"]]) == m["validation_sha256"], "验证标签不一致")
    D.require(set(tr.user_id).isdisjoint(va.user_id), "用户跨区")
    saved = pd.read_parquet(source / "validation_scores.parquet", columns=D.KEYS+["ALL","TREE",*T.PRIOR])
    D.require(saved[D.KEYS].equals(va[D.KEYS]), "分数错位")
    n3 = next(w for name, _, w in S.full_groups(tr) if name == "N3")
    prior = {k: (weights if k.startswith("N") else base)["models"][k] for k in T.PRIOR}
    return x, tr.delivered.to_numpy(int), xv, va, n3, prior, saved


def plan(parent_id, run_id):
    source, _ = H.paths(parent_id)
    m = read(source/"manifest.json")
    return dict(stage=4, parent=parent_id, run_id=run_id, upstream_sha256=io.digest(source/"manifest.json"),
                keys=m["keys"], validation_sha256=m["validation_sha256"], versions=io.versions(),
                columns=D.FULL, rule=T.rule(), schedule=T.schedule(), train_sizes=D.SIZES,
                code_sha256={Path(p).name:io.digest(p) for p in (T.__file__, __file__)})


def run(run_id, parent_id, resume=False):
    start = perf_counter()
    out, models = H.paths(run_id)
    planned = plan(parent_id, run_id)
    jobs = planned["schedule"]
    if resume:
        D.require(not (out/"completed.json").exists() and (out/"plan.json").exists(), "只能续跑未完成的搜索")
        D.require(read(out/"plan.json") == json.loads(json.dumps(planned)), "续跑方案或源码变化")
    else:
        D.require(not out.exists() and not models.exists(), "运行编号已使用，请勿覆盖")
    x, y, xv, va, n3, prior, saved = input_state(parent_id)
    ev = M.Evaluation(va.user_id, va.delivered)
    if not resume:
        (out/"trials").mkdir(parents=True)
        (out/"scores").mkdir()
        models.mkdir(parents=True)
        io.write_report(out/"plan.json", planned)
    print("验证用户和分母", ev.counts, "可用内存 MiB", round(psutil.virtual_memory().available/2**20), flush=True)
    results = {}
    def one(job):
        name = job["name"]
        path = models / T.filename(job)
        dest = out/"trials"/(name+".json")
        data = out/"scores"/(name+".npz")
        if resume and dest.exists():
            r = read(dest)
            D.require(r["job"] == job and io.digest(data) == r["scores_sha256"] and
                      io.digest(path) == r["model_sha256"], "已有试验摘要不符")
            results[name] = r["metrics"]
            return
        t = perf_counter()
        print("拟合", name, job["params"], flush=True)
        expected, timing = T.fit(job,x,y,xv,path,n3 if job["weight"] == "N3" else None)
        scores = T.replay(path, xv)
        check = io.check_scores(expected, scores, ev.parts)
        if name in ("TREE", "ALL"):
            check["original"] = io.check_scores(saved[name].to_numpy(), scores, ev.parts)
        # 按可移植模型的实际输出定阈值，避免逻辑回归求和顺序的末位差异。
        metrics, _ = ev.validation(scores)
        results[name] = metrics
        np.savez_compressed(data, score=scores, **M.curves(ev.y, scores))
        io.write_report(dest, dict(job=job, metrics=metrics, validation_sha256=planned["validation_sha256"],
                        replay=check, model_sha256=io.digest(path), scores_sha256=io.digest(data),
                        timing=dict(**timing, trial_seconds=perf_counter()-t)))
        print(name, *(f"{k}={metrics[k]:.7f}" for k in M.METRICS[:3]),
              f"fit={timing['fit_seconds']:.2f}s peak={H.rss():.0f}MiB", flush=True)
        gc.collect()
    for job in jobs:
        one(job)
    combo = T.combination(results,jobs)
    one(combo)
    for name, p in prior.items():
        scores = H.predict(p,xv)
        io.check_scores(saved[name].to_numpy(),scores,ev.parts)
        results[name] = ev.validation(scores)[0]
    select = T.selection(results,jobs)
    original_files(H.paths(parent_id)[0])
    D.require(read(out/"plan.json") == json.loads(json.dumps(plan(parent_id,run_id))), "预设方案发生变化")
    complete = dict(plan_sha256=io.digest(out/"plan.json"), decisions=select, combination=combo,
                    counts=ev.counts, metrics=results, process_peak_mib=H.rss(), elapsed_seconds=perf_counter()-start,
                    resumed=resume, trials={p.name:io.digest(p) for p in sorted((out/"trials").glob("*.json"))})
    io.write_report(out/"completed.json", complete)
    print("完成", select, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--parent", default="negatives-20261225")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        run(args.run_id, args.parent, args.resume)
