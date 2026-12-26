"""RF02 step 1. Verify archived input bytes and validation alignment without fitting."""
import argparse
import gzip
from hashlib import sha1
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import tempfile

import numpy as np
import pandas as pd

from . import freeze_classifiers as F, history_data as D, history_v2 as H, model_io as io
from . import shap_analysis as A
from .diagnose_history import read

RUN = "tuning-20261225"
ROOT = H.ROOT
PARENT = H.RESULTS / "negatives-20261225"
STAGE = H.RESULTS / RUN
TREE = PARENT / "explanations" / "tree-v1"
DEST = STAGE / "explanation-rf02-v1"
FROZEN = STAGE / "frozen"
SCORES = FROZEN / "validation_scores.parquet"
PAGE = "docs/study.html"
BACKUP = ROOT / "归档/历史投递冻结时的网页与岗位_43841848c568" / PAGE
PLAN = ROOT / "文档/研究/RF02_可解释性补充实验方案.md"
require = D.require


def publication_check():
    """The initial checkout and the already published 44-file delta are separate records."""
    git = read(DEST / "git_start.json")
    remote = git["remote"]
    ids = remote["blob_ids"]
    require(remote["merge_base"] == git["head"] == remote["compared_to"] and
            remote["ahead_by"] == 1 and not remote["behind_by"] and not git["staged"],
            "Git 启动记录不符")
    require(set(ids) == set(git["files"]) and len(ids) == 44, "公开提交的文件范围不符")
    for name, expected in git["files"].items():
        raw = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        blob = sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        require(blob == ids[name] == expected["git_blob"], f"发布版本文件差异 {name}")
    return {"base": git["head"], "remote_at_start": remote["head"], "matched": len(ids),
            "ref_written": False, "record_sha256": io.digest(DEST / "git_start.json")}


def isolated_legacy_check():
    old = read(PARENT / "manifest.json")
    for field in ("source_sha256", "files"):
        for name, h in old[field].items():
            F.verify_hash(ROOT / name, h)
    expected = read(PARENT / "inputs.json")
    actual = D.snapshot()
    require(set(actual) == set(expected) and len(expected) == 79, "旧版输入范围变化")
    delta = sorted(k for k in actual if actual[k] != expected[k])
    require(delta == [PAGE], f"发现课堂页以外的变化 {delta}")
    # Keep only the one historical public file in a temporary overlay, using
    # original read-only checksums for all remaining files. No data copies.
    with tempfile.TemporaryDirectory(dir=DEST, prefix="legacy-") as tmp:
        archived = Path(tmp) / PAGE
        archived.parent.mkdir()
        shutil.copyfile(BACKUP, archived)
        overlay = {**actual, PAGE: io.digest(archived)}
        require(overlay == expected, "隔离复核失败")
    F.verify_hash(ROOT / PAGE, actual[PAGE])
    market = read(ROOT / "Dataset/market/current.json")
    lesson = read(ROOT / "results/classroom/当前岗位实验.json")
    require(market["version"] == lesson["version"] == "43841848c568" and
            market["as_of"] == lesson["as_of"] == "2026-12-21" and
            len(market["jobs"]) == lesson["ranking"]["pool"] == 420, "现有岗位版本不符")
    return dict(files=len(expected), unchanged=len(expected)-1, isolated_matches=len(overlay),
                live_differences=delta, archive=BACKUP.relative_to(ROOT).as_posix(),
                archive_sha256=expected[PAGE], live_sha256=actual[PAGE],
                legacy_list_sha256=io.digest(PARENT / "inputs.json"),
                current_date=market["as_of"], current_jobs=len(market["jobs"]),
                current_version=market["version"])


def aligned(frozen):
    """Load only train/validation keys and the already frozen validation labels and scores."""
    keys = {}
    for split in ("train", "validation"):
        frame = pd.read_parquet(D.F.OUT / (split + ".parquet"), columns=D.KEYS)
        D.check_keys(frame)
        require(D.fingerprint(frame) == frozen["data_keys"][split] and
                (frame.user_id.nunique(), len(frame)) == D.SIZES[split][:2], f"{split} 行或顺序不符")
        keys[split] = frame
    train, val = keys["train"], keys["validation"]
    require(set(train.user_id).isdisjoint(val.user_id), "训练和验证用户重叠")
    scores = pd.read_parquet(SCORES)
    require(val.equals(scores[D.KEYS]) and D.fingerprint(scores[D.KEYS+["delivered"]])
            == frozen["validation_sha256"], "验证标签或行键不一致")
    require(scores.delivered.isin([0, 1]).all() and scores.delivered.sum() == 9802, "投递标签异常")
    for name in frozen["models"]:
        require(scores[name].between(0, 1).all(), f"无效的冻结分数 {name}")
    return train, scores


