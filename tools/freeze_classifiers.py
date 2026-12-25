"""仅在验证集上回放和冻结阶段四。没有加载独立测试行为的路径。"""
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
from . import model_io as io, tuning_models as T, tune_classifiers as search
from .diagnose_history import original_files, read


def path_id(p):
    return p.relative_to(H.ROOT).as_posix()


def same(a, b, msg):
    D.require(json.loads(json.dumps(a, default=lambda x: x.item())) == b, msg)


def verify_hash(path, expected):
    D.require(path.is_file() and io.digest(path) == expected, f"文件摘要不符 {path.name}")


def catalog(run_id):
    out, models = H.paths(run_id)
    completed = read(out / "completed.json")
    verify_hash(out / "plan.json", completed["plan_sha256"])
    plan = read(out / "plan.json")
    same(search.plan(plan["parent"], run_id), plan, "上游或预设计划变化")
    parent, upstream = H.paths(plan["parent"])
    origin = original_files(parent)
    old = read(parent / "inputs.json")
    scores = completed["metrics"]
    jobs = plan["schedule"]
    D.require(len(jobs) == 31 and len(completed["trials"]) == 32, "预算未完成")
    D.require(T.combination(scores, jobs) == completed["combination"], "组合实验参数有误")
    D.require(T.selection(scores, jobs) == completed["decisions"], "选模复算不一致")
    trials = {}
    for job in [*jobs, completed["combination"]]:
        k = job["name"]
        trfile = out/"trials"/(k+".json")
        verify_hash(trfile, completed["trials"][trfile.name])
        tr = read(trfile)
        D.require(tr["job"] == job and tr["metrics"] == scores[k] and
                  tr["validation_sha256"] == plan["validation_sha256"], "配置、成绩或标签不符")
        D.require(tr["replay"]["max_error"] <= 1e-6 and tr["replay"]["top10_changed"] == 0, "回放失败")
        verify_hash(out/"scores"/(k+".npz"), tr["scores_sha256"])
        verify_hash(models/T.filename(job), tr["model_sha256"])
        trials[k] = tr
    D.require(set(scores) == set(trials) | set(T.PRIOR), "额外或缺少模型")
    refs = read(parent/"metrics.json")["validation"]
    for k in ("TREE", "ALL", *T.PRIOR):
        D.require(scores[k] == refs[k], f"历史成绩不符 {k}")
    paths = [Path(p) for p in (__file__,search.__file__,T.__file__,M.__file__,S.__file__,
                                D.__file__,H.__file__,io.__file__)]
    paths += [H.ROOT/"tools"/(k+".py") for k in ("eda_evaluate","eda_features","diagnose_history","baseline_replay")]
    inputs = {**{path_id(p):io.digest(p) for p in paths},
              **{k:v for k,v in old.items() if k.startswith(("Dataset/processed/","Dataset/features/","models/"))},
              path_id(out/"completed.json"):io.digest(out/"completed.json"),
              path_id(out/"plan.json"):completed["plan_sha256"],
              path_id(parent/"manifest.json"):plan["upstream_sha256"],
              path_id(upstream/"negatives.json.gz"):origin["files"][path_id(upstream/"negatives.json.gz")]}
    return out, models, parent, upstream, plan, completed, trials, inputs


