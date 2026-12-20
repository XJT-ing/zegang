"""Frozen 3 x 10 reranking only. No user data, fitting or online model calls."""
import argparse
import json
from statistics import fmean

import numpy as np

from . import ai_review as ai, campus_review as campus, condition_study
from .bge_vectors import ASSETS, REPO, REVISION, encode
from .build_job_preview import load_snapshot
from .model_io import REPORTS, digest
from workbench.conditions import task_text

OUT = REPORTS / "semantic-v1"
VECTORS = OUT / "embeddings.npz"
REPORT = OUT / "metrics.json"
PROMPT = "为这个句子生成表示以用于检索相关文章："


def inputs():
    manifest = json.loads(campus.MANIFEST.read_text(encoding="utf8"))
    snapshot = load_snapshot()
    study = json.loads(condition_study.OUTPUT.read_text(encoding="utf8"))
    if study["candidates"] != digest(campus.MANIFEST) or study["snapshot"] != snapshot["snapshot"]:
        raise ValueError("清单或快照变化，请另开版本")
    profiles = manifest["profiles"]
    texts = {p: PROMPT + data["direction"] + "。" + task_text(data["resume"])
             for p, data in profiles.items()}
    candidates = {p: [] for p in profiles}
    original = []
    for row in manifest["assignments"]:
        j = snapshot["jobs"][int(row["id"][1:])]
        title, desc, need = j[2], j[7], j[8]
        original.append(dict(key=row["key"], profile=row["profile"], title=title, description=desc,
                             requirements=need, location=j[3], end=j[6]))
        texts[row["key"]] = f"{title}。{task_text(desc)}。{task_text(need)}"
        candidates[row["profile"]].append((int(row["id"][1:]), row["key"]))
    if campus.fingerprint(original) != manifest["items_sha256"] or len(texts) != 33:
        raise ValueError("原始候选材料发生变化")
    return texts, {p: [key for _, key in sorted(pairs)] for p, pairs in candidates.items()}, study


def vectors(texts, *, rebuild=False, fetch=False, save=False):
    token = campus.fingerprint(dict(texts=list(texts.items()), model=REVISION, limit=256, pool="CLS-L2"))
    matrix = None
    if VECTORS.exists():
        with np.load(VECTORS, allow_pickle=False) as f:
            if str(f["token"]) != token:
                raise ValueError("向量输入摘要不符，拒绝复用")
            matrix = f["vectors"]
    if rebuild:
        fresh = encode(list(texts.values()), fetch=fetch)
        if matrix is not None and not np.allclose(matrix, fresh, atol=2e-5, rtol=1e-5):
            raise ValueError("编码结果与已存向量存在差异，请新建版本")
        if matrix is None:
            matrix = fresh
    if matrix is None:
        raise FileNotFoundError("未生成语义向量，请用 --encode 和 --write 首次生成。")
    if matrix.shape != (33, 512) or not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=1e-5):
        raise ValueError("向量维度或归一化异常")
    if save and not VECTORS.exists():
        OUT.mkdir(exist_ok=True)
        with VECTORS.open("xb") as f:
            np.savez_compressed(f, token=token, vectors=matrix)
    return dict(zip(texts, matrix, strict=True)), token


def orderings(keys, cosine, rule, blocked):
    if set(keys) != set(rule) or len(keys) != 10 or len(rule) != 10:
        raise ValueError("候选范围不一致")
    raw = sorted(keys, key=lambda k: -cosine[k])
    guarded = sorted(raw, key=lambda k: k in blocked)
    # Rank starts at 1. Only the two input rankings are used, never judgments.
    rrf = {k: 1 / (61 + rule.index(k)) + 1 / (61 + guarded.index(k)) for k in keys}
    fused = sorted(keys, key=lambda k: (k in blocked, -rrf[k]))
    return dict(rule=rule, bge=raw, bge_guard=guarded, rrf=fused)


def evaluate(data, token, candidates, study):
    base = study["rankings"]["v2"]
    orders, scores, by_profile = {}, {}, {}
    for pid, keys in candidates.items():
        sim = {k: round(float(data[k].astype(float) @ data[pid].astype(float)), 8) for k in keys}
        scores[pid] = sim
        orders[pid] = orderings(keys, sim, base["orders"][pid]["rule"], set(base["blocked"]))
    # Read only the saved AI reference after the rankings have been fixed.
    _, tasks = ai.blind.load_page()
    protocol, tables = ai.load_reference(tasks)
    for pid, methods in orders.items():
        by_profile[pid] = {m: campus.metrics(tables["match"], order) for m, order in methods.items()}
    overall = {}
    for method in orders["A"]:
        rows = [v[method] for v in by_profile.values()]
        overall[method] = dict(ndcg5=fmean(r["ndcg5"] for r in rows),
                               conflicts5=sum(r["conflicts5"] for r in rows),
                               unknown5=sum(r["unknown5"] for r in rows),
                               first_high=[r["first_high"] for r in rows])
    if abs(overall["rule"]["ndcg5"] - base["overall"]["rule"]["ndcg5"]) > 1e-10:
        raise ValueError("规则参照不一致")
    return dict(schema="semantic-v1", exploratory=True, reference=ai.SOURCE, independent_human=False,
                source=REPO, revision=REVISION, assets={k: v[1] for k, v in ASSETS.items()},
                inputs_sha256=token, rule_sha256=digest(condition_study.OUTPUT),
                reference_sha256=protocol["file_sha256"]["match.jsonl"], dimensions=512, truncation=256,
                pooling="CLS-L2", fusion="RRF(rule, bge_guard) k=60; hard conflicts last",
                similarity=scores, orders=orders, by_profile=by_profile, overall=overall)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--encode", action="store_true", help="使用本机 ONNX 模型重新计算向量")
    parser.add_argument("--fetch", action="store_true", help="仅下载指定版本的公开模型到专用临时目录")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true")
    group.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.fetch and not args.encode:
        parser.error("--fetch 仅与 --encode 同用")
    texts, candidates, study = inputs()
    data, token = vectors(texts, rebuild=args.encode, fetch=args.fetch, save=args.write)
    report = evaluate(data, token, candidates, study)
    if args.write and not REPORT.exists():
        with REPORT.open("x", encoding="utf8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
    if args.verify or args.write:
        if json.loads(REPORT.read_text(encoding="utf8")) != report:
            raise ValueError("语义对照结果发生变化，请新建版本")
    for name, row in report["overall"].items():
        print(name, f"NDCG@5={row['ndcg5']:.4f}", "冲突", row["conflicts5"], "首个高相关名次", row["first_high"])


if __name__ == "__main__":
    main()
