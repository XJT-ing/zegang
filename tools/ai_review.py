"""Replay the versioned AI reference, isolated from all human drafts and scoring files."""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path
from statistics import fmean

import pandas as pd

from . import campus_review as campus, employment_rules as rules, review_protocol as blind
from .model_io import REPORTS, digest
from .review_protocol import check
from .eda_features import normalize
from workbench.matcher import _resume_lines

SOURCE = "ai-review-v1"
INPUT = blind.FROZEN / SOURCE
OUTPUT = REPORTS / SOURCE
MANIFEST = "8687ad376d3b555425225e8c1af11f4ef8734f5c459f39d6c0ec37b69dee693b"
METHODS = {"rule": "工作台策略", "text": "历史文本 S4", "shared": "历史条件 S8",
           "keyword": "关键词", "campus": "校园 TF-IDF", "blend": "等权名次融合"}
RULES = {"title": "仅标题", "keyword": "全文关键词", "context": "上下文规则"}
STRATA = {"dev": 15, "random": 30, "challenge": 15}


def validate_rows(rows, items, *, match):
    """Validate AI evidence natively. Never construct a human answer envelope."""
    check(len(rows) == len(items), "AI 记录数量不符")
    seen = set()
    for r, item in zip(rows, items, strict=True):
        key = item["key"]
        check(r.get("key") == key and key not in seen and r.get("source") == SOURCE, f"{key} 标识不符")
        seen.add(key)
        fields = [item[k] for k in ("title", "description", "requirements")]

        def present(quote):
            return isinstance(quote, str) and quote.strip() and any(quote in text for text in fields)

        check(present(r["evidence_text"]) and r["reason"].strip(), f"{key} 引文或说明缺失")
        if match:
            g, c, u, alt = r["grade"], r["conflict"], r["unknown"], r["alternative_grade"]
            check(type(g) is int and g in (0, 1, 2) and type(c) is bool and type(u) is bool, f"{key} 评分错误")
            check(c == bool(r["conflict_basis"]) and (not c or (g == 0 and alt is None)), f"{key} 冲突矛盾")
            check(alt is None or (type(alt) is int and alt in (0, 1, 2) and abs(alt-g) == 1),
                  f"{key} 备选分无效")
            check(isinstance(r["follow_up"], str), f"{key} 追问格式错误")
        else:
            nature, season = r["employment_type"], r["internship_type"]
            check(nature in rules.EMPLOYMENT and
                  season in (rules.SEASONS[:-1] if nature == "实习" else ("不适用",)), f"{key} 类别矛盾")
            for field in ("degree", "days"):
                value, kind, quote = r[field], r[field+"_kind"], r[field+"_quote"]
                if not value:
                    check(not (kind or quote), f"{key} 附加字段未配对")
                    continue
                allowed = ("大专", "本科", "硕士", "博士") if field == "degree" else tuple(map(str, range(1, 8)))
                check(value in allowed and kind in ("必须", "优先", "不明确") and
                      present(quote) and value in quote, f"{key} 附加条件引文或取值错误")


def load_reference(tasks):
    path = INPUT / "protocol.json"
    check(digest(path) == MANIFEST, "AI 参照版本已变，请建立新版本")
    manifest = json.loads(path.read_text(encoding="utf8"))
    check(manifest["source"] == SOURCE and manifest["human_confirmed"] is False
          and manifest["rubric"] == blind.RUBRIC and manifest["as_of"] == campus.AS_OF.isoformat()
          and manifest["tasks"] == {k: v["token"] for k, v in tasks.items()}, "评价口径或队列版本不一致")
    tables = {}
    for name, items in (("match", tasks["match"]["items"]),
                        ("employment", tasks["dev"]["items"] + tasks["types"]["items"])):
        path = INPUT / f"{name}.jsonl"
        check(digest(path) == manifest["file_sha256"][path.name], f"AI 参照已变更 {name}")
        rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
        validate_rows(rows, items, match=name == "match")
        tables[name] = {r["key"]: r for r in rows}
    return manifest, tables


