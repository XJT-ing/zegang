"""Build a public, strictly aggregate experiment view without opening any holdout tables."""
import csv
from math import isclose
from . import archive as A
from tools.history_data import require

CLASSROOM = A.ROOT / "results/classroom"
PUBLIC = {
    "历史投递实验.md": "7bb84f32c3113d44581b8e896d085b1af3068355db28a7ffacde20492ca02586",
    "模型指标与变化.csv": "ae9c99111a83c3c8d31d51829e646bb96897bad61dabe0449d11002bca21b185",
    "预定配对区间.csv": "6541ebee44e4e7df8f5a334c9668b8c3d19c147c906c8e69672b9e1dc70c0a8f",
}
METRICS = ("auc", "ap", "ndcg10", "recall10", "user_auc")


def public_rows(filename):
    with A.checked(CLASSROOM / filename, PUBLIC[filename]).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def overview(manifest):
    # Fixed summary published with the classroom tables. Fail closed if it changes.
    A.checked(CLASSROOM / "历史投递实验.md", PUBLIC["历史投递实验.md"])
    parts = dict(manifest["partitions"], test=[675, 69491, 8901, 10229, 50361])
    require(all(row[1] == sum(row[2:]) for row in parts.values())
            and sum(row[1] for row in parts.values()) == 510356 - 37322 == 473034, "分区统计不符")
    return dict(raw=700938, unique=510356, removed=37322, total=473034, parts=parts)


def experiment(manifest):
    def load(filename):
        path = A.BASE / filename
        return A.read(path, manifest["inputs"][A.name(path)])

    plan, run = load("plan.json"), load("completed.json")
    require(run["plan_sha256"] == manifest["inputs"][A.name(A.BASE / "plan.json")]
            and plan["validation_sha256"] == manifest["validation_sha256"]
            and run["decisions"]["primary"] == manifest["decisions"]["primary"] == "RF02"
            and run["decisions"]["winners"] == manifest["decisions"]["winners"], "验证选择版本不一致")
    validation = {code: {m: values[m] for m in METRICS} for code, values in run["metrics"].items()}
    results = {"validation": {}, "test": {}}
    locked = manifest["decisions"]["holdout"]
    for row in public_rows("模型指标与变化.csv"):
        split, code = row["split"], row["model"]
        if split == "test_minus_validation":
            continue
        values = {metric: float(row[metric]) for metric in METRICS}
        require(code in locked and code not in results[split]
                and float(row["threshold"]) == manifest["models"][code]["threshold"],
                "发布表中的模型或阈值不一致")
        if split == "validation":
            require(values == validation[code], "验证汇总与原实验不一致")
        results[split][code] = values
    require(len(locked) == 11 and all(set(rows) == set(locked) for rows in results.values()),
            "发布汇总缺少冻结模型")
    pairs = {}
    for r in public_rows("预定配对区间.csv"):
        if (r["left"], r["right"]) != ("RF02", "TREE"):
            continue
        metric = r["metric"]
        pairs[metric] = {}
        for split, rows in results.items():
            delta, lo, hi = (float(r[f"{split}_{k}"]) for k in ("delta", "low", "high"))
            require(isclose(delta, rows["RF02"][metric] - rows["TREE"][metric], abs_tol=1e-12)
                    and lo <= hi and int(r[split + "_valid"]) == 2000, "配对估计或区间不一致")
            pairs[metric][split] = dict(delta=delta, low=lo, high=hi)
    require(set(pairs) == set(METRICS), "配对指标不完整")
    trials = []
    for job in plan["schedule"]:
        conf = job["params"]
        params = {k: conf[k] for k in ("C", "max_depth", "min_samples_leaf", "max_features",
                                      "n_estimators", "learning_rate", "num_leaves",
                                      "min_child_samples") if k in conf}
        trials.append(dict(code=job["name"], family=job["family"], params=params))
    weights = {k: [x[g]["weight"] for g in ("P", "B", "U")] for k, x in manifest["weights"].items()}
    return dict(choices=manifest["decisions"]["winners"], trials=trials, weights=weights,
                validation=validation, test=results["test"], pairs=pairs)