def replay(run_id):
    out, models, parent, upstream, plan, done, trials, hashes = catalog(run_id)
    base, vectorizer = D.baseline(read(parent/"inputs.json"))
    weighted, _ = io.load_bundle(upstream/"negatives.json.gz",H.SCHEMA)
    keys = D.partition_keys("validation",D.assignments())
    D.require(D.fingerprint(keys) == plan["keys"]["validation"], "验证键变化")
    # 模拟未来留出流程：先从原始静态字段转换并预测所有配置，再统一关联标签。
    x = D.raw_features(vectorizer,keys)
    np.testing.assert_allclose(x.to_numpy(),D.cached("validation",keys).to_numpy(),rtol=0,atol=1e-6)
    del vectorizer
    gc.collect()
    print("原始字段转换核对通过。开始回放 32 次训练和 5 组历史对照。", flush=True)
    paths, descriptors = {}, {}
    for k, tr in trials.items():
        job = tr["job"]
        path = models/T.filename(job)
        paths[k] = lambda p=path: T.replay(p, x)
        descriptors[k] = dict(file=path_id(path), sha256=tr["model_sha256"], job=job,
                              columns=D.FULL, format="numeric-trees" if path.suffix==".npz" else "numeric-json")
    for k in T.PRIOR:
        negative = k.startswith("N")
        path = upstream/"negatives.json.gz" if negative else D.BUNDLE
        params = (weighted if negative else base)["models"][k]
        paths[k] = lambda p=params: H.predict(p, x)
        descriptors[k] = dict(file=path_id(path), sha256=hashes[path_id(path)], format="bundle", key=k,
                              columns=params["columns"], job=dict(name=k, family="GB" if negative else "LR",
                              params=S.PARAMS if negative else T.BASE["LR"], weight=k if negative else "N0"))
    locked = {k:(fn,done["metrics"][k]["classification"]["threshold"]) for k,fn in paths.items()}
    rows, scores, remeasured = M.locked_replay(keys, locked, lambda: D.attach("validation",keys))
    D.require(D.fingerprint(rows[D.KEYS+["delivered"]]) == plan["validation_sha256"], "验证行或标签变化")
    ev = M.Evaluation(rows.user_id,rows.delivered)
    D.require(ev.counts == done["counts"] and remeasured == done["metrics"], "定阈回放计分变化")
    prior_scores = pd.read_parquet(parent/"validation_scores.parquet",columns=D.KEYS+list(T.PRIOR))
    D.require(keys.equals(prior_scores[D.KEYS]), "上轮分数键变化")
    for k, s in scores.items():
        cut = locked[k][1]
        D.require(M.best_cut(ev.y,s) == cut, "阈值不符合预定规则")
        if k in trials:
            with np.load(out/"scores"/(k+".npz"),allow_pickle=False) as z:
                for name, values in M.curves(ev.y,s).items():
                    np.testing.assert_array_equal(z[name],values)
                ref = z["score"]
        else:
            ref = prior_scores[k].to_numpy()
        descriptors[k].update(threshold=cut, validation_replay=io.check_scores(ref,s,ev.parts))
        np.testing.assert_array_equal(ref>=cut,s>=cut)
    print("验证集 37 组分数、曲线、行顺序、阈值及分类回放通过。",flush=True)
    decisions = done["decisions"]
    official = decisions["holdout"]
    validation_pairs = list(decisions["comparisons"])
    for pair in [[T.COMBO, decisions["winners"]["GB"]], ["N1","TREE"], ["N2","TREE"]]:
        if pair not in validation_pairs:
            validation_pairs.append(pair)
    draws = M.user_draws(len(ev.parts))
    samples = {}
    for k in dict.fromkeys(k for pair in validation_pairs for k in pair):
        metric, users = ev.measure(scores[k],threshold=locked[k][1])
        samples[k] = M.bootstrap(ev,scores[k],metric,users,draws)
    cis = {a+"_vs_"+b: M.comparison(remeasured,samples,[(a,b)]) for a,b in validation_pairs}
    training = read(parent/"training.json")
    freeze = dict(schema="history-v2-stage4", stage=4, run_id=run_id, frozen=True,
                  independent_test="pending", test_access=False, target="delivered", data_keys=plan["keys"],
                  validation_sha256=plan["validation_sha256"], partitions=plan["train_sizes"],
                  expected_holdout=dict(users=675, pairs=69491), seeds=dict(model=42, sampler=42, bootstrap=42),
                  inputs=hashes, versions=dict(**io.versions(),psutil=psutil.__version__),
                  columns=D.FULL, vectorizer=io.VECTORIZER, mapping={k:base[k] for k in
                  ("degree","years","pay","title","body_chars","missing")},
                  rule=plan["rule"], decisions=decisions, thresholds_locked=True,
                  weights={k:{v:training[k][v] for v in ("P","B","U","mean_weight","rows","users")}
                           for k in ("N0","N1","N2","N3")},
                  models={k:descriptors[k] for k in official}, validation={k:remeasured[k] for k in official},
                  evaluation=dict(classification="score >= validation threshold, no retuning",
                    metrics=list(M.METRICS), curves="all ROC and PR points; AP as recall-step weighted precision",
                    user_auc="user mean if both classes; ties half credit",
                    ranking="top 10; average tied gains, users with >=1 delivery, no candidate filters",
                    primary_comparison=None if decisions["primary"]=="TREE" else [decisions["primary"],"TREE"],
                    comparisons=decisions["comparisons"], bootstrap=plan["rule"]["bootstrap"]))
    scores_frame = pd.concat([rows[D.KEYS+["delivered"]],pd.DataFrame(scores)],axis=1)
    return out, freeze, cis, samples, scores_frame, descriptors


