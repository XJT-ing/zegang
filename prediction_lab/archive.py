"""Only the four locked models, the training vocabulary and six validation cases.

The old global integrity checker also traverses unrelated data. Here every input
is named explicitly. File identities come from the original, dated experiment.
"""
import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd

from tools import history_data as D, model_io as io
from tools.history_data import require

ROOT = Path(__file__).resolve().parents[1]
RUN = "tuning-20261225"
BASE = ROOT / "results" / "history-v2" / RUN
RF = BASE / "explanation-rf02-v1"
FROZEN_HASH = "ec70b19ba3ba834396040ea24ce9c9d7cb67dd4e0f245ba1696d5e84405bba47"
REVIEW_HASH = "09817cc2283de3c2b37eab9c4ed04a2a776e998692adfd2b7c29ca19dc8bbdf2"
MODELS = ("LR01", "DT02", "RF02", "GB10")


def name(path):
    return path.relative_to(ROOT).as_posix()


def checked(path, expected):
    require(io.digest(path) == expected, f"文件内容与存档不符，请核对 {name(path)}")
    return path


def read(path, expected):
    return json.loads(checked(path, expected).read_text(encoding="utf8"))


def frozen():
    manifest = read(BASE / "frozen/manifest.json", FROZEN_HASH)
    require(manifest["run_id"] == RUN and manifest["frozen"] and manifest["thresholds_locked"]
            and tuple(manifest["decisions"]["winners"].values()) == MODELS
            and manifest["columns"] == D.FULL and len(D.FULL) == 35, "冻结版本或特征定义不一致")
    for model in MODELS:
        record = manifest["models"][model]
        require(record["columns"] == D.FULL, f"{model} 列顺序有误")
        checked(ROOT / record["file"], record["sha256"])
    for source in ("eda_features", "history_data", "baseline_replay", "model_io", "tuning_models"):
        key = f"tools/{source}.py"
        checked(ROOT / key, manifest["inputs"][key])
    checked(D.BUNDLE, manifest["inputs"][name(D.BUNDLE)])
    metadata, vectorizer = io.load_bundle(D.BUNDLE, D.SCHEMA)
    require(metadata["body_chars"] == 96 and metadata["degree"] == D.F.DEGREE
            and metadata["years"] == D.F.YEARS, "训练时的字段映射不一致")
    return manifest, vectorizer


def validation_cases(manifest):
    """Reconcile six named rows server-side. Never retain the source row keys."""
    files = read(RF / "final_checks.json", REVIEW_HASH)["local_sha256"]

    def archived(filename):
        path = RF / filename
        return checked(path, files[name(path)])

    identity = json.loads(archived("manifest.json").read_text(encoding="utf8"))
    require(identity["frozen_sha256"] == FROZEN_HASH and identity["columns"] == D.FULL
            and identity["validation_sha256"] == manifest["validation_sha256"], "解释与冻结版不一致")
    book = json.loads(archived("cases.json").read_text(encoding="utf8"))
    cases, pair = book["cases"], book["A_minus_B"]
    require(book["columns"] == D.FULL and book["unit"] == "RF02 positive-class score"
            and set(cases) == {"TP", "FP", "TN", "FN", "higher", "delivered"}
            and (pair["A"], pair["B"]) == ("higher", "delivered"), "案例或列定义不一致")
    path = checked(BASE / "frozen/validation_scores.parquet",
                   identity["frozen_files"]["validation_scores.parquet"])
    scores = pd.read_parquet(path, columns=[*D.KEYS, "delivered", *MODELS])
    require(len(scores) == D.SIZES["validation"][1]
            and D.fingerprint(scores[D.KEYS + ["delivered"]]) == manifest["validation_sha256"],
            "验证集顺序不一致")
    D.check_keys(scores[D.KEYS])
    cache = D.F.OUT / "validation.parquet"
    checked(cache, manifest["inputs"][name(cache)])
    features = D.cached("validation", scores[D.KEYS])
    with np.load(archived("contributions.npz"), allow_pickle=False) as source:
        require(source["columns"].tolist() == D.FULL, "RF02 解释列顺序错误")
        matrix, base = source["contributions"], float(source["base"].item())
    require(matrix.shape == (len(scores), 35) and
            np.max(np.abs(base + matrix.sum(axis=1) - scores.RF02.to_numpy())) <= 1e-6,
            "RF02 归档贡献还原失败")
    with archived("importance.csv").open(encoding="utf-8-sig", newline="") as stream:
        importance = {r["feature"]: float(r["pair"]) for r in csv.DictReader(stream)}
    require(set(importance) == set(D.FULL) and np.allclose(
        [importance[k] for k in D.FULL], np.abs(matrix).mean(axis=0), atol=1e-12, rtol=0),
        "全局平均绝对贡献不一致")

    indices = [r["position"] for r in cases.values()]
    require(len(set(indices)) == 6 and min(indices) >= 0 and max(indices) < len(scores),
            "样本位置越界或重复")
    selected = {}
    for key, case in cases.items():
        i = case["position"]
        x = features.iloc[[i]].reset_index(drop=True)
        row = scores.iloc[i]
        require(D.fingerprint(scores[D.KEYS].iloc[[i]]) == case["key_sha256"]
                and np.array_equal(x.to_numpy()[0], case["x"])
                and case["label"] == row.delivered and row.delivered in (0, 1)
                and case["threshold"] == manifest["models"]["RF02"]["threshold"]
                and case["score"] == row.RF02 and base == case["base"]
                and np.array_equal(matrix[i], case["phi"]), "验证案例键、标签或贡献不一致")
        selected[key] = (x, int(row.delivered), {k: float(row[k]) for k in MODELS},
                         base, matrix[i].copy())

    # Rank in the original user's entire validation pool, never just between the two cards.
    high, low = [scores.iloc[cases[key]["position"]] for key in ("higher", "delivered")]
    require(high.user_id == low.user_id and high.delivered == 0 and low.delivered == 1,
            "同人错排身份或标签不一致")
    pool = scores[scores.user_id == high.user_id]
    bounds = [[int((pool.RF02 > v).sum()) + 1, int((pool.RF02 >= v).sum())]
              for v in (high.RF02, low.RF02)]
    delta = selected["higher"][-1] - selected["delivered"][-1]
    gap = float(high.RF02 - low.RF02)
    require(len(pool) == pair["candidates"] == 290 and int(pool.delivered.sum()) == pair["deliveries"]
            and bounds == pair["rank_bounds"]["RF02"] == [[9, 9], [38, 38]]
            and np.array_equal(delta, pair["difference"]) and abs(gap - pair["score_gap"]) < 1e-12
            and abs(delta.sum() - gap) < 1e-12, "错排名次或分差还原失败")
    difference = dict(count=len(pool), ranks=[b[0] for b in bounds], gap=gap, terms=delta.tolist())
    return selected, difference, importance
