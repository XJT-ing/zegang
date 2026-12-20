"""补充库的描述性统计。计数单位为记录或去重组，词面命中不代表人工判定。"""
from collections import Counter
import json
from pathlib import Path
import re
import unicodedata

import pandas as pd

if __package__:
    from .prepare_campus import _skill_matcher
else:
    from prepare_campus import _skill_matcher


FIELDS = ("title", "description", "requirements")
PATTERNS = {"daily": "日常实习", "summer": "暑期实习|暑假实习", "intern": "实习",
            "experience": "实习经历|实习经验|实习背景", "full_time": "全职"}


def _by_field(frame, pattern):
    columns = {f: frame[f].str.contains(pattern, na=False) for f in FIELDS}
    body = columns["description"] | columns["requirements"]
    return {**columns, "body": body, "body_only": body & ~columns["title"],
            "title_only": columns["title"] & ~body, "any": columns["title"] | body}


def _count(mask):
    return int(mask.sum())


def _groups(frame, mask):
    """同一组至少有一条命中就计一次，不能简单取组内第一条记录。"""
    return int(frame.loc[mask, "dedup_group"].nunique())


def _cue_tables(jobs, controls):
    hits = {k: _by_field(jobs, p) for k, p in PATTERNS.items()}
    cues = {k: {**{field: _count(m) for field, m in masks.items()},
                "groups": _groups(jobs, masks["any"])} for k, masks in hits.items()}
    daily, summer = hits["daily"]["any"], hits["summer"]["any"]
    cues.update(daily_and_summer=_count(daily & summer),
                neither_season=_count(~(daily | summer)),
                no_intern_word=_count(~hits["intern"]["any"]),
                technical_daily=_count(daily & jobs.is_technical_candidate),
                technical_summer=_count(summer & jobs.is_technical_candidate))

    by_source = jobs.loc[daily, "source_id"].value_counts()
    source, count = next(iter(by_source.items()), ("", 0))
    from_source = jobs.source_id.eq(source)
    # 块从“日常实习”第一个字开始，固定取 30 个字符。只保留出现次数。
    blocks = jobs.loc[daily & from_source, "description"].str.extract(r"(日常实习.{26})", expand=False)
    top2 = jobs.source_id.value_counts().head(2)
    bias = {
        "top2_sources": top2.to_dict(), "top2_rows": int(top2.sum()),
        "top2_technical_rows": _count(jobs.is_technical_candidate & jobs.source_id.isin(top2.index)),
        "daily_leader": source, "daily_leader_hits": int(count), "daily_leader_rows": _count(from_source),
        "daily_leader_common_30char_block": int(blocks.value_counts().max()) if blocks.notna().any() else 0,
        "remaining_daily_hits": _count(daily & ~from_source), "remaining_rows": _count(~from_source),
    }
    risks = []
    for reason, rows in controls.groupby("sampling_reason"):
        intern = _by_field(rows, PATTERNS["intern"])
        risks.append({"reason": reason, "rows": len(rows), "title": _count(intern["title"]),
                      "body_only": _count(intern["body_only"]),
                      "requirements": _count(intern["requirements"]),
                      "experience": _count(_by_field(rows, PATTERNS["experience"])["any"])})
    return cues, bias, {"rows": len(controls), "by_sampling_reason": risks,
                        "any_intern_word": _count(_by_field(controls, PATTERNS["intern"])["any"])}


