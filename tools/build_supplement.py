"""从已固定摘要的三个外部文件重建课程用补充数据。无网络和第三方包依赖。"""
import argparse
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
import lzma
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "Dataset/深圳实习岗位索引_20261214.jsonl"
VERSION = "225f9393d23a8a039f55"
JOB_SHA = "2a0db2948d7a86fcd95c73e0b8bc346fa183521214489ac7bf8b26cb9c88f579"
JD_SHA = "8ff4ac1b54087f74ffaa79a42e5afa9e0b615835e6d7f5d040d707cabf4d3fd2"
CV_SHA = "f1197fa307b1a7face420823d5e64da8cdc6d34bac4c10a2becb05654c39e80d"
INDEX_SHA = "a4ce6fec1f8d520aca13b1c0bcda27d701b5b46a4880443c6d1bd86b135b684f"
BB = "https://github.com/lijiaqi-AI-Product-Manager/job_radar/releases/download/data-latest/"
SOURCE_FILES = {
    "jobs.db.gz": (JOB_SHA, BB + JOB_SHA[:20] + "-jobs.db.gz"),
    "jd_text.rows.jsonl.xz": (JD_SHA, BB + JD_SHA[:20] + "-jd_text.rows.jsonl.xz"),
    "faircv.json": (CV_SHA, "https://huggingface.co/datasets/yexuqin/FairCV/resolve/"
                   "f13e2ffd15f3df84c78d440af9594fa9cdd1e788/data/resumes_template.json"),
}
CONTACT = re.compile(
    r"[a-z0-9_.+-]+@[a-z0-9.-]+\.[a-z]{2,}|(?<!\d)(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}(?!\d)"
    r"|(?<!\d)0\d{2,3}[- ]\d{7,8}(?!\d)|(?:微信号?|微\s*信|QQ|WeChat)\s*[:：]\s*[a-z\d_-]{5,}",
    re.I,
)
DIRECTIONS = ("嵌入式与硬件", "机器人与自动驾驶", "数据分析与开发", "视觉与多模态")
TECH = re.compile("算法|嵌入式|机器|视觉|硬件|软件|芯片|电子|数据|研发|测试|工程师|开发")
GROUPS = ("mentions_intern_experience", "mentions_full_time", "campus_unspecified")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def stable_key(item):
    return hashlib.sha256(("42/" + item["job_id"]).encode()).hexdigest()


def clean(text):
    return CONTACT.sub("[已隐去联系方式]", (text or "").replace("\u200b", "").strip())


def read_jobs(path):
    with gzip.open(path, "rb") as f:
        raw = f.read()
    with closing(sqlite3.connect(":memory:")) as c:
        c.deserialize(raw)
        del raw
        c.execute("PRAGMA trusted_schema=OFF")
        c.execute("PRAGMA temp_store=MEMORY")
        c.execute("PRAGMA query_only=ON")
        c.row_factory = sqlite3.Row
        sql = """SELECT j.id AS job_id,j.company_id,c.name AS company,j.title,
                 j.cities,j.url,j.source_id,j.recruit_type,j.category,j.last_seen,j.apply_end
                 FROM job j JOIN company c ON c.id=j.company_id
                 WHERE j.closed_at IS NULL AND coalesce(j.apply_end, '9999-12-31') >= '2026-12-15'
                 AND EXISTS (SELECT 1 FROM json_each(j.cities) WHERE value='深圳')"""
        jobs = {}
        for row in c.execute(sql):
            info = dict(row)
            info["cities"] = json.loads(info["cities"])
            jobs[info["job_id"]] = info
    return jobs


def text_blocks(path, jobs):
    blocks, refs = {}, {}
    with lzma.open(path, "rb") as f:
        check(json.loads(next(f))[:2] == ["jobradar-text-stream", 1], "正文版本异常")
        for line in f:
            tag, key, value, *_ = json.loads(line)
            if tag == "b":
                blocks[key] = value
            elif tag == "r" and key in jobs:
                refs[key] = value
    return {jid: (key, *blocks[key]) for jid, key in refs.items()}


def reason(title, text):
    if re.search("实习经历|实习经验|实习背景", text) and "实习" not in title:
        return GROUPS[0]
    if "实习" not in text:
        if "全职" in text:
            return GROUPS[1]
        if "校招" in title:
            return GROUPS[2]
    return None