def validate_manifest(freeze):
    D.require(freeze["schema"]=="history-v2-stage4" and freeze["frozen"] is True
              and freeze["thresholds_locked"] is True and freeze["independent_test"]=="pending"
              and freeze["test_access"] is False, "冻结清单状态不正确")
    D.require(freeze["columns"]==D.FULL and len(freeze["columns"])==35, "特征不符")
    D.require(set(freeze["decisions"]["holdout"])==set(freeze["models"])==set(freeze["validation"]),
              "冻结对象不一致")
    D.require(freeze["decisions"]["primary"] in freeze["models"], "缺少主模型")
    for a,b in freeze["evaluation"]["comparisons"]:
        D.require(a in freeze["models"] and b in freeze["models"] and a!=b, "比较项错误")
    for name, meta in freeze["models"].items():
        D.require(meta["validation_replay"]["max_error"]<=1e-6 and
                  meta["validation_replay"]["top10_changed"]==0 and
                  meta["threshold"]==freeze["validation"][name]["classification"]["threshold"],
                  "缺少回放或阈值校验")


def read_frozen(run_id):
    out,_ = H.paths(run_id)
    folder = out/"frozen"
    checks = read(folder/"checksums.json")
    D.require(set(checks)=={"manifest.json","validation_pairs.json","replay.json","validation_scores.parquet",
                           "bootstrap.npz"}, "缺少冻结校验项")
    for file, sha in checks.items():
        verify_hash(folder/file,sha)
    freeze = read(folder/"manifest.json")
    validate_manifest(freeze)
    D.require(run_id==freeze["run_id"] and freeze["versions"]==dict(**io.versions(),psutil=psutil.__version__),
              "运行编号或环境变化")
    for file,sha in freeze["inputs"].items():
        verify_hash(H.ROOT/file,sha)
    for spec in freeze["models"].values():
        verify_hash(H.ROOT/spec["file"],spec["sha256"])
    return freeze


def run(run_id, verify):
    start = perf_counter()
    out,_ = H.paths(run_id)
    folder = out/"frozen"
    if verify:
        read_frozen(run_id)
    else:
        D.require(not folder.exists(), "已有冻结记录，使用 --verify")
    _, freeze, cis, samples, frame, desc = replay(run_id)
    validate_manifest(freeze)
    if verify:
        same(freeze,read_frozen(run_id),"冻结记录与复算不一致")
        same(cis,read(folder/"validation_pairs.json"),"配对区间不一致")
        same(desc,read(folder/"replay.json"),"回放摘要有变化")
        pd.testing.assert_frame_equal(pd.read_parquet(folder/"validation_scores.parquet"),frame,check_exact=True)
        with np.load(folder/"bootstrap.npz",allow_pickle=False) as z:
            for k,values in samples.items():
                np.testing.assert_array_equal(z[k],values)
    else:
        folder.mkdir(exist_ok=False)
        io.write_report(folder/"manifest.json",freeze)
        io.write_report(folder/"validation_pairs.json",cis)
        io.write_report(folder/"replay.json",desc)
        frame.to_parquet(folder/"validation_scores.parquet",index=False,compression="zstd")
        np.savez_compressed(folder/"bootstrap.npz",**samples)
        io.write_report(folder/"checksums.json",{p.name:io.digest(p) for p in folder.iterdir() if p.is_file()})
        read_frozen(run_id)
    print("冻结复核通过", freeze["decisions"],"耗时",round(perf_counter()-start,2),"进程峰值 MiB",H.rss())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id",required=True)
    parser.add_argument("--verify",action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        run(args.run_id,args.verify)
