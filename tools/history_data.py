"""历史投递 D 的研发数据边界。只有键和静态字段可以进入特征转换。"""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import eda_features as F
from .baseline_replay import BUNDLE, KEYS, PLANS, SCHEMA
from .model_io import digest, load_bundle


FULL = PLANS["ALL"]
SIZES = {"train": (3146, 330649, 42590, 47315, 240744),
         "validation": (674, 72894, 9802, 10919, 52173)}
AUDIT = ["delivered", "browsed", "event_rows", "conflicting_flags"]
USER = ["desired_cities", "desired_roles", "live_city_id", "current_role", "degree",
        "work_start_year", "desired_salary_code", "experience"]
JOB = ["jd_title", "city", "jd_sub_type", "min_edu_level", "min_salary", "max_salary",
       "start_date", "min_years_code", "job_description", "require_nums"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def development(split):
    if split not in SIZES:
        raise PermissionError("独立测试入口关闭。当前模块仅允许 train / validation。")


def snapshot():
    """只对旧输入和发布物做文件级摘要，不解析任何测试标签。"""
    roots = [F.DATA, F.OUT, F.ROOT / "docs", F.ROOT / "workbench"]
    roots += [F.ROOT / "results" / k for k in ("eda", "transfer", "data", "release")]
    files = [p for folder in roots for p in folder.rglob("*")
             if p.is_file() and "__pycache__" not in p.parts]
    files.extend((F.ROOT / "models").glob("*.json.gz"))
    files += [F.ROOT / "择岗.html", *[F.ROOT / "tools" / (k + ".py") for k in
             ("eda_features", "eda_evaluate", "eda_stress", "model_io", "baseline_replay", "prepare_history")]]
    return {p.relative_to(F.ROOT).as_posix(): digest(p) for p in sorted(files)}


def baseline(files):
    for model, report in [("history", "history"), ("transfer", "validation")]:
        path = F.ROOT / "results" / "transfer" / (report + ".json")
        expected = json.loads(path.read_text(encoding="utf8"))["bundle_sha256"]
        require(files[f"models/{model}-v1.json.gz"] == expected, f"{model} 模型摘要不符")
    meta, vectorizer = load_bundle(BUNDLE, SCHEMA)
    for name, h in meta["sha256"].items():
        require(files["Dataset/features/" + name] == h, f"特征摘要不符 {name}")
    require(meta["models"]["TREE"]["columns"] == FULL and len(FULL) == 35, "原模型列顺序不符")
    pay = {k: [lo, hi if np.isfinite(hi) else None] for k, (lo, hi) in F.PAY.items()}
    require(meta["body_chars"] == 96 and meta["years"] == F.YEARS and
            meta["degree"] == F.DEGREE and meta["pay"] == pay, "原始字段映射变化")
    return meta, vectorizer


def assignments():
    # 这里仅检查人员划分。既不读取独立测试的人岗对，也不加载其行为。
    users = pd.read_parquet(F.DATA / "user_split.parquet", columns=["user_id", "split"])
    require(users.user_id.is_unique and not users.isna().any().any(), "人员划分重复或缺失")
    require(users.split.value_counts().to_dict() == {"train": 3146, "validation": 674, "test": 675},
            "人员划分不符")
    return users.set_index("user_id").split


def check_keys(keys):
    require(list(keys.columns) == KEYS and len(keys) and not keys.isna().any().any(), "只接受非空人岗键")
    idx = pd.MultiIndex.from_frame(keys)
    require(idx.is_unique and idx.is_monotonic_increasing, "键重复或顺序错误")


def fingerprint(frame):
    """摘要保留列名、行顺序和标签。只在相同 pandas 版本之间比较。"""
    h = sha256(json.dumps(list(frame.columns)).encode())
    h.update(pd.util.hash_pandas_object(frame, index=False).to_numpy(dtype="<u8").tobytes())
    return h.hexdigest()


def partition_keys(split, mapping):
    development(split)
    keys = pd.read_parquet(F.DATA / "pairs.parquet", columns=KEYS, filters=[("split", "=", split)])
    keys = keys.sort_values(KEYS, ignore_index=True)
    check_keys(keys)
    require((keys.user_id.nunique(), len(keys)) == SIZES[split][:2] and
            keys.user_id.map(mapping).eq(split).all(), "人员跨区或样本缺失")
    return keys


def attach(split, keys):
    development(split)
    check_keys(keys)
    flags = pd.read_parquet(F.DATA / "pairs.parquet", columns=KEYS + AUDIT,
                            filters=[("split", "=", split)])
    rows = keys.merge(flags, how="left", on=KEYS, sort=False, validate="one_to_one")
    require(len(flags) == len(rows) and rows[KEYS].equals(keys) and not rows.isna().any().any(),
            "审计字段未能一对一连接")
    require(rows[["delivered", "browsed"]].isin([0, 1]).all().all(), "无效行为标志")
    p, b, u = kinds(rows)
    require((rows.user_id.nunique(), len(rows), p.sum(), b.sum(), u.sum()) == SIZES[split],
            "P/B/U 分母不符")
    return rows


def kinds(rows):
    pos = rows.delivered.to_numpy(bool)
    seen = rows.browsed.to_numpy(bool)
    return pos, ~pos & seen, ~pos & ~seen


def cached(split, keys):
    development(split)
    x = pd.read_parquet(F.OUT / f"{split}.parquet", columns=KEYS + FULL)
    require(x[KEYS].equals(keys), "特征与人岗键顺序不一致")
    validate_x(x[FULL])
    return x[FULL]


def validate_x(x):
    require(list(x.columns) == FULL and x.dtypes.eq("float32").all() and
            np.isfinite(x.to_numpy()).all(), "必须为固定的 35 列有限 float32")


def transform(vectorizer, keys, users, jobs):
    check_keys(keys)
    require(users.index.name == "user_id" and jobs.index.name == "jd_no" and
            list(users.columns) == USER and list(jobs.columns) == JOB, "禁止附加行为字段")
    ui, ji = users.index.get_indexer(keys.user_id), jobs.index.get_indexer(keys.jd_no)
    require(min(ui.min(), ji.min()) >= 0, "缺少用户或岗位主表记录")
    fields = F.paired_cosines(
        vectorizer, [F.normalize(" ".join(r)) for r in users.desired_roles],
        [F.normalize(s) for s in users.experience],
        [F.normalize(f"{t} {r or ''}") for t, r in zip(jobs.jd_title, jobs.jd_sub_type)],
        jobs.job_description.to_numpy(), ui, ji, lengths=(96,))
    fields.update(F.numeric_features(users, jobs, ui, ji))
    x = pd.DataFrame(fields, dtype="float32").fillna(0)[FULL]
    validate_x(x)
    return x


def raw_features(vectorizer, keys):
    check_keys(keys)

    def fields(table, key, columns):
        ids = keys[key].unique()
        frame = pd.read_parquet(F.DATA / (table + ".parquet"), columns=[key, *columns],
                                filters=[(key, "in", ids.tolist())])
        return frame.set_index(key, verify_integrity=True).loc[ids, columns]

    return transform(vectorizer, keys, fields("users", "user_id", USER), fields("jobs", "jd_no", JOB))
