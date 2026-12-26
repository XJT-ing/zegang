"""Step 3a. Recover integer path counts from the frozen, flat RF02 forest."""
import argparse
from hashlib import sha256
import io
import json
from time import perf_counter

import numpy as np
from sklearn.ensemble._forest import _generate_sample_indices

from . import history_data as D, history_v2 as H, verify_rf02_inputs as V
from .model_io import digest

OUT, read, require = V.DEST, V.read, D.require
N, TREES, NODES = 330649, 160, 203864
PROBES = [0, 79, 159]
NODE_FILE = OUT / "node_counts.npz"


def payload(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False,
                       default=lambda v: v.item()) + "\n").encode("utf-8")


def archive(**values):
    buf = io.BytesIO()
    np.savez_compressed(buf, **values)
    return buf.getvalue()


def save(path, data, verify=False):
    """A completed file can be checked again but never overwritten."""
    if not isinstance(data, bytes):
        data = payload(data)
    if not verify and not path.exists():
        with path.open("xb") as f:
            f.write(data)
    require(path.read_bytes() == data, f"文件与复算不符，请保留并排查 {path}")


def inputs():
    old = read(OUT / "manifest.json")
    V.F.verify_hash(V.PLAN, old["plan_sha256"])
    V.F.verify_hash(V.FROZEN / "manifest.json", old["frozen_sha256"])
    frozen = V.F.read_frozen(V.RUN)
    meta = frozen["models"]["RF02"]
    job = meta["job"]
    require(frozen["versions"]["scikit-learn"] == "1.8.0" and frozen["decisions"]["primary"] == "RF02"
            and job["params"] == dict(random_state=42, n_jobs=2, n_estimators=160, min_samples_leaf=50,
                                      max_features="sqrt", max_depth=12, criterion="gini", bootstrap=True)
            and job["weight"] == "N0" and all(frozen["weights"]["N0"][k]["weight"] == 1 for k in "PBU")
            and meta["columns"] == D.FULL and meta["sha256"] == old["models"]["RF02"], "RF02 配置变化")
    train, scores = V.aligned(frozen)
    with np.load(V.ROOT / meta["file"], allow_pickle=False) as z:
        forest = dict(z)
    require(forest["starts"].shape == (TREES+1,) and forest["starts"][0] == 0
            and np.all(np.diff(forest["starts"]) > 0) and forest["starts"][-1] == NODES
            and forest["probability"].shape == (NODES, 2), "森林结构变化")
    return frozen, forest, train, scores


def tree_seeds():
    rng = np.random.RandomState(42)
    return np.array([rng.randint(np.iinfo(np.int32).max) for _ in range(TREES)], dtype=np.int32)


def local(tree, t):
    start, end = tree["starts"][t:t+2]
    sl = slice(start, end)
    left, right = (tree[k][sl] for k in ("children_left", "children_right"))
    branch = left >= 0
    children = np.r_[left[branch], right[branch]]
    require(np.all((left[~branch] == -1) & (right[~branch] == -1)) and
            np.array_equal(np.sort(children), np.arange(start+1, end))
            and np.all(np.minimum(left, right)[branch] > np.arange(start, end)[branch]),
            "非树结构、越界或节点偏移错误")
    col, cut = tree["feature"][sl], tree["threshold"][sl]
    require(np.isfinite(cut).all() and ((col[branch] >= 0) & (col[branch] < len(D.FULL))).all(),
            "分裂列或阈值有误")
    return np.where(branch, left-start, -1), np.where(branch, right-start, -1), col, cut


def restore_one(tree, t, seed, x, y):
    left, right, col, cut = local(tree, t)
    # sklearn 1.8.0 creates one int32 draw per sample, then weights distinct rows by multiplicity.
    draws = _generate_sample_indices(int(seed), len(x), len(x))
    freq = np.bincount(draws, minlength=len(x))
    rows = np.flatnonzero(freq)
    node = np.zeros(len(rows), dtype=np.int32)
    counts = np.zeros((len(left), 2), dtype=np.int64)
    for depth in range(13):
        # Weighted bincount sums integers smaller than 2**53 without rounding.
        counts += np.bincount(2*node+y[rows], weights=freq[rows],
                              minlength=counts.size).astype(np.int64).reshape(-1, 2)
        active = left[node] >= 0
        if not active.any():
            break
        node, rows = node[active], rows[active]
        go_left = x[rows, col[node]] <= cut[node]
        node = np.where(go_left, left[node], right[node])
    else:
        raise ValueError("深度超过 12")
    require(counts[0, 1] == y[draws].sum(), "根投递数不符")
    return counts


