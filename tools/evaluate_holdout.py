"""历史投递 D 的一次性留出评价。默认只复核本机存档，研发模块仍拒绝 test。"""
import argparse
from datetime import datetime, timezone
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from threadpoolctl import threadpool_limits

from . import freeze_classifiers as F, history_data as D, history_metrics as M
from . import history_v2 as H, model_io as io, tuning_models as T
from .diagnose_history import original_files, read


# 只接受本次经授权的冻结快照。不可换编号、模型子集、种子、路径或阈值再次预测。
RUN = "tuning-20261225"
ROOT = H.paths(RUN)[0]
FROZEN = ROOT / "frozen"
LOCK = "db850cb84f0c21c11bedab4f1d74af4cb884b8506dd128a4aefe9aca0f983bf0"
DEST = ROOT / "holdout"
NAMES = "B2 R ALL TREE DT00 RF00 LR01 DT02 RF02 GB10 N3".split()
MAIN = ["RF02", "TREE"]
SIZE = dict(users=675, pairs=69491)
BOOT = dict(unit="user", seed=42, repeats=2000, paired=True, interval="percentile 95%")
EXTRA = ["seen_job", "body_missing"]


def now():
    return datetime.now(timezone.utc).isoformat()


def contract():
    F.verify_hash(FROZEN / "checksums.json", LOCK)
    F.verify_hash(FROZEN / "manifest.json", read(FROZEN/"checksums.json")["manifest.json"])
    f = read(FROZEN / "manifest.json")
    F.validate_manifest(f)
    e = f["evaluation"]
    D.require(f["run_id"] == RUN and f["target"] == "delivered" and f["expected_holdout"] == SIZE
              and f["decisions"]["holdout"] == list(f["models"]) == NAMES
              and f["decisions"]["primary"] == MAIN[0] and e["primary_comparison"] == MAIN
              and e["comparisons"] == f["decisions"]["comparisons"] and len(e["comparisons"]) == 13
              and e["metrics"] == list(M.METRICS) and e["bootstrap"] == BOOT and M.REPEATS == 2000,
              "不是本轮已冻结的评价方案")
    return f


def preflight():
    f = contract()
    D.require(F.read_frozen(RUN) == f, "冻结清单变化")
    parent = H.paths(read(ROOT / "plan.json")["parent"])[0]
    original_files(parent)
    mapping = D.assignments()
    train = D.partition_keys("train", mapping)
    valid = D.partition_keys("validation", mapping)
    D.require(f["data_keys"] == dict(train=D.fingerprint(train), validation=D.fingerprint(valid)),
              "开发分区变化")
    D.require(set(train.user_id).isdisjoint(valid.user_id), "训练与验证交叉")
    return f, mapping, train, valid


def test_keys(mapping, train, valid):
    keys = pd.read_parquet(D.F.DATA / "pairs.parquet", columns=D.KEYS, filters=[("split", "=", "test")])
    keys = keys.sort_values(D.KEYS, ignore_index=True)
    D.check_keys(keys)
    ids = set(keys.user_id)
    D.require(len(keys) == SIZE["pairs"] and len(ids) == SIZE["users"]
              and ids == set(mapping.index[mapping.eq("test")])
              and ids.isdisjoint(train.user_id) and ids.isdisjoint(valid.user_id),
              "测试用户交叉或留出样本缺失")
    return keys