def score(labels, orders):
    per_profile = {p: {m: campus.metrics(labels, order) for m, order in methods.items()}
                   for p, methods in orders.items()}
    overall = {}
    for m in METHODS:
        stats = [by_method[m] for by_method in per_profile.values()]
        defined = [s["ndcg5"] for s in stats if s["ndcg5"] is not None]
        overall[m] = dict(ndcg5=fmean(defined) if defined else None, defined_profiles=len(defined),
                          first_high=[s["first_high"] for s in stats],
                          conflicts5=sum(s["conflicts5"] for s in stats),
                          unknown5=sum(s["unknown5"] for s in stats),
                          conflicts=[k for v in orders.values() for k in v[m][:5] if labels[k]["conflict"]])
    return dict(profiles=per_profile, overall=overall)


def sensitivity(labels, orders):
    # Enumerate the specified alternative grades. Use a fresh ideal ranking for each profile.
    keys = [k for k, r in labels.items() if r["alternative_grade"] is not None]
    check(len(keys) == 10, "边界样本数量有变化")
    values = {m: [] for m in METHODS}
    for flags in product((False, True), repeat=len(keys)):
        variant = labels.copy()
        for k, use_alt in zip(keys, flags, strict=True):
            if use_alt:
                variant[k] = dict(labels[k], grade=labels[k]["alternative_grade"])
        metrics = score(variant, orders)["overall"]
        for m, result in metrics.items():
            check(result["defined_profiles"] == len(orders), "有档案缺少非零参照，不能继续等权比较")
            values[m].append(result["ndcg5"])
    by_method = {}
    for m, scores in values.items():
        gap = [v-b for v, b in zip(scores, values["rule"], strict=True)]
        by_method[m] = dict(low=min(scores), high=max(scores), gap_low=min(gap), gap_high=max(gap),
                            above_rule=sum(g > 1e-12 for g in gap), below_rule=sum(g < -1e-12 for g in gap))
    variant = labels.copy()
    for k, g in (("R-18", 1), ("R-20", 0)):
        check(labels[k]["conflict_basis"] == "详情页出勤", "出勤口径已变")
        variant[k] = dict(labels[k], grade=g, conflict=False, conflict_basis="")
    return dict(ambiguous_keys=keys, scenarios=len(values["rule"]), ranges=by_method,
                negotiable_attendance=score(variant, orders)["overall"])


def split_groups(items, development):
    frame = pd.read_parquet(blind.DATA / "campus_jobs.parquet",
                            columns=["annotation_id", "annotation_role"]).dropna(subset=["annotation_id"])
    check(frame.annotation_id.is_unique and set(frame.annotation_id) == {i["key"] for i in items},
          "原始分组标识有误")
    roles = dict(zip(frame.annotation_id, frame.annotation_role, strict=True))
    check(Counter(roles.values()) == STRATA and {k for k, v in roles.items() if v == "dev"} == development,
          "原始分组与队列不符")
    return roles


def agreement(items, labels, method):
    counts = rules.compare(items, labels, method)
    counts["reference_interns"] = counts.pop("human_interns")
    matrix = counts["matrix"]
    explicit = counts["n"] - sum(matrix["待核实"].values())
    hits = sum(matrix[k][k] for k in ("全职", "实习"))
    # Keep uncertain inputs in the headline. Separately report support and coverage.
    return dict(counts, explicit=explicit, explicit_hits=hits,
                explicit_hit_rate=hits/explicit if explicit else None)


def employment_metrics(tasks, labels):
    items = tasks["dev"]["items"] + tasks["types"]["items"]
    roles = split_groups(items, {i["key"] for i in tasks["dev"]["items"]})
    groups = {}
    for group in STRATA:
        part = [i for i in items if roles[i["key"]] == group]
        groups[group] = {m: agreement(part, labels, m) for m in rules.METHODS}
    rows = [dict(labels[i["key"]], title=i["title"], group=roles[i["key"]],
                 predictions={m: list(rules.predict(i, m)) for m in rules.METHODS}) for i in items]
    return dict(groups=groups, rows=rows)


