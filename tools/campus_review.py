"""Freeze independent campus candidate lists. Only score a complete human response file."""
import argparse
from datetime import date
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import re

import pandas as pd

from .eda_features import DATA, ROOT
from . import employment_rules, review_protocol
from .model_io import REPORTS, digest, write_report
from workbench.__main__ import context as desk_context
from workbench.matcher import AS_OF, METHODS
from workbench.transfer import BUNDLE

SCHEMA = "campus-review-v1"
SEED = 20261216
FOLDER = ROOT / "Dataset/evaluation"
MANIFEST = FOLDER / "campus-v1.json"
DEMO = REPORTS / "demo.json"
PROFILES = {
    "A": dict(direction="计算机视觉、图像处理", city="深圳", degree="本科", days=4,
              resume="电子信息工程，2027 届。用 Python 和 OpenCV 给道路图像做标注检查与增强，"
                     "用 PyTorch 训练小型目标检测模型，统计漏检并可视化误例。"),
    "B": dict(direction="嵌入式、固件开发", city="深圳", degree="本科", days=3,
              resume="自动化，2027 届。用 C 在 STM32 上写传感器采集和串口通信程序，"
                     "用逻辑分析仪检查 I2C 时序，记录异常并验证修复。"),
    "C": dict(direction="数据分析、商业分析", city="深圳", degree="本科", days=5,
              resume="统计学，2027 届。用 SQL 关联订单与用户表，使用 Python、pandas 清洗缺失值和重复记录，"
                     "用 Excel 制作周报并分析留存变化。"),
}
# Title and text strata only. No system ranks, predictions or labels enter sampling.
PATTERNS = {
    "A": (r"图像|计算机视觉|视觉算法|视觉感知|视觉理解|三维视觉|机器视觉|视频算法|3D视觉",
          r"多模态|机器人|自动驾驶|感知|视频生成", r"图像|视觉|视频|Python"),
    "B": (r"嵌入式|单片机|固件|MCU|驱动开发",
          r"硬件|电子工程|电路|芯片|机器人|自动化测试", r"C\+\+|硬件|传感器|通信协议"),
    "C": (r"数据分析|商业分析|数据挖掘|经营分析|业务分析",
          r"数据开发|数据科学|用户研究|数据产品|数据运营", r"数据分析|SQL|Excel"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fingerprint(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def sample(ranker, excluded):
    raw = pd.read_parquet(DATA / "campus_jobs.parquet")
    blocked = set(raw.loc[raw.annotation_role.notna() | raw.is_demo_group, "dedup_group"])
    holdout = set(raw.loc[raw.annotation_role.notna(), "dedup_group"])
    visible = raw[raw.pool.eq("internship") & ~raw.dedup_group.isin(holdout)]
    require(len(visible) == len(ranker.entries), "工作台快照与清洗表不一致")
    population, eligible = set(), {}
    for entry, r in zip(ranker.entries, visible.itertuples(), strict=True):
        j = entry.raw
        require(j["url"] == r.url, "快照顺序变化，不能用行号回连")
        if r.dedup_group in blocked or not r.text_usable:
            continue
        population.add(r.dedup_group)
        if j["group"] not in excluded:
            eligible.setdefault(r.dedup_group, (j, r.job_id))
    rng = random.Random(SEED)
    used, assignments, counts = set(), [], {}
    for pid, patterns in PATTERNS.items():
        pools = [[], [], []]
        for group in sorted(eligible.keys() - used):
            j, _ = eligible[group]
            for i, pattern in enumerate(patterns):
                text = j["title"] if i < 2 else j["description"] + " " + j["requirements"]
                if re.search(pattern, text, re.I):
                    pools[i].append(group)
                    break
        counts[pid] = list(map(len, pools))
        chosen = []
        for n, pool in zip((4, 3, 3), pools, strict=True):
            require(len(pool) >= n, f"{pid} 该层候选不足，需另定方案")
            chosen.extend(rng.sample(pool, n))
        rng.shuffle(chosen)
        for group in chosen:
            j, job_id = eligible[group]
            used.add(group)
            assignments.append(dict(profile=pid, id=j["id"], group=group, job_id=job_id,
                                    key=f"R-{len(assignments)+1:02d}"))
    require(len(used) == 30 and not used & blocked, "评价组重复或与开发、类型评价重合")
    return assignments, dict(before_demo_exclusion=len(population), eligible=len(eligible),
                             strata_available=counts)


def blind_items(assignments, ranker):
    jobs = {entry.raw["id"]: entry.raw for entry in ranker.entries}
    return [dict(key=a["key"], profile=a["profile"],
                 **{k: jobs[a["id"]][k] for k in ("title", "location", "description", "requirements", "end")})
            for a in assignments]


def rankings(assignments, ranker, *, diagnostics=None, profiles=PROFILES):
    out = {}
    for pid, profile in profiles.items():
        by_id = {a["id"]: a["key"] for a in assignments if a["profile"] == pid}
        prefs = dict(profile, strategy="rule", mode="smart", source="campus")
        result = ranker.search(prefs.pop("resume"), prefs, [], limit=10, candidate_ids=set(by_id))
        jobs = result["jobs"]
        require(len(by_id) == len(jobs) == 10 and not result["experiment"].get("fallback"),
                "评价需要完整候选和可用模型")
        out[pid] = {method: [by_id[j["id"]] for j in sorted(jobs, key=lambda x: x["comparison"]["ranks"][method])]
                    for method in METHODS}
        if diagnostics is not None:
            # Capture the same inference pass without exposing scores to the blind page.
            for job in jobs:
                info = job["comparison"]
                diagnostics[by_id[job["id"]]] = {
                    name: info[name] for name in ("ranks", "minimum", "days", "penalty", "text", "shared")
                }
    return out


def context():
    """Pin the original review and AI reference to their recorded retrieval policy."""
    return desk_context(policy="v1")


def prepare(verify=False):
    return prepare_snapshot(*context(), verify=verify)


def prepare_snapshot(catalog, ranker, *, verify, diagnostics=None):
    """Verify the primary run before reusing the loaded ranker for an optional diagnostic."""
    demo = json.loads(DEMO.read_text(encoding="utf8"))
    require(catalog["snapshot"] == demo["snapshot"] and digest(BUNDLE) == demo["bundle_sha256"],
            "模型或岗位快照与演示不一致")
    assignments, population = sample(ranker, set(demo["demo_groups"]))
    items = blind_items(assignments, ranker)
    orders = rankings(assignments, ranker, diagnostics=diagnostics)
    data = dict(schema=SCHEMA, as_of=AS_OF.isoformat(), snapshot=catalog["snapshot"],
                seed=SEED, profiles=PROFILES, patterns=PATTERNS, sample=population,
                methods=METHODS, assignments=assignments, excluded_demo_groups=demo["demo_groups"],
                bundle=digest(BUNDLE), source=digest(DATA/"campus_jobs.parquet"),
                items_sha256=fingerprint(items), orders_sha256=fingerprint(orders),
                metrics="linear NDCG@5; first grade 2; explicit conflicts@5; no positive -> null")
    if MANIFEST.exists():
        require(fingerprint(json.loads(MANIFEST.read_text(encoding="utf8"))) == fingerprint(data),
                "原冻结清单与本次不同，请保留旧版并为新实验另起版本")
    elif verify:
        raise ValueError("尚未生成冻结清单")
    else:
        write_report(MANIFEST, data)
    token = fingerprint(data)
    html = REPORTS/"review.html"
    payload = dict(schema=SCHEMA, token=token, as_of=data["as_of"], profiles=PROFILES, items=items)
    rendered = review_protocol.render(review_protocol.payload(payload, create=not verify))
    if verify:
        require(html.read_text(encoding="utf8") == rendered, "盲评页和冻结清单不一致")
    else:
        html.write_text(rendered, encoding="utf8")
    print("已核对 3 份虚构档案、30 个独立组、6 种排序及 60 条岗位类型队列。", population)
    return token, items, orders


def validate(responses, token, items):
    require(isinstance(responses, dict) and responses.get("schema") == SCHEMA
            and responses.get("token") == token, "请使用本次冻结版本导出的答案")
    labels = responses.get("labels")
    require(isinstance(labels, list) and len(labels) == len(items), "请完整标注所有岗位后再评分")
    by_key = {}
    for row in labels:
        require(isinstance(row, dict), "答案格式错误")
        key = row.get("key")
        require(isinstance(key, str) and key not in by_key, "标注编号为空或重复")
        require(row.get("flagged", False) is False, f"{key} 仍需复核")
        grade = row.get("grade")
        require(type(grade) is int and grade in (0, 1, 2), f"{key} 缺少 0/1/2 相关性")
        require(type(row.get("conflict")) is bool and type(row.get("unknown")) is bool,
                f"{key} 请核对冲突及待确认条件")
        require(not row["conflict"] or grade == 0, f"{key} 明确硬冲突应标 0")
        require(isinstance(row.get("reason"), str) and row["reason"].strip(), f"{key} 请写明依据")
        require(isinstance(row.get("date"), str) and date.fromisoformat(row["date"]), f"{key} 日期错误")
        by_key[key] = row
    require(set(by_key) == {i["key"] for i in items}, "标注编号与清单不一致")
    return by_key


def metrics(labels, order):
    grades = [labels[k]["grade"] for k in order]

    def dcg(values):
        return sum(g/math.log2(i+2) for i, g in enumerate(values[:5]))

    ideal = dcg(sorted(grades, reverse=True))
    return dict(ndcg5=dcg(grades)/ideal if ideal else None,
                first_high=grades.index(2)+1 if 2 in grades else None,
                conflicts5=sum(labels[k]["conflict"] for k in order[:5]),
                unknown5=sum(labels[k]["unknown"] for k in order[:5]))


def evaluate_types(response, task, name, path):
    labels = review_protocol.validate_task(task, response, complete=True)
    campus = pd.read_parquet(DATA/"campus_jobs.parquet", columns=["annotation_id", "annotation_role"])
    role = campus.dropna(subset=["annotation_id"]).set_index("annotation_id").annotation_role.to_dict()
    results = {}
    for group, size in ([("dev", 15)] if name == "dev" else [("random", 30), ("challenge", 15)]):
        part = [i for i in task["items"] if role[i["key"]] == group]
        require(len(part) == size, "岗位类型分组与原计划不符")
        results[group] = {method: employment_rules.compare(part, labels, method)
                          for method in employment_rules.METHODS}
    out = REPORTS / f"employment-{name}-{digest(path)[:12]}.json"
    write_report(out, dict(stage=name, token=task["token"], labels_sha256=digest(path), results=results))
    print("开发诊断" if name == "dev" else "分组评价", out)


def evaluate(path):
    response = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(response, dict), "请选择完整的答案文件")
    # The original match-only exporter had neither a status nor a rubric field.
    legacy = response.get("schema") == SCHEMA and "status" not in response and "rubric" not in response
    require(legacy or response.get("status") == "final", "请选择已确认的答案文件")
    token, items, orders = prepare(True)
    _, tasks = review_protocol.load_page()
    for name in ("dev", "types"):
        if response.get("schema") == tasks[name]["schema"]:
            return evaluate_types(response, tasks[name], name, path)
    if not legacy:
        review_protocol.validate_task(tasks["match"], response, complete=True)
    labels = validate(response, token, items)
    results = {pid: {method: metrics(labels, order) for method, order in methods.items()}
               for pid, methods in orders.items()}
    out = REPORTS / f"campus-scores-{digest(path)[:12]}.json"
    write_report(out, dict(sample="3 × 10，仅固定候选重排", token=token, labels_sha256=digest(path),
                           results=results, orders=orders))
    print("独立评价结果", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--verify", action="store_true", help="只检查候选、排序及页面摘要")
    group.add_argument("--labels", type=Path, help="完整的独立人工标注 JSON")
    args = parser.parse_args()
    if args.labels:
        evaluate(args.labels)
    else:
        prepare(args.verify)