def predict(f, keys):
    """只接收排序后的键，给所有模型同一份特征矩阵。此处不能读取行为列。"""
    base, vectorizer = D.baseline(f["inputs"])
    D.require(f["mapping"] == {k:base[k] for k in f["mapping"]} and f["vectorizer"] == io.VECTORIZER,
              "特征映射变化")
    weighted, _ = io.load_bundle(H.ROOT / f["models"]["N3"]["file"], H.SCHEMA)
    start = perf_counter()
    x = D.raw_features(vectorizer, keys)
    D.validate_x(x)
    D.require(x.index.equals(keys.index), "特征顺序不一致")
    timing = dict(transform_seconds=perf_counter()-start, prediction_seconds={})
    scores = keys.copy()
    for k in NAMES:
        meta = f["models"][k]
        start = perf_counter()
        if meta["format"] == "bundle":
            model = (weighted if k == "N3" else base)["models"][k]
            D.require(meta["key"] == k and model["columns"] == meta["columns"], "子模型输入变化")
            s = H.predict(model, x)
        else:
            D.require(meta["columns"] == D.FULL and meta["job"]["name"] == k, "模型输入变化")
            s = T.replay(H.ROOT / meta["file"], x)
        M.check_score(s, len(keys))
        scores[k] = s
        timing["prediction_seconds"][k] = perf_counter()-start
    D.require(scores[D.KEYS].equals(keys), "预测键变化")
    return scores, x.body_missing.eq(1).to_numpy(), timing


def check_scores(scores):
    D.require(list(scores) == D.KEYS + NAMES, "未完成全部 11 列预测")
    D.check_keys(scores[D.KEYS])
    for k in NAMES:
        M.check_score(scores[k].to_numpy(), len(scores))


def labels(scores, flags, train, missing):
    keys = scores[D.KEYS]
    rows = keys.merge(flags, on=D.KEYS, how="left", validate="one_to_one", sort=False)
    D.require(len(flags) == len(rows) and rows[D.KEYS].equals(keys) and not rows.isna().any().any()
              and rows[["delivered", "browsed", "conflicting_flags"]].isin([0, 1]).all().all()
              and rows.event_rows.ge(1).all(), "行为标志有误或与预测无法一一对应")
    rows["seen_job"] = rows.jd_no.isin(train.jd_no)
    rows["body_missing"] = missing
    return rows


def save_then_attach(out, scores, train, missing):
    check_scores(scores)
    D.require(len(scores) == SIZE["pairs"] and scores.user_id.nunique() == SIZE["users"], "测试规模不符")
    path = out / "scores.parquet"
    scores.to_parquet(path, compression="zstd", index=False)
    saved = pd.read_parquet(path)
    pd.testing.assert_frame_equal(saved, scores, check_exact=True)
    io.write_report(out / "predicted.json", dict(utc=now(), sha256=io.digest(path), models=NAMES,
                    keys_sha256=D.fingerprint(scores[D.KEYS]), frozen_checksums=LOCK))
    print("11 列分数已完整写入并逐行校验，开始唯一一次关联测试行为。", flush=True)
    flags = pd.read_parquet(D.F.DATA / "pairs.parquet", columns=D.KEYS + D.AUDIT,
                            filters=[("split", "=", "test")])
    rows = labels(saved, flags, train, missing)
    rows.to_parquet(out / "audit.parquet", compression="zstd", index=False)
    pd.testing.assert_frame_equal(pd.read_parquet(out / "audit.parquet"), rows, check_exact=True)
    return rows