def cohort_probe(ranker, items, diagnostics, labels):
    """Post-hoc input perturbation only. No retraining, relabeling or model selection."""
    profiles = {k: dict(v, resume=v["resume"].replace("2027 届", "")) for k, v in campus.PROFILES.items()}
    assignments = json.loads(campus.MANIFEST.read_text(encoding="utf8"))["assignments"]
    after = {}
    orders = campus.rankings(assignments, ranker, profiles=profiles, diagnostics=after)
    check(set(after) == set(labels), "诊断时的候选集合变化")
    vectorizer = ranker.shared.vectorizer
    names = vectorizer.get_feature_names_out()
    changes = {}
    for item in items:
        k, pid = item["key"], item["profile"]
        cv = campus.PROFILES[pid]["resume"]
        check(cv.count("2027 届") == 1, "届别文本不符")
        before_cv, after_cv = [normalize(" ".join(s for s, _ in _resume_lines(txt)))
                               for txt in (cv, profiles[pid]["resume"])]
        before, masked, desc = vectorizer.transform([before_cv, after_cv, normalize(item["description"])[:96]])
        overlap = before.multiply(desc)
        weights = {str(names[i]): float(v) for i, v in zip(overlap.indices, overlap.data, strict=True)}
        original = float(overlap.sum())
        changed = float(masked.multiply(desc).sum())
        for info, expected in ((diagnostics[k], original), (after[k], changed)):
            feat = next(t for t in info["shared"]["terms"] if t["field"] == "exp_body96")
            check(abs(feat["value"]-expected) < 1e-6, f"{k} 词片段与特征不一致")
        changes[k] = dict(original=original, masked=changed, overlap=weights,
                          ranks={m: after[k]["ranks"][m] for m in ("text", "shared")})
    scores = score(labels, orders)["overall"]
    return dict(exploratory=True, removed="2027 届", changes=changes,
                overall={m: scores[m] for m in ("text", "shared")})


def build():
    _, tasks = blind.load_page()
    manifest, tables = load_reference(tasks)
    diagnostics = {}
    catalog, ranker = campus.context()
    token, items, orders = campus.prepare_snapshot(catalog, ranker, verify=True, diagnostics=diagnostics)
    labels = tables["match"]
    check(token == manifest["tasks"]["match"] and set(diagnostics) == set(labels), "排名版本不符")
    for profile, rankings in orders.items():
        expected = {i["key"] for i in items if i["profile"] == profile}
        check(set(rankings) == set(METHODS) and len(expected) == 10, "排序集合有变化")
        for m, keys in rankings.items():
            check(set(keys) == expected and len(keys) == 10 and
                  all(diagnostics[k]["ranks"][m] == n for n, k in enumerate(keys, 1)), "档案、名次与候选不符")
    rows = [dict(labels[i["key"]], profile=i["profile"], title=i["title"], model=diagnostics[i["key"]])
            for i in items]
    return dict(schema="campus-ai-results-v1", source=SOURCE, human_confirmed=False, protocol=manifest,
                protocol_sha256=MANIFEST, methods=METHODS, rules=RULES, profiles=campus.PROFILES,
                match=dict(**score(labels, orders), rows=rows, orders=orders, sensitivity=sensitivity(labels, orders)),
                employment=employment_metrics(tasks, tables["employment"]),
                cohort_probe=cohort_probe(ranker, items, diagnostics, labels))


def render(results):
    template = Path(__file__).with_name("ai_review.html").read_text(encoding="utf8")
    data = json.dumps(results, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return template.replace("__RESULTS__", data.replace("<", r"\u003c"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="重新计算并核对已存的 AI 结果和展示页，不写文件")
    args = parser.parse_args()
    results = build()
    files = {"metrics.json": json.dumps(results, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
             "index.html": render(results)}
    for name, text in files.items():
        path = OUTPUT / name
        if args.verify:
            check(path.read_text(encoding="utf8") == text, f"复算结果不一致 {name}")
        else:
            OUTPUT.mkdir(exist_ok=True, parents=True)
            path.write_text(text, encoding="utf8", newline="\n")
    print("AI 辅助评价，未经人工确认。", "已复核" if args.verify else "已写入", OUTPUT)
    for method, row in results["match"]["overall"].items():
        print(f"{METHODS[method]:14s} NDCG@5 {row['ndcg5']:.4f}   冲突 {row['conflicts5']}/15")
    for group, table in results["employment"]["groups"].items():
        print(group, "  ".join(f"{RULES[m]} {row['correct']}/{row['n']}" for m, row in table.items()))


if __name__ == "__main__":
    main()