def check_one(tree, t, counts):
    a, b = tree["starts"][t:t+2]
    left, right, _, _ = local(tree, t)
    inner = left >= 0
    total = counts.sum(axis=1)
    require(total[0] == N and np.all(total > 0) and np.all(counts >= 0), "节点计数非法")
    for values in (total, counts):
        np.testing.assert_array_equal(values[inner], values[left[inner]]+values[right[inner]])
    error = np.abs(counts/total[:, None] - tree["probability"][a:b]).max(axis=0)
    require(np.all(error <= 1e-12), f"第 {t+1} 棵比例不符 {error}")
    return dict(tree=t+1, nodes=int(b-a), root=int(total[0]), positive=int(counts[0, 1]),
                branches=int(inner.sum()), class_max_errors=error.tolist())


def summarize(tree, counts, seeds):
    np.testing.assert_array_equal(seeds, tree_seeds())
    require(counts.shape == (NODES, 2) and counts.dtype == np.int64, "节点矩阵不符")
    details = [check_one(tree, t, counts[a:b]) for t, (a, b) in
               enumerate(zip(tree["starts"][:-1], tree["starts"][1:]))]
    base = float(tree["probability"][tree["starts"][:-1], 1].mean())
    require(abs(base-counts[tree["starts"][:-1], 1].mean()/N) < 1e-12, "基准值不符")
    return dict(trees=TREES, nodes=NODES, root_weight=N, parent_checks=sum(v["branches"] for v in details),
                probes=[details[t] for t in PROBES], max_abs_error=max(max(v["class_max_errors"]) for v in details),
                class_order=[0, 1], base=base, rf_sha256=read(OUT/"manifest.json")["models"]["RF02"],
                seeds_sha256=sha256(seeds.tobytes()).hexdigest(), per_tree=details)


def checked_counts(tree):
    report = read(OUT/"node_checks.json")
    V.F.verify_hash(NODE_FILE, report["counts_sha256"])
    with np.load(NODE_FILE, allow_pickle=False) as z:
        counts, seeds = z["counts"], z["seeds"]
    require(summarize(tree, counts, seeds) == report["checks"], "节点归档复核不符")
    return counts


def run(verify):
    start = perf_counter()
    _, tree, train, _ = inputs()
    if verify:
        checked_counts(tree)
        print("归档的 160 棵树、203864 个节点正负数、基准分与比例通过。")
        return
    x = np.ascontiguousarray(D.cached("train", train).to_numpy(), dtype=np.float32)
    y = D.attach("train", train).delivered.to_numpy(dtype=np.int32)
    seeds = tree_seeds()
    counts = np.zeros((NODES, 2), dtype=np.int64)
    for i, t in enumerate(PROBES+[j for j in range(TREES) if j not in PROBES], 1):
        a, b = tree["starts"][t:t+2]
        counts[a:b] = restore_one(tree, t, seeds[t], x, y)
        record = check_one(tree, t, counts[a:b])
        if i <= 3 or i % 40 == 0:
            print(f"{i}/{TREES}", record, flush=True)
    checks = summarize(tree, counts, seeds)
    save(NODE_FILE, archive(counts=counts, seeds=seeds))
    log = OUT/"node_checks.json"
    if not log.exists():
        save(log, dict(checks=checks, counts_sha256=digest(NODE_FILE), seconds=perf_counter()-start,
                       peak_mib=H.rss(), method="sklearn 1.8.0 randint, seed 42, N0, train keys, <=, float32 X"))
    checked_counts(tree)
    print("全部节点通过", checks["max_abs_error"], "基准", checks["base"], "秒", perf_counter()-start)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--write", action="store_true")
    choice.add_argument("--verify", action="store_true")
    run(parser.parse_args().verify)