def _skill_tables(jobs, cvs, aliases):
    match = _skill_matcher(aliases)
    fields = {f: jobs[f].fillna("").map(lambda s: set(match(s))) for f in FIELDS}
    combined = pd.Series([set.union(*parts) for parts in zip(*fields.values())], index=jobs.index)
    if not combined.equals(jobs.skill_hits.map(set)) or not cvs.text.map(match).equals(cvs.skill_hits.map(list)):
        raise ValueError("技能词表或匹配逻辑与已处理数据不一致，先检查补充库版本")
    field_counts = {f: Counter(skill for group in series for skill in group) for f, series in fields.items()}
    cv_counts = Counter(skill for group in cvs.skill_hits for skill in group)
    table = []
    for group in aliases.values():
        for name in group:
            rows = combined.map(lambda tokens: name in tokens)
            table.append({
                "skill": name, "rows": _count(rows), "groups": _groups(jobs, rows),
                **{f: field_counts[f][name] for f in FIELDS}, "resumes": cv_counts[name],
            })
    table.sort(key=lambda x: (-x["rows"], x["skill"]))
    any_skill = combined.map(bool)
    req = fields["requirements"].map(bool)
    coverage = {
        "dictionary_size": len(table), "any": _count(any_skill),
        "groups": _groups(jobs, any_skill), "no_hits": _count(~any_skill),
        "technical_hits": _count(any_skill & jobs.is_technical_candidate),
        **{f: _count(c.map(bool)) for f, c in fields.items()},
        "outside_requirements_only": _count(any_skill & ~req),
        "absent_in_jobs": [x["skill"] for x in table if not x["rows"]],
        "absent_in_resumes": [x["skill"] for x in table if not x["resumes"]],
    }
    # 预先给定的词表外诊断词，仅扫描任职要求。它们是待复核的补词建议。
    probes = ["Excel", "Java", "JavaScript", "MATLAB", "Docker", "Kubernetes", "Git", "Linux", "R语言"]
    texts = jobs.requirements.map(lambda s: unicodedata.normalize("NFKC", s))
    gaps = []
    extra = pd.Series(False, index=jobs.index)
    for term in probes:
        mask = texts.str.contains(r"(?<![a-zA-Z0-9_])" + re.escape(term) + r"(?![a-zA-Z0-9_])", case=False)
        gaps.append({"term": term, "requirements": _count(mask), "no_dictionary_hit": _count(mask & ~any_skill)})
        extra |= mask
    coverage["candidate_terms"] = sorted(gaps, key=lambda x: -x["no_dictionary_hit"])
    coverage["probe_union_gain"] = _count(extra & ~any_skill)
    coverage["probe_union_total"] = _count(extra | any_skill)
    cv = {"rows": len(cvs), "positions": int(cvs.position.nunique()), "with_skills": _count(cvs.skill_hits.map(len).gt(0)),
          "distinct_skills": len(cv_counts), "shared_skills": sum(bool(x["rows"] and x["resumes"]) for x in table)}
    return table, coverage, cv


def analyze(root: Path) -> dict:
    """以实习来源记录为主表。其他来源仅供对照，模拟简历单独统计。"""
    data = Path(root) / "Dataset"
    campus = pd.read_parquet(data / "processed/campus_jobs.parquet")
    cvs = pd.read_parquet(data / "processed/resumes.parquet")
    aliases = json.loads((data / "supplement/skill_aliases.json").read_text(encoding="utf-8"))
    jobs, controls = campus.loc[campus.pool == "internship"], campus.loc[campus.pool == "contrast"]
    if not cvs.synthetic.all() or len(jobs) + len(controls) != len(campus):
        raise ValueError("补充库来源标记异常")
    cues, bias, risks = _cue_tables(jobs, controls)
    skills, coverage, cv = _skill_tables(jobs, cvs, aliases)
    tech = jobs.is_technical_candidate
    directions = []
    for name in aliases:
        hit = jobs.hint_directions.map(lambda values: name in values)
        subset = jobs.loc[hit]
        directions.append({"direction": name, "rows": len(subset), "groups": _groups(jobs, hit),
                           "companies": int(subset.company.nunique()),
                           "top2_source_rows": int(subset.source_id.value_counts().head(2).sum())})
    return {
        "internships": len(jobs), "intern_groups": int(jobs.dedup_group.nunique()),
        "technical": _count(tech), "technical_groups": _groups(jobs, tech),
        "companies": int(jobs.company.nunique()), "with_deadline": _count(jobs.apply_end.notna()),
        "text_usable": _count(jobs.text_usable), "multiple_directions": _count(jobs.hint_directions.map(len) > 1),
        "multi_title_groups": _count(jobs.groupby("dedup_group").title.nunique() > 1),
        "skills": skills, "skill_coverage": coverage, "resumes": cv,
        "directions": directions, "type_cues": cues, "source_bias": bias, "controls": risks,
    }
