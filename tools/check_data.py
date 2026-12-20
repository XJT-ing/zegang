"""第一阶段输入自检。只读本地文件，不生成划分，不训练或评测模型。"""
from collections import Counter
import hashlib
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "Dataset"
SUP = DATA / "supplement"
HASHES = {
    "table1_user.txt": "735ee2736d746f272dd4c0364af117c20802e5d05df5adf4aa4e406fb04262d9",
    "table2_jd.txt": "b1a05ddce12a7b14110fc48b4fbbe01489190a2e11ca768c21cac3359cba0ced",
    "table3_action.txt": "13c4759028726b8b29340ef3b1daf10267d32d8600494fdfea29e0808691316c",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checksum(path, expected):
    with path.open("rb") as handle:
        require(hashlib.file_digest(handle, "sha256").hexdigest() == expected, f"摘要不一致，{path.name}")


def lines(path):
    with path.open(encoding="utf-8-sig") as f:
        next(f)
        for row in f:
            yield row.rstrip("\r\n").split("\t")


def historical():
    for name, sha in HASHES.items():
        checksum(DATA / name, sha)
    users = {r[0] for r in lines(DATA / "table1_user.txt")}
    jobs = {r[0] for r in lines(DATA / "table2_jd.txt")}
    require((len(users), len(jobs)) == (4500, 269534), "基础表主键数异常")
    flags = {}
    n = 0
    for uid, jid, browsed, delivered, satisfied in lines(DATA / "table3_action.txt"):
        n += 1
        pair = uid, jid
        flags[pair] = flags.get(pair, 0) | int(browsed + delivered + satisfied, 2)
    require((n, len(flags)) == (700938, 510356), "行为原始行数或配对数异常")
    counts = Counter(v for (u, j), v in flags.items() if u in users and j in jobs)
    require(counts == {0: 343278, 4: 68463, 2: 1, 6: 32698, 7: 28594}, "有效标签分布不符")
    print(f"历史三表校验通过。{sum(counts.values()):,} 对，"
          f"投递 {sum(n for v,n in counts.items() if v & 2):,} 对，投递且认可 {counts[7]:,} 对。")
    # 仅复算候选池规则，以量化改造现有项目的影响，不将此规则用于模型。
    engaged = {j for (u, j), bits in flags.items() if j in jobs and bits & 6}
    kept = sum(1 for u, j in flags if u in users and j in engaged)
    require((len(engaged), kept) == (91479, 269429), "岗位范围对照异常")
    print(f"若只保留曾被浏览或投递的岗位，候选对会减少 {sum(counts.values())-kept:,} 对。")


def supplementary():
    manifest = json.loads((SUP / "manifest.json").read_text(encoding="utf-8"))
    index = DATA / "深圳实习岗位索引_20261214.jsonl"
    checksum(index, manifest["index_sha256"])

    def read(path):
        with path.open(encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def read_file(name):
        path = SUP / name
        spec = manifest["outputs"][name]
        checksum(path, spec["sha256"])
        rows = read(path)
        require(len(rows) == spec["rows"], name + " 行数异常")
        return rows

    interns = read_file("internships.jsonl")
    extras = read_file("contrast_pool.jsonl")
    demos = read_file("demo_12.jsonl")
    cvs = read_file("faircv_templates.jsonl")
    require(len(interns) == 1961 and len(extras) == 60, "岗位数量异常")
    lookup = {r["job_id"]: r for r in interns}
    require(len({j["job_id"] for j in interns + extras}) == 2021, "岗位编号重复")
    for r in read(index):
        require(all(lookup[r["job_id"]][k] == v for k, v in r.items()), r["job_id"])
    for job in interns + extras:
        require(job["snapshot"] == manifest["snapshot"] and "深圳" in job["cities"]
                and (job["description"] or job["requirements"])
                and job["url"].startswith("https://")
                and (not job["apply_end"] or job["apply_end"] >= manifest["filter_date"]),
                job["job_id"])
    require(all(j["recruit_type"] == "intern" for j in interns), "实习来源标记异常")
    require(sorted(Counter(j["sampling_reason"] for j in extras).values()) == [20, 20, 20],
            "对照抽样数量异常")
    require(len({lookup[d["job_id"]]["body_group"] for d in demos}) == 12
            and sorted(Counter(d["direction"] for d in demos).values()) == [3] * 4,
            "演示岗位选择异常")
    require(len(cvs) == len({c["resume_id"] for c in cvs}) == 59 and
            all(c["synthetic"] and c["text"] and "@" not in c["text"] for c in cvs),
            "模拟简历异常")
    aliases = json.loads((SUP / "skill_aliases.json").read_text(encoding="utf-8"))
    require(len({name for group in aliases.values() for name in group}) == 40, "词表缺失或重名")
    usable = sum(bool(j["requirements"]) and len(j["description"] + j["requirements"]) >= 80
                 for j in interns)
    print(f"补充数据校验通过。{len(interns):,} 条实习记录中 {usable:,} 条满足建议的正文条件，"
          f"另有 {len(extras)} 条对照候选和 {len(cvs)} 份模拟简历。")
    print("演示清单中的 12 个岗位均可从本地正文库读取。")


if __name__ == "__main__":
    historical()
    supplementary()
