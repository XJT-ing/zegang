"""Full-snapshot retrieval comparison. Unjudged jobs stay unjudged."""
import argparse
from collections import Counter
import json
from statistics import fmean

import numpy as np

from . import campus_review as campus, ai_review, semantic_study as sem
from .bge_vectors import encode, REVISION
from .model_io import REPORTS, digest
from workbench.__main__ import context
from workbench.conditions import task_text

FOLDER = REPORTS / "pool-v1"
FILE = FOLDER / "vectors.npz"
REPORT = FOLDER / "metrics.json"


def corpus(ranker):
    docs = {}
    for p, profile in campus.PROFILES.items():
        docs[p] = sem.PROMPT + profile["direction"] + "。" + task_text(profile["resume"])
    for entry in ranker.entries:
        j = entry.raw
        docs[j["id"]] = j["title"] + "。" + entry.model_description + "。" + task_text(j["requirements"])
    return docs


def embeddings(docs, rebuild, fetch, write):
    token = campus.fingerprint([REVISION, "CLS-L2-256", list(docs.items())])
    rows = None
    if FILE.exists():
        with np.load(FILE, allow_pickle=False) as fp:
            if str(fp["token"]) != token:
                raise ValueError("岗位文本变化，需要新的向量版本")
            rows = fp["rows"]
    if rebuild:
        fresh = encode(list(docs.values()), fetch=fetch)
        if rows is not None and not np.allclose(fresh, rows, atol=2e-5):
            raise ValueError("编码结果不一致")
        rows = fresh if rows is None else rows
    if rows is None:
        raise FileNotFoundError("首次生成请启用 --encode --write")
    if rows.shape != (len(docs), 512) or not np.allclose(np.linalg.norm(rows, axis=1), 1, atol=1e-5):
        raise ValueError("无效向量")
    if write and not FILE.exists():
        FOLDER.mkdir(exist_ok=True)
        with FILE.open("xb") as f:
            np.savez_compressed(f, token=token, rows=rows)
    return dict(zip(docs, rows, strict=True)), token


def rank_all(jobs, vectors, query):
    ix = {j["id"]: j for j in jobs}
    ids = sorted(ix, key=lambda i: int(i[1:]))
    def tier(k):
        return {"已过期": 2, "条件冲突": 1}.get(ix[k]["conditions"]["status"], 0)
    sims = {k: round(float(vectors[k].astype(float) @ query.astype(float)), 7) for k in ids}
    orders = {m: sorted(ids, key=lambda k: ix[k]["comparison"]["ranks"][m]) for m in ("rule", "shared", "blend")}
    orders["bge_raw"] = sorted(ids, key=lambda k: -sims[k])
    orders["bge"] = sorted(ids, key=lambda k: (tier(k), -sims[k]))
    for name, methods in (("rule_history", ("rule", "shared")), ("rule_semantic", ("rule", "bge")),
                          ("all", ("rule", "shared", "bge"))):
        total = Counter()
        for method in methods:
            total.update({key: 1 / (60 + rank) for rank, key in enumerate(orders[method], 1)})
        orders[name] = sorted(ids, key=lambda k: (tier(k), -total[k]))
    return orders


def evaluate(ranker, catalog, vectors, token):
    frozen = json.loads(campus.MANIFEST.read_text(encoding="utf8"))
    if catalog["snapshot"] != frozen["snapshot"] or campus.PROFILES != frozen["profiles"]:
        raise ValueError("档案或快照已变化")
    groups = {j.raw["id"]: j.raw["group"] for j in ranker.entries}
    profiles = {}
    for pid, profile in campus.PROFILES.items():
        prefs = dict(profile, strategy="rule", source="campus", mode="smart")
        rows = ranker.search(prefs.pop("resume"), prefs, [], limit=len(groups))["jobs"]
        ix = {j["id"]: j for j in rows}
        if len(ix) != catalog["groups"] or len({groups[k] for k in ix}) != len(ix):
            raise ValueError("候选数或去重组异常")
        orders = rank_all(rows, vectors, vectors[pid])
        profiles[pid] = (ix, orders)
    _, tasks = ai_review.blind.load_page()
    protocol, tables = ai_review.load_reference(tasks)
    if protocol["tasks"]["match"] != campus.fingerprint(frozen):
        raise ValueError("评价与快照版本不一致")
    output = {}
    for pid, (ix, orders) in profiles.items():
        # Group retrieval only. Different duplicate representatives do not inherit grades.
        assigned = {groups[x["id"]]: x["key"] for x in frozen["assignments"] if x["profile"] == pid}
        relevant = {g for g, key in assigned.items() if tables["match"][key]["grade"] > 0}
        stats = {}
        for m, order in orders.items():
            ranks = {groups[k]: i for i, k in enumerate(order, 1)}
            stats[m] = dict(top20=order[:20], known_positive_ranks={assigned[g]: ranks[g] for g in sorted(relevant)},
                            hits20=sum(ranks[g] <= 20 for g in relevant),
                            hits100=sum(ranks[g] <= 100 for g in relevant),
                            assessed_groups20=sum(groups[k] in assigned for k in order[:20]),
                            rule_conflicts20=sum(ix[k]["conditions"]["status"] in ("条件冲突", "已过期") for k in order[:20]),
                            companies20=len({ix[k]["company"] for k in order[:20]}),
                            overlap_rule20=len(set(order[:20]) & set(orders["rule"][:20])))
        output[pid] = dict(known=len(relevant), methods=stats)
    summary = {}
    for name in output["A"]["methods"]:
        metrics = [d["methods"][name] for d in output.values()]
        summary[name] = {k: sum(r[k] for r in metrics) for k in ("hits20", "hits100", "assessed_groups20", "rule_conflicts20")}
        summary[name].update({k: round(fmean(r[k] for r in metrics), 3) for k in ("companies20", "overlap_rule20")})
    return dict(schema="pool-v1", snapshot=catalog["snapshot"], as_of=frozen["as_of"], model=REVISION,
                candidates=digest(campus.MANIFEST), vectors_token=token, profiles=output,
                groups=catalog["groups"], known=sum(d["known"] for d in output.values()), summary=summary,
                note="Known positive group recovery only. Unjudged groups are not negatives.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--encode", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    opt = ap.add_mutually_exclusive_group()
    opt.add_argument("--write", action="store_true")
    opt.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    catalog, ranker = context()
    docs = corpus(ranker)
    print("正在核对或编码", len(docs), "条输入", flush=True)
    vectors, token = embeddings(docs, args.encode, args.fetch, args.write)
    result = evaluate(ranker, catalog, vectors, token)
    if args.write and not REPORT.exists():
        with REPORT.open("x", encoding="utf8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False, allow_nan=False)
    if args.verify or args.write:
        if result != json.loads(REPORT.read_text(encoding="utf8")):
            raise ValueError("全库结果变化，拒绝覆盖")
    print(result["groups"], result["known"], result["summary"])


if __name__ == "__main__":
    main()
