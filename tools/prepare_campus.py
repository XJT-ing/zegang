"""校园展示与待标注数据。历史投递、认可模型不使用这里的样本。"""
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import re
import unicodedata

import pandas as pd


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _skill_matcher(groups):
    """返回去重后的词面线索。长词优先，英文边界避免 SQL 命中 MySQL。"""
    def normalize(s):
        return " ".join(unicodedata.normalize("NFKC", s).casefold().split())

    lookup = {}
    for group in groups.values():
        for name, aliases in group.items():
            for token in [name, *aliases]:
                key = normalize(token)
                _require(key and lookup.setdefault(key, name) == name, f"技能别名冲突 {token}")
    _require(len(set(lookup.values())) == 40, "词典中的标准技能数量异常")
    alternatives = []
    for word in sorted(lookup, key=len, reverse=True):
        prefix = r"(?<![a-z0-9_])" if word[0].isascii() else ""
        suffix = r"(?![a-z0-9_])" if word[-1].isascii() else ""
        alternatives.append(prefix + re.escape(word) + suffix)
    pattern = re.compile("|".join(alternatives))

    def match(*texts):
        return sorted({lookup[m.group()] for s in texts for m in pattern.finditer(normalize(s))})

    return match


def _group_duplicates(jobs):
    """同链接或同公司正文指纹均连边，取连通分量内最小 job_id 为组号。"""
    parents = {j["job_id"]: j["job_id"] for j in jobs}

    def find(key):
        while key != parents[key]:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    seen = {}
    for job in jobs:
        for field in ("url", "body_group"):
            value = job[field].strip()
            if not value:
                continue
            first = seen.setdefault((field, value), job["job_id"])
            a, b = find(first), find(job["job_id"])
            parents[max(a, b)] = min(a, b)
    for job in jobs:
        job["dedup_group"] = find(job["job_id"])


def _sample(jobs, out):
    """按组随机抽样。先留自然样本，再取难例，最后挑开发样本。"""
    rng = random.Random(42)
    companies = defaultdict(set)
    for j in jobs:
        companies[j["dedup_group"]].add(j["company"])
    excluded = {j["company"] for j in jobs if j["is_demo_group"]}
    used = set()

    def take(pool, size, role, reason=None):
        # 同一分层内允许同企业不同模板；上一分层入选组的企业不再参与。
        candidates = defaultdict(list)
        for j in jobs:
            g = j["dedup_group"]
            if g in used or not excluded.isdisjoint(companies[g]):
                continue
            if j["pool"] != pool or (reason and j["sampling_reason"] != reason):
                continue
            if pool == "internship" and not j["text_usable"]:
                continue
            candidates[g].append(j)
        _require(len(candidates) >= size, f"{role} 可抽样组不足，仅 {len(candidates)} 组")
        selected = []
        for g in rng.sample(sorted(candidates), size):
            row = rng.choice(sorted(candidates[g], key=lambda item: item["job_id"]))
            row["annotation_role"] = role
            selected.append(row)
            used.add(g)
        return selected, len(candidates)

    def exclude(rows):
        for row in rows:
            excluded.update(companies[row["dedup_group"]])

    natural, population = take("internship", 30, "random")
    exclude(natural)
    hard = []
    for reason in ("mentions_intern_experience", "mentions_full_time", "campus_unspecified"):
        batch, _ = take("contrast", 5, "challenge", reason)
        hard.extend(batch)
    exclude(hard)
    dev = take("internship", 10, "dev")[0] + take("contrast", 5, "dev")[0]
    rng.shuffle(dev)
    evaluation = natural + hard
    rng.shuffle(evaluation)

    # 单独保留无来源、无词面提示、无抽样原因的待填写副本。标签请另存，勿写回生成文件。
    path = out / "annotation_queue.jsonl"
    with path.open("x", encoding="utf-8", newline="\n") as f:
        for number, row in enumerate(dev + evaluation, 1):
            row["annotation_id"] = f"JD-{number:03d}"
            item = {k: row[k] for k in ("annotation_id", "title", "cities", "description", "requirements")}
            item.update(stage="dev" if row["annotation_role"] == "dev" else "evaluation",
                        employment_type=None, internship_type=None, evidence_text=None, reviewed_at=None)
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    return population