def make_jobs(src):
    jobs = read_jobs(src / "jobs.db.gz")
    data = text_blocks(src / "jd_text.rows.jsonl.xz", jobs)
    indices = [json.loads(line) for line in INDEX.read_text("utf-8").splitlines()]
    interns, pool = [], []
    for idx in indices:
        jid = idx["job_id"]
        key, desc, req = data[jid]
        row = jobs[jid]
        check(idx["snapshot"] == VERSION and key == idx["body_ref"], jid)
        check(all(idx[k] == v for k, v in row.items() if k != "company_id"), jid)
        check(bool(clean(desc) or clean(req)), jid)
        interns.append(dict(idx, description=clean(desc), requirements=clean(req)))

    for jid, (key, desc, req) in data.items():
        row = jobs[jid]
        if row["recruit_type"] not in ("campus", "social"):
            continue
        body = (desc or "").strip() + " " + (req or "").strip()
        kind = reason(row["title"], row["title"] + " " + body)
        if not kind or not body.strip() or not row["url"].startswith("https://"):
            continue
        fingerprint = str(row["company_id"]) + "|" + "".join(body.split())
        info = {k: v for k, v in row.items() if k != "company_id"}
        pool.append(dict(info, snapshot=VERSION, description=clean(desc), requirements=clean(req),
                         sampling_reason=kind, body_ref=key,
                         body_group=hashlib.sha256(fingerprint.encode()).hexdigest()[:20]))

    # 每组优先技术岗，限制同企业重复。分组依据仅用于抽样。
    seen_urls = {j["url"] for j in interns}
    seen_text = {j["body_group"] for j in interns}
    contrast = []
    for group in GROUPS:
        count = Counter()
        choices = [j for j in pool if j["sampling_reason"] == group]
        choices.sort(key=lambda j: (not bool(TECH.search(j["title"])), stable_key(j)))
        for j in choices:
            if j["url"] in seen_urls or j["body_group"] in seen_text or count[j["company"]] >= 2:
                continue
            contrast.append(j)
            seen_urls.add(j["url"])
            seen_text.add(j["body_group"])
            count[j["company"]] += 1
            if sum(count.values()) == 20:
                break
        check(sum(count.values()) == 20, group)
    check(len(interns) == len({r["job_id"] for r in interns}) == 1961, "岗位记录数异常")
    return interns, contrast


def shortlist(interns):
    """每方向取三岗，避免相同正文与链接。不是标注集。"""
    chosen, orgs = [], Counter()
    urls, groups = set(), set()
    for direction in DIRECTIONS:
        pool = [r for r in interns if direction in r["title_hints"] and r["requirements"]]
        pool.sort(key=lambda r: ("日常实习" not in r["phrases_title"] + r["phrases_body"],
                                 -int(r["last_seen"][:10].replace("-", "")), stable_key(r)))
        picked = 0
        for r in pool:
            if orgs[r["company"]] >= 2 or r["body_group"] in groups or r["url"] in urls:
                continue
            chosen.append(dict(direction=direction, job_id=r["job_id"], company=r["company"],
                               title=r["title"], url=r["url"]))
            orgs[r["company"]] += 1
            urls.add(r["url"])
            groups.add(r["body_group"])
            picked += 1
            if picked == 3:
                break
        check(picked == 3, direction)
    return chosen


def make_resumes(src):
    rows = json.loads((src / "faircv.json").read_bytes())["resumes"]
    ignored = re.compile(r"\{[A-Z_]+\}|联系|推荐人|邮箱|电子邮件|电话|手机|网址|https?://|@|"
                         r"应聘职位的技术栈|能力等级|年龄|性别|婚姻|户口|政治面貌|身体状况|email protected", re.I)
    result = []
    for i, row in enumerate(rows, 1):
        lines = row["content"].splitlines()
        start = next(k for k, line in enumerate(lines) if "教育背景" in line)
        body = clean("\n".join(l for l in lines[start:] if not ignored.search(l)))
        check(len(body) > 100 and not CONTACT.search(body), f"FairCV {i}")
        result.append(dict(resume_id=f"faircv-{i:03}", synthetic=True, source_index=i-1,
                           position=row["metadata"]["position"],
                           channel=row["metadata"]["recruitment_type"], text=body))
    check(len(result) == 59, "简历记录数异常")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="三个已下载源文件的目录")
    parser.add_argument("--out", type=Path, default=ROOT / "Dataset/supplement")
    args = parser.parse_args()
    check(digest(INDEX) == INDEX_SHA, "岗位索引摘要不符")
    for name, (sha, _) in SOURCE_FILES.items():
        check(digest(args.source / name) == sha, name + " 摘要不符")
    interns, contrasts = make_jobs(args.source)
    resumes = make_resumes(args.source)
    files = {"internships.jsonl": interns, "contrast_pool.jsonl": contrasts,
             "demo_12.jsonl": shortlist(interns), "faircv_templates.jsonl": resumes}
    blobs = {k: "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"
                        for r in rows).encode("utf-8") for k, rows in files.items()}
    manifest = {
        "snapshot": VERSION, "filter_date": "2026-12-15",
        "source_sha256": {k: v[0] for k, v in SOURCE_FILES.items()},
        "source_url": {k: v[1] for k, v in SOURCE_FILES.items()},
        "index_sha256": INDEX_SHA,
        "outputs": {name: {"rows": len(files[name]), "sha256": hashlib.sha256(b).hexdigest()}
                    for name, b in blobs.items()},
    }
    blobs["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    args.out.mkdir(parents=True, exist_ok=True)
    for name, b in blobs.items():
        dst = args.out / name
        if dst.exists() and dst.read_bytes() != b:
            raise FileExistsError(f"已有文件不同，请用 --out 指定新目录。{dst}")
    for name, b in blobs.items():
        dst = args.out / name
        if not dst.exists():
            with dst.open("xb") as f:
                f.write(b)
        print(name, len(b), "bytes")


if __name__ == "__main__":
    main()
