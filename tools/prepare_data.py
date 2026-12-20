"""生成建模表、独立校园库和空白标注队列。默认只新建，不覆盖已有成果。"""
import argparse
import os
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from importlib.metadata import version
from itertools import combinations

from check_env import configure_cache

DATA = Path(__file__).resolve().parents[1] / "Dataset"
NAMES = ("users", "jobs", "pairs", "user_split", "campus_jobs", "resumes")
OUTPUTS = {f"{k}.parquet" for k in NAMES} | {"annotation_queue.jsonl", "audit.json"}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def verify(folder):
    import pandas as pd

    def read(name, cols=None):
        return pd.read_parquet(folder / (name + ".parquet"), columns=cols)

    users = read("users", ["user_id", "desired_salary_code"])
    jobs = read("jobs", ["jd_no"])
    pairs = read("pairs")
    splits = read("user_split")
    check(len(users) == users.user_id.nunique() == 4500, "用户表")
    check(users.desired_salary_code.str.startswith("0").sum() == 3740, "薪资编码")
    check(len(jobs) == jobs.jd_no.nunique() == 269534, "岗位表")
    check((len(pairs), pairs.user_id.nunique(), pairs.jd_no.nunique()) == (473034, 4495, 249859), "有效配对")
    check(pairs.user_id.isin(users.user_id).all() and pairs.jd_no.isin(jobs.jd_no).all(), "外键错误")
    check(not pairs.duplicated(["user_id", "jd_no"]).any(), "人岗对重复")
    check(splits.user_id.is_unique and set(splits.user_id) == set(pairs.user_id), "用户分区覆盖")
    check(splits.split.value_counts().to_dict() == {"train": 3146, "validation": 674, "test": 675}, "分区大小")
    check(pairs.split.eq(pairs.user_id.map(splits.set_index("user_id").split)).all(), "跨区重复")
    check((pairs.delivered.sum(), pairs.joint_positive.sum()) == (61293, 28594), "正例总数")
    check(pairs.satisfied_given_delivery.isna().equals(pairs.delivered.eq(0)), "条件正负例范围")
    check(pairs.satisfied_given_delivery.fillna(0).eq(pairs.joint_positive).all(), "联合标签")
    campus = read("campus_jobs")
    check(len(campus) == campus.job_id.nunique() == 2021 and campus.is_demo.sum() == 12, "校园库")
    check(campus.text_usable.sum() == 1931 and len(read("resumes")) == 59, "补充集")
    labels = campus.dropna(subset=["annotation_id"])
    check(labels.annotation_role.value_counts().to_dict() == {"random": 30, "dev": 15, "challenge": 15},
          "标注集计划")
    parts = [p for _, p in labels.groupby("annotation_role")] + [campus[campus.is_demo_group]]
    for a, b in combinations(parts, 2):
        for col in ("company", "dedup_group", "url", "body_group"):
            check(set(a[col]).isdisjoint(b[col]), f"校园分组交叉 {col}")
    with (folder / "annotation_queue.jsonl").open(encoding="utf-8") as f:
        queue = [json.loads(line) for line in f]
    check(len(queue) == len(set(labels.annotation_id)) == 60 and
          {item["annotation_id"] for item in queue} == set(labels.annotation_id), "标注编号")
    check(all(item["employment_type"] is None and "sampling_reason" not in item for item in queue),
          "标注队列不应带答案或抽样提示")


def build(folder):
    from prepare_history import build_history
    from prepare_campus import build_campus
    from check_data import HASHES, checksum, supplementary

    for name, expected in HASHES.items():
        checksum(DATA / name, expected)
    supplementary()
    inputs = [DATA / (stem + ext) for stem in ("table1_user", "table2_jd", "table3_action")
              for ext in (".txt", ".csv")]
    inputs += [DATA / "深圳实习岗位索引_20261214.jsonl"]
    inputs.extend(sorted(p for p in (DATA / "supplement").iterdir() if p.suffix in {".json", ".jsonl"}))
    report = {
        "source_sha256": {p.relative_to(DATA).as_posix(): sha(p) for p in inputs},
        "versions": {k: version(k) for k in ("numpy", "pandas", "pyarrow")},
        "history": build_history(DATA, folder),
        "campus": build_campus(DATA, folder),
    }
    verify(folder)
    report["output_sha256"] = {n: sha(folder / n) for n in sorted(OUTPUTS - {"audit.json"})}
    (folder / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8", newline="\n")


def main():
    configure_cache()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DATA / "processed")
    parser.add_argument("--verify", action="store_true", help="校验已有处理结果和输入摘要")
    args = parser.parse_args()
    dest = args.out.resolve()
    if args.verify:
        audit = json.loads((dest / "audit.json").read_text(encoding="utf-8"))
        for root, section in ((DATA, "source_sha256"), (dest, "output_sha256")):
            for name, expected in audit[section].items():
                check(sha(root / name) == expected, f"文件已变化 {name}")
        verify(dest)
        print("数据文件摘要、键、用户划分、标签与校园样本隔离均通过。")
        return

    temp_base = Path(tempfile.gettempdir()).resolve()
    if os.name == "nt":
        check(Path(r"D:\AI\temp") in temp_base.parents, "需要独立的 D 盘临时目录")
    work = Path(tempfile.mkdtemp(prefix="prepare_jobs_", dir=temp_base)).resolve()
    try:
        build(work)
        dest.mkdir(parents=True, exist_ok=True)
        for name in OUTPUTS:
            target = dest / name
            if target.exists() and (target.is_symlink() or sha(target) != sha(work / name)):
                raise FileExistsError(f"检测到不同版本，请用 --out 指定新目录。{target}")
        for name in sorted(OUTPUTS, key=lambda n: (n == "audit.json", n)):
            target = dest / name
            if not target.exists():
                with (work / name).open("rb") as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            check(sha(target) == sha(work / name), f"写入校验失败 {target}")
        print(f"已核验并保存 {len(OUTPUTS)} 个结果文件到 {dest}")
    finally:
        if work.parent == temp_base and work.resolve() == work:
            for item in work.iterdir():
                if (item.name in OUTPUTS and item.is_file() and not item.is_symlink()
                        and item.resolve().parent == work and item.stat().st_nlink == 1):
                    item.unlink()
            if not any(work.iterdir()):
                work.rmdir()


if __name__ == "__main__":
    main()