def build_campus(data: Path, out: Path) -> dict:
    src = data / "supplement"

    def read(name):
        with (src / f"{name}.jsonl").open(encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    match = _skill_matcher(json.loads((src / "skill_aliases.json").read_text(encoding="utf-8")))
    interns, contrast = read("internships"), read("contrast_pool")
    demos = {d["job_id"]: d["direction"] for d in read("demo_12")}
    jobs = interns + contrast
    _require((len(interns), len(contrast), len(demos)) == (1961, 60, 12), "校园岗位数量异常")
    _require(len({j["job_id"] for j in jobs}) == len(jobs), "岗位编号重复")
    _require(demos.keys() <= {j["job_id"] for j in interns}, "演示岗位缺失")
    _group_duplicates(jobs)
    demo_groups = {j["dedup_group"] for j in jobs if j["job_id"] in demos}
    _require(len(demo_groups) == 12, "演示岗位存在重复组")
    for j in jobs:
        hints = j.pop("title_hints", {})
        j["pool"] = "internship" if j["recruit_type"] == "intern" else "contrast"
        j["hint_directions"] = sorted(hints)
        j["hint_terms"] = sorted({word for terms in hints.values() for word in terms})
        j["is_technical_candidate"] = bool(hints)
        j["demo_direction"] = demos.get(j["job_id"])
        j["is_demo"] = j["job_id"] in demos
        j["is_demo_group"] = j["dedup_group"] in demo_groups
        j["body_chars"] = len(j["description"]) + len(j["requirements"])
        j["is_short"] = j["body_chars"] < 80
        j["text_usable"] = j["pool"] == "internship" and not j["is_short"] and bool(j["requirements"].strip())
        j["skill_hits"] = match(j["title"], j["description"], j["requirements"])
        j["annotation_role"] = j["annotation_id"] = None
    _require(sum(j["text_usable"] for j in jobs) == 1931, "可用实习正文数量异常")
    _require(sum(j["is_technical_candidate"] for j in jobs) == 163, "技术候选数量异常")
    population = _sample(jobs, out)

    resumes = read("faircv_templates")
    _require(len(resumes) == len({r["resume_id"] for r in resumes}) == 59 and
             all(r["synthetic"] is True for r in resumes), "FairCV 模拟简历异常")
    for r in resumes:
        r["source"] = "FairCV"
        r["skill_hits"] = match(r["text"])
    pd.DataFrame(jobs).to_parquet(out / "campus_jobs.parquet", index=False, compression="zstd")
    pd.DataFrame(resumes).to_parquet(out / "resumes.parquet", index=False, compression="zstd")
    return {
        "jobs": len(jobs), "internships": len(interns), "contrast": len(contrast),
        "dedup_groups": len({j["dedup_group"] for j in jobs}),
        "short_internships": sum(j["is_short"] for j in interns),
        "usable_internships": sum(j["text_usable"] for j in interns),
        "technical_candidates": sum(j["is_technical_candidate"] for j in interns),
        "demo_jobs": len(demos), "demo_group_rows": sum(j["is_demo_group"] for j in jobs),
        "jobs_with_skill_hits": sum(bool(j["skill_hits"]) for j in jobs),
        "synthetic_resumes": len(resumes),
        "resumes_with_skill_hits": sum(bool(r["skill_hits"]) for r in resumes),
        "sampling_seed": 42, "random_eligible_groups": population,
        "annotation_counts": dict(Counter(j["annotation_role"] for j in jobs if j["annotation_role"])),
    }
