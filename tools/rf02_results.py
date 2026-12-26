"""RF02 steps 4-7. All analyses reuse the checked matrix. No model fitting or test access."""
import argparse
from io import BytesIO

import numpy as np
import pandas as pd
from PIL import Image

from . import rf02_paths, shap_analysis as A
from .report_shap import TITLE
from .rf02_nodes import D, OUT, V, digest, read, require, save


def csv(rows):
    return pd.DataFrame(rows).to_csv(index=False, lineterminator="\n").encode("utf-8-sig")


def prior(step):
    p = OUT/("path_checks.json" if step == 4 else f"step{step-1}_checks.json")
    if step != 4:
        log = read(p)
        require(log["passed"] and log["step"] == step-1, "上一步未通过")
        for name, h in log["files"].items():
            V.F.verify_hash(OUT/name, h)
    return digest(p)


def finish(step, tables, figures, checks, verify):
    previous = prior(step)
    if not verify:
        (OUT/"figures").mkdir(exist_ok=True)
    paths = {}
    for name, content in tables.items():
        save(OUT/name, content, verify)
        paths[name] = digest(OUT/name)
    for name, render in figures.items():
        file = OUT/"figures"/(name+".png")
        if not verify:
            save(file, render())
        with Image.open(BytesIO(file.read_bytes())) as im:
            require(im.format == "PNG" and im.width >= 1400 and im.height >= 800, "图表格式或分辨率不符")
            im.verify()
        paths["figures/"+file.name] = digest(file)
    save(OUT/f"step{step}_checks.json", dict(step=step, passed=True, previous_sha256=previous,
                                         checks=checks, files=paths), verify)
    print(f"步骤 {step} 通过，{len(tables)} 份数据、{len(figures)} 幅图。", flush=True)


def importance(values, scores):
    require(values.shape == (len(scores), len(D.FULL)) and len(set(D.FULL)) == 35, "特征列异常")
    uid = pd.factorize(scores.user_id, sort=False)[0]
    grouped = A.group_values(values)
    features = A.importance(values, uid, D.FULL)
    groups = A.importance(grouped, uid, list(A.GROUPS))
    # Check against an independent NumPy reduction over the contiguous user blocks.
    edges = np.r_[0, np.flatnonzero(np.diff(uid))+1, len(uid)]
    require(len(edges) == 675, "用户分段异常")
    for arr, stats in ((values, features), (grouped, groups)):
        users = np.split(arr, edges[1:-1])
        vectors = dict(pair=np.abs(arr).mean(axis=0),
                       user=np.mean([np.abs(u).mean(axis=0) for u in users], axis=0),
                       within=np.mean([np.abs(u-u.mean(axis=0)).mean(axis=0) for u in users], axis=0))
        for key, vec in vectors.items():
            np.testing.assert_allclose([v[key] for v in stats.values()], vec, rtol=0, atol=1e-12)
    total = sum(g["pair"] for g in groups.values())
    for g in groups.values():
        g["share"] = g["pair"]/total
    np.testing.assert_allclose(sum(g["share"] for g in groups.values()), 1., atol=1e-12, rtol=0)
    return features, groups


def ordered(stats):
    return sorted(stats, key=lambda k: -stats[k]["pair"])


def global_step(data, verify):
    from . import rf02_figures as plots
    _, _, tree, _, scores, _, matrix = data
    features, groups = importance(matrix, scores)
    frequencies = np.bincount(tree["feature"][tree["feature"] >= 0], minlength=len(D.FULL))
    require(int(frequencies.sum()) == 101852 and np.all(matrix[:, frequencies == 0] == 0), "无分裂列存在贡献")
    feature_group = {key: group for group, keys in A.GROUPS.items() for key in keys}
    rows = [dict(feature=k, label=TITLE[k], group=feature_group[k], **features[k],
                 splits=frequencies[D.FULL.index(k)]) for k in ordered(features)]
    group_rows = [dict(group=k, label=TITLE[k], columns=len(A.GROUPS[k]), **groups[k]) for k in ordered(groups)]
    checks = dict(features=35, groups=7, users=674, records=len(scores), top10=ordered(features)[:10],
                  zero=[k for k in features if features[k]["pair"] == 0], independent_means_checked=True,
                  sum_group_columns=sum(g["columns"] for g in group_rows))
    finish(4, {"importance.csv": csv(rows), "groups.csv": csv(group_rows)},
           {"01_importance": lambda: plots.importance(rows[:10], False),
            "02_groups": lambda: plots.importance(group_rows, True)}, checks, verify)


def run(step, verify):
    data = rf02_paths.run(True)
    steps = range(4, 8) if step == "all" else [int(step)]
    for current in steps:
        prior(current)
        if current == 4:
            global_step(data, verify)
        elif current == 5:
            from .rf02_local import directions_step
            directions_step(data, verify)
        elif current == 6:
            from .rf02_local import cases_step
            cases_step(data, verify)
        else:
            from .rf02_comparison import compare_step
            compare_step(data, verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=["4", "5", "6", "7", "all"], required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.step == "all" and not args.verify:
        parser.error("请逐步执行，all 仅用于只读复核")
    run(args.step, args.verify)