def diagnose(rows, scores, metrics, users):
    y = rows.delivered.to_numpy(int)
    pos, b, u = D.kinds(rows)
    masks = {"repeated": rows.event_rows.gt(1).to_numpy(),
             **{k: rows[k].to_numpy(bool) for k in ["conflicting_flags", *EXTRA]}}
    masks.update({"not_" + k: ~v for k, v in list(masks.items())})
    masks.update(P_B=pos | b, P_U=pos | u)
    slices = {}
    for name, mask in masks.items():
        z = y[mask]
        n = int(z.sum())
        part = dict(pairs=len(z), positives=n, negatives=len(z)-n, users=rows.user_id[mask].nunique())
        for k in MAIN:
            s = scores[k].to_numpy()[mask]
            cut = metrics[k]["classification"]["threshold"]
            c = M.classify(z, s, cut)
            part[k] = dict(auc=roc_auc_score(z, s) if 0 < n < len(z) else None,
                           fp=c["fp"], fn=c["fn"], fpr=c["fp"]/(len(z)-n) if len(z)>n else None,
                           fnr=c["fn"]/n if n else None)
        slices[name] = part
    for k in MAIN:
        mix = (b.sum()*slices["P_B"][k]["auc"] + u.sum()*slices["P_U"][k]["auc"])/(b.sum()+u.sum())
        np.testing.assert_allclose(mix, metrics[k]["auc"], rtol=0, atol=1e-12)
    gains = {}
    for col, name in enumerate(["ndcg10", "recall10"]):
        diff = users[MAIN[0]][0][:, col] - users[MAIN[1]][0][:, col]
        gains[name] = dict(wins=int((diff>1e-10).sum()), losses=int((diff< -1e-10).sum()),
                           ties=int((np.abs(diff)<=1e-10).sum()))
    return dict(P=int(pos.sum()), B=int(b.sum()), U=int(u.sum()), slices=slices, user_changes=gains)


def measure(f, scores, rows, out=None, verify=False):
    check_scores(scores)
    D.require(rows[D.KEYS].equals(scores[D.KEYS]) and list(rows) == D.KEYS + D.AUDIT + EXTRA,
              "评测键或审计列变化")
    ev = M.Evaluation(rows.user_id, rows.delivered)
    draws = M.user_draws(ev.counts["users"])
    metrics, users, samples = {}, {}, {}
    for k in NAMES:
        s = scores[k].to_numpy()
        metrics[k], users[k] = ev.measure(s, threshold=f["models"][k]["threshold"])
        curve = M.curves(ev.y, s)
        np.testing.assert_allclose([np.trapezoid(curve["tpr"], curve["fpr"]),
                                    -np.diff(curve["recall"]) @ curve["precision"][:-1]],
                                   [metrics[k]["auc"], metrics[k]["ap"]], rtol=0, atol=1e-12)
        samples[k] = M.bootstrap(ev, s, metrics[k], users[k], draws)
        D.require(np.isfinite(samples[k]).all(), "存在无效的用户重抽")
        if out is not None:
            arrays(out / "curves" / (k + ".npz"), curve, verify)
    if out is not None:
        arrays(out / "bootstrap.npz", samples, verify)
    pairs = {a+"_vs_"+b: M.comparison(metrics, samples, [(a,b)]) for a,b in f["evaluation"]["comparisons"]}
    return dict(counts=ev.counts, metrics=metrics, comparisons=pairs,
                diagnostics=diagnose(rows, scores, metrics, users))


def arrays(path, values, verify):
    if not verify:
        np.savez_compressed(path, **values)
    else:
        with np.load(path, allow_pickle=False) as saved:
            D.require(set(saved.files) == set(values), "数组字段变化")
            for k, v in values.items():
                np.testing.assert_array_equal(saved[k], v)


def rehearse():
    f, _, train, valid = preflight()
    scores, missing, _ = predict(f, valid)
    expected = pd.read_parquet(FROZEN / "validation_scores.parquet", columns=D.KEYS+NAMES)
    pd.testing.assert_frame_equal(scores, expected, check_exact=True)
    rows = labels(scores, D.attach("validation", valid), train, missing)
    D.require(D.fingerprint(rows[D.KEYS+["delivered"]]) == f["validation_sha256"], "验证标签变化")
    result = measure(f, scores, rows)
    ci = read(FROZEN / "validation_pairs.json")
    D.require(result["metrics"] == f["validation"] and result["counts"] == read(ROOT/"completed.json")["counts"]
              and all(ci[k] == v for k,v in result["comparisons"].items()), "验证回放不符")
    print("验证演练通过。11 列连续分数、定阈指标、13 组配对区间均与冻结存档一致。")


def checksums(out):
    return {p.relative_to(out).as_posix(): io.digest(p) for p in sorted(out.rglob("*")) if p.is_file()}