def tree_check(frozen, scores):
    record = read(TREE / "manifest.json")
    ident = record["identity"]
    require(ident["stage"] == 3 and ident["model"] == "history-v1/TREE" and
            ident["split"] == "validation" and ident["validation_sha256"] == frozen["validation_sha256"]
            and ident["parent_sha256"] == io.digest(PARENT / "manifest.json"), "TREE 来源异常")
    for name, h in record["files"].items():
        F.verify_hash(TREE / name, h)
    for name, h in ident["source"].items():
        F.verify_hash(ROOT / "tools" / name, h)
    original = ROOT / "models/history-v1.json.gz"
    F.verify_hash(original, ident["model_sha256"])
    old = json.loads(gzip.decompress(original.read_bytes()))["models"]["TREE"]
    new = json.loads(gzip.decompress((ROOT / frozen["models"]["TREE"]["file"]).read_bytes()))
    require(old["booster"] == new["booster"] and old["columns"] == new["columns"] == D.FULL
            and old["target"] == new["target"] == "delivered", "原 TREE 模型或列顺序不同")
    cols = D.KEYS + ["delivered", "TREE"]
    legacy = pd.read_parquet(PARENT / "validation_scores.parquet", columns=cols)
    require(legacy.equals(scores[cols]), "第三阶段验证记录与冻结记录不同")
    with np.load(TREE / "contributions.npz", allow_pickle=False) as z:
        require(z["columns"].tolist() == D.FULL + ["base"], "TREE 贡献列顺序错误")
        errors = A.check_sum(z["contributions"], z["raw"], scores.TREE.to_numpy())
    diag = read(STAGE / "explanation/diagnostics.json")
    require(diag["primary"] == "RF02" and diag["model"] == "GB10", "第四阶段解释对象不符")
    require(len(record["positions"]) == 6, "原固定案例不完整")
    for case, i in record["positions"].items():
        row = diag["cases"][case]
        require(row["label"] == scores.delivered.iloc[i] and
                all(row["scores"][name] == scores[name].iloc[i] for name in ("RF02", "TREE")),
                "固定案例分数不符")
    return dict(model="TREE", identical_booster=True, matched_rows=len(legacy), fixed_cases=6,
                not_used_as_tree=diag["model"], reconstruction_errors=errors,
                manifest_sha256=io.digest(TREE / "manifest.json"), files=record["files"])


def audit():
    frozen = F.read_frozen(RUN)
    require(len(frozen["models"]) == 11 and frozen["decisions"]["primary"] == "RF02", "冻结对象不符")
    git = publication_check()
    legacy = isolated_legacy_check()
    train, scores = aligned(frozen)
    D.cached("validation", scores[D.KEYS])
    tree = tree_check(frozen, scores)
    summary = dict(frozen_models=len(frozen["models"]), frozen_inputs=len(frozen["inputs"]),
                   frozen_checks=len(read(FROZEN / "checksums.json")), git=git, legacy=legacy,
                   baseline=tree, train_users=train.user_id.nunique(), train_pairs=len(train),
                   validation_users=scores.user_id.nunique(), validation_pairs=len(scores),
                   positives=int(scores.delivered.sum()), overlapping_users=0,
                   keys_order_and_labels_verified=True, validated_features=len(D.FULL))
    manifest = dict(run_id=RUN, plan_sha256=io.digest(PLAN), steps=[1, 2], primary="RF02", reference="TREE",
                    frozen_versions=frozen["versions"], threadpoolctl=version("threadpoolctl"),
                    source_sha256=io.digest(Path(__file__)), columns=D.FULL, git=git,
                    validation_sha256=frozen["validation_sha256"], keys=frozen["data_keys"],
                    frozen_sha256=io.digest(FROZEN / "manifest.json"),
                    inputs=frozen["inputs"], models={k:v["sha256"] for k,v in frozen["models"].items()},
                    frozen_files=read(FROZEN / "checksums.json"), independent_test_access=False)
    return manifest, summary


def run(verify):
    targets = (DEST / "manifest.json", DEST / "checks.json")
    require(verify or not any(p.exists() for p in targets), "已有核查结果，请用 --verify")
    for path, result in zip(targets, audit()):
        if verify:
            require(read(path) == result, f"复核不符 {path.name}")
        else:
            io.write_report(path, result)
    print("第 1 步通过，11 个冻结模型、79 项隔离校验、原 TREE、训练和验证分区均一致。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--verify", action="store_true")
    run(parser.parse_args().verify)
