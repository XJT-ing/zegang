"""Step 3b. Check the frozen cases before the 512-row compatibility trial."""
import argparse
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd

from . import rf02_kernel as K, tuning_models as T
from .rf02_nodes import (D, H, V, OUT, TREES, NODE_FILE, archive, checked_counts, digest, inputs,
                         local, read, require, save)

PILOT = OUT/"pilot.npz"
LOG = OUT/"pilot_checks.json"
NAMES = ("TP", "FP", "TN", "FN", "higher", "delivered")


def assemble(tree, counts):
    blocks = []
    for t, (a, b) in enumerate(zip(tree["starts"][:-1], tree["starts"][1:])):
        blocks.append((*local(tree, t), tree["probability"][a:b, 1], counts[a:b].sum(axis=1)))
    model = K.dense(blocks)
    require(len(model[0]) == TREES and model[-1] == 12, "装载的森林深度或树数错误")
    return model


def fixed(scores, x, frozen):
    V.tree_check(frozen, scores)
    original = read(V.TREE/"summary.json")
    positions = read(V.TREE/"manifest.json")["positions"]
    require(tuple(positions) == NAMES and len(set(positions.values())) == 6, "固定案例顺序或数量错误")
    old = pd.read_parquet(V.PARENT/"validation_scores.parquet", columns=D.KEYS)
    for key, i in positions.items():
        ref = (original["examples"][key]["example"] if key in NAMES[:4] else original["ranking"][key])
        require(old.iloc[[i]].equals(scores[D.KEYS].iloc[[i]]) and ref["score"] == scores.TREE.iloc[i]
                and ref["label"] == scores.delivered.iloc[i], "案例人岗键、标签或分数不符")
        np.testing.assert_array_equal(ref["x"], x.iloc[i].to_numpy())
    a, b = positions["higher"], positions["delivered"]
    require(scores.user_id.iloc[a] == scores.user_id.iloc[b] and scores.jd_no.iloc[a] != scores.jd_no.iloc[b]
            and not scores.delivered.iloc[a] and scores.delivered.iloc[b], "错排配对不符")
    return positions


def score_errors(terms, expected, base):
    require(terms.shape == (len(expected), 36) and np.isfinite(terms).all(), "贡献矩阵错误")
    b = float(np.abs(terms[:, -1]-base).max())
    err = float(np.abs(terms[:, :-1].sum(axis=1)+base-expected).max())
    require(b <= 1e-12 and err <= 1e-6, f"基准或分数重构失败 {b}, {err}")
    return dict(rows=len(expected), base_max_abs_error=b, sum_max_abs_error=err)


def direct(forest, x, score):
    replay = T.tree_score(forest, x)
    err = float(np.abs(replay-score).max())
    require(err <= 1e-12, f"冻结分数回放偏差 {err}")
    return err


def context():
    frozen, tree, train, scores = inputs()
    counts = checked_counts(tree)
    x = D.cached("validation", scores[D.KEYS])
    pos = fixed(scores, x, frozen)
    base = read(OUT/"node_checks.json")["checks"]["base"]
    details = {}
    for k in ["RF02", "TREE"]:
        cut = frozen["models"][k]["threshold"]
        equals = int((scores[k] == cut).sum())
        require(equals == 1 and scores[k].dtype == "float64", "阈值并列数或精度变化")
        details[k] = dict(cut=cut, equals=equals, rule=">=")
    identity = dict(validation_keys=frozen["data_keys"]["validation"], labels=frozen["validation_sha256"],
                    rf02=frozen["models"]["RF02"]["sha256"], counts=digest(NODE_FILE),
                    columns=D.FULL, base=base, thresholds=details, positions=pos,
                    method="exact tree_path_dependent; <=; float32 inputs; class 1, identity, 1/160",
                    shap="0.50.0", wheel_sha256=K.WHEEL_SHA, extension_sha256=K.PYD_SHA,
                    kernel_sha256=digest(Path(K.__file__)))
    return identity, frozen, tree, counts, train, scores, x


def samples(identity, size):
    return dict(six=np.array(list(identity["positions"].values()), dtype=np.int64),
                trial=np.linspace(0, size-1, 512, dtype=np.int64))


def verify_pilot(identity, forest, scores, x):
    log = read(LOG)
    V.F.verify_hash(PILOT, log["sha256"])
    require(log["identity"] == identity and log["passed"] and log["toy"]["max_abs_error"] <= 1e-12,
            "试算版本或小树测试不符")
    with np.load(PILOT, allow_pickle=False) as z:
        for key, ix in samples(identity, len(x)).items():
            np.testing.assert_array_equal(z[key+"_positions"], ix)
            score = scores.RF02.to_numpy()[ix]
            check = score_errors(z[key], score, identity["base"])
            check["direct_max_abs_error"] = direct(forest, x.iloc[ix], score)
            require(check == log["checks"][key], "试算复核不符")
    return log


def run(verify):
    start = perf_counter()
    identity, _, tree, counts, _, scores, x = context()
    if verify:
        print(verify_pilot(identity, tree, scores, x)["checks"])
        return
    toy = K.toy()
    model = assemble(tree, counts)
    results, data, timings = {}, {}, {}
    for key, ix in samples(identity, len(x)).items():
        part, expected = x.iloc[ix], scores.RF02.to_numpy()[ix]
        replay = direct(tree, part, expected)
        clock = perf_counter()
        terms = K.explain(model, part.to_numpy())
        timings[key] = perf_counter()-clock
        check = score_errors(terms, expected, identity["base"])
        check["direct_max_abs_error"] = replay
        results[key] = check
        data[key], data[key+"_positions"] = terms, ix
        print(key, check, "SHAP 秒", timings[key], flush=True)
    save(PILOT, archive(**data))
    if not LOG.exists():
        save(LOG, dict(identity=identity, toy=toy, checks=results, sha256=digest(PILOT), passed=True,
                       shap_seconds=timings, serial_estimate_seconds=timings["trial"]*len(x)/512,
                       seconds=perf_counter()-start, peak_mib=H.rss(), sampling="linspace(0,n-1,512,dtype=int64)"))
    log = verify_pilot(identity, tree, scores, x)
    print("第三步通过。峰值 MiB", log["peak_mib"], "单进程全量预计秒", log["serial_estimate_seconds"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    run(parser.parse_args().verify)