def evaluate_once():
    D.require(not DEST.exists(), "留出评价已启动或完成，禁止再次预测，请用 --verify")
    start = perf_counter()
    f, mapping, train, valid = preflight()
    source = io.digest(__file__)
    DEST.mkdir(exist_ok=False)
    (DEST/"curves").mkdir()
    io.write_report(DEST/"started.json", dict(utc=now(), source=source, run_id=RUN, frozen_checksums=LOCK,
                    evaluation=f["evaluation"], models=NAMES, data_keys=f["data_keys"], expected=SIZE))
    keys = test_keys(mapping, train, valid)
    print("测试用户划分互斥，69,491 对键唯一。开始静态特征转换与冻结预测。", flush=True)
    scores, missing, timing = predict(f, keys)
    rows = save_then_attach(DEST, scores, train, missing)
    result = measure(f, scores, rows, DEST)
    io.write_report(DEST/"metrics.json", result)
    D.require(f == preflight()[0] and io.digest(__file__) == source, "评价期间冻结来源发生变化")
    F.verify_hash(DEST/"scores.parquet", read(DEST/"predicted.json")["sha256"])
    timing.update(total_seconds=perf_counter()-start, process_peak_mib=H.rss())
    done = dict(independent_test="completed", utc=now(), run_id=RUN, frozen_checksums=LOCK,
                test_keys=D.fingerprint(keys), test_labels=D.fingerprint(rows[D.KEYS+["delivered"]]),
                timing=timing, files=checksums(DEST), refit=False, reselected=False, thresholds_locked=True)
    io.write_report(DEST/"completed.json", done)
    print("一次性留出评价完成", result["counts"], result["comparisons"]["RF02_vs_TREE"], timing)


def archive():
    """复核链仅使用冻结档和本次预测存档，不再接触测试原表或加载模型。"""
    f = contract()
    for file, h in read(FROZEN/"checksums.json").items():
        F.verify_hash(FROZEN/file, h)
    done = read(DEST/"completed.json")
    start = read(DEST/"started.json")
    pred = read(DEST/"predicted.json")
    files = {"started.json", "predicted.json", "scores.parquet", "audit.parquet", "metrics.json",
             "bootstrap.npz", *("curves/"+k+".npz" for k in NAMES)}
    D.require(done["independent_test"] == "completed" and start["source"] == io.digest(__file__)
              and done["frozen_checksums"] == start["frozen_checksums"] == pred["frozen_checksums"] == LOCK
              and start["evaluation"] == f["evaluation"] and start["models"] == pred["models"] == NAMES
              and set(done["files"]) == files and done["files"]["scores.parquet"] == pred["sha256"]
              and done["test_keys"] == pred["keys_sha256"] and done["thresholds_locked"]
              and not done["refit"] and not done["reselected"], "留出存档不完整或来源变化")
    for file, h in done["files"].items():
        F.verify_hash(DEST/file, h)
    return f, done, read(DEST/"metrics.json")


def verify():
    f, done, result = archive()
    scores = pd.read_parquet(DEST/"scores.parquet")
    rows = pd.read_parquet(DEST/"audit.parquet")
    D.require(len(scores) == SIZE["pairs"] and scores.user_id.nunique() == SIZE["users"]
              and D.fingerprint(scores[D.KEYS]) == done["test_keys"]
              and D.fingerprint(rows[D.KEYS+["delivered"]]) == done["test_labels"], "测试键或标签不符")
    F.same(measure(f, scores, rows, DEST, verify=True), result, "存档重算不符")
    print("仅用存档复核通过。逐列曲线、混淆矩阵、用户重抽、配对区间和误差分层一致。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--rehearse", action="store_true")
    modes.add_argument("--evaluate-once", action="store_true")
    modes.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        if args.rehearse:
            rehearse()
        elif args.evaluate_once:
            evaluate_once()
        else:
            verify()
