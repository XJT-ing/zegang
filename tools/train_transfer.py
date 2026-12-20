"""Train on the fixed historical training users. Validation only, no test scoring."""
import argparse
from collections import Counter
import json
from time import perf_counter

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score
from threadpoolctl import threadpool_limits

from . import eda_features as F
from . import eda_evaluate as E
from .build_job_preview import load_snapshot
from .model_io import (REPORTS, check_scores, digest, linear_params, package, save_bundle,
                       versions, write_report)
from workbench.transfer import (BUNDLE, PLANS, POLICY, SCHEMA, Posting, Profile,
                                SharedRanker, columns, features, fit_vocabulary)

KEYS = ["user_id", "jd_no"]


def inputs():
    pairs, users, jobs = F.load_inputs()
    n = int(pairs.split.eq("train").sum())
    if not pairs.split.iloc[:n].eq("train").all():
        raise ValueError("训练分区必须连续")
    ui, ji = users.index.get_indexer(pairs.user_id), jobs.index.get_indexer(pairs.jd_no)
    if min(ui.min(), ji.min()) < 0 or np.intersect1d(ui[:n], ui[n:]).size:
        raise ValueError("关联键错误或同一用户跨分区")
    labels = pd.read_parquet(F.DATA / "pairs.parquet", columns=KEYS + ["delivered"],
                             filters=[("split", "in", ["train", "validation"])])
    labels = pairs.merge(labels, on=KEYS, how="left", validate="one_to_one", sort=False)
    if labels.delivered.isna().any() or len(labels) != len(pairs):
        raise ValueError("投递标签未正确关联")
    people = [Profile(" ".join(r), e or "", frozenset(c), d) for r, e, c, d in
              users[["desired_roles", "experience", "desired_cities", "degree"]].itertuples(index=False, name=None)]
    postings = [Posting(t or "", b or "", frozenset([c]) if c else frozenset(), d) for t, b, c, d in
                jobs[["jd_title", "job_description", "city", "min_edu_level"]].itertuples(index=False, name=None)]
    return pairs, n, ui, ji, people, postings, labels.delivered.to_numpy(int)


def coverage(vectorizer, docs):
    words = vectorizer.vocabulary_.keys()
    analyzer = vectorizer.build_analyzer()
    ratios = []
    for text in docs:
        tokens = set(analyzer(text))
        if tokens:
            ratios.append(len(tokens & words)/len(tokens))
    return dict(n=len(ratios), zero=ratios.count(0.), median=float(np.median(ratios)))


def inspect_vocabulary(vectorizer, jobs, train_ids, val_ids):
    campus = load_snapshot()
    pool = [Posting(row[2], row[7], frozenset(), None) for row in campus["jobs"]]
    out = {"snapshot": campus["snapshot"], "records": len(pool)}
    for name, sample in [("validation", [jobs[j] for j in val_ids]),
                         ("new_id", [jobs[j] for j in np.setdiff1d(val_ids, train_ids)]),
                         ("campus", pool)]:
        out[name] = {"title": coverage(vectorizer, (F.normalize(j.title) for j in sample)),
                     "body96": coverage(vectorizer, (F.normalize(j.description)[:96] for j in sample))}
    return out


def compare(y, parts, predictions, seen, baseline):
    scores = {**predictions, "B2": baseline.B2.to_numpy(), "R": baseline.R.to_numpy()}
    rows, ranks = {}, {}
    for name, p in scores.items():
        m = E.top_metrics(y, p, parts)
        ranks[name] = m[:, 0]
        rows[name] = dict(ap=average_precision_score(y, p), auc=roc_auc_score(y, p),
                          ndcg=m[:, 0].mean(), recall=m[:, 1].mean(), hits=m[:, 2].mean(),
                          users=len(m), new_id_ap=average_precision_score(y[~seen], p[~seen]))
        if name in PLANS:
            rows[name]["classification"] = E.threshold(y, p)
        print(name, f"AP={rows[name]['ap']:.6f} NDCG@10={rows[name]['ndcg']:.6f}", flush=True)
    tests = {a+"_vs_"+b: E.diff(ranks[a], ranks[b]) for a, b in [
        ("S4", "B2"), ("S5", "S4"), ("S7", "S4"), ("S8", "S5"), ("S8", "S4"),
        ("S8", "B2"), ("R", "S8"), ("routed", "S4")]}
    active = [ix for ix in parts if y[ix].any()]
    delta = ranks["S8"] - ranks["S4"]
    examples = []
    for side in (1, -1):
        i = next(i for i in np.argsort(-side*delta) if 30 <= len(y[active[i]]) <= 200)
        ix = active[i]
        cases = dict(candidates=len(y[ix]), positives=int(y[ix].sum()))
        for name in ("S4", "S8"):
            p = scores[name][ix]
            top = np.argsort(-p, kind="stable")[:10]
            cases[name] = dict(ndcg=ranks[name][i], top10_observed=y[ix][top].tolist(),
                               unique_top10=len(np.unique(p[top])))
        examples.append(cases)
    return rows, tests, examples


def replay(model, people, jobs, ui, ji, parts, expected, val_x=None):
    # Re-transform all 674 users from their own fields and candidates, like the UI.
    observed = {key: np.empty(len(ui)) for key in expected}
    choices = Counter()
    for ix in parts:
        p = people[ui[ix.start]]
        if not p.intent:
            raise ValueError("历史验证意向缺失，需要重新定义对照人群")
        choices[p.plan] += 1
        x, single = model.one(p, [jobs[j] for j in ji[ix]])
        if val_x is not None:
            np.testing.assert_allclose(x, val_x[ix], rtol=0, atol=1e-6)
        for name in expected:
            if name == "routed":
                observed[name][ix] = single[p.plan]
            else:
                observed[name][ix] = single[name] if name in single else model.predict(name, x)
    checks = {k: check_scores(v, observed[k], parts) for k, v in expected.items()}
    return checks, dict(choices)


def source_hashes():
    return {name: digest(F.DATA / name) for name in
            ("audit.json", "user_split.parquet", "users.parquet", "jobs.parquet", "pairs.parquet")}


def run(verify=False):
    pairs, n, ui, ji, people, jobs, y = inputs()
    parts = E.slices(ui[n:])
    val = pairs.iloc[n:][KEYS].reset_index(drop=True)
    baseline = pd.read_parquet(F.OUT / "validation_scores.parquet", columns=KEYS+["B2", "R"])
    pd.testing.assert_frame_equal(baseline[KEYS], val)
    path = REPORTS / "scores.parquet"
    if verify:
        report = json.loads((REPORTS/"validation.json").read_text(encoding="utf8"))
        if (digest(BUNDLE) != report["bundle_sha256"] or source_hashes() != report["inputs"]
                or digest(path) != report["scores_sha256"]):
            raise ValueError("模型、数据或历史验证打分文件摘要发生变化")
        saved = pd.read_parquet(path)
        pd.testing.assert_frame_equal(saved[KEYS], val)
        checks, _ = replay(SharedRanker(), people, jobs, ui[n:], ji[n:], parts,
                           {k: saved[k].to_numpy() for k in [*PLANS, "routed"]})
        print("已从原始字段逐人回放", checks)
        return

    tu, tj = np.unique(ui[:n]), np.unique(ji[:n])
    if (len(tu), len(tj)) != (3146, 193412):
        raise ValueError("训练语料边界异常")
    start = perf_counter()
    vectorizer = fit_vocabulary([people[i] for i in tu], [jobs[j] for j in tj])
    x = features(vectorizer, people, jobs, ui, ji, verbose=True)
    known = np.isfinite(x[:n, 4])
    city_mean = float(x[:n, 4][known].mean(dtype=float))
    x[np.isnan(x[:, 4]), 4] = city_mean
    if not np.isfinite(x).all():
        raise ValueError("特征含非有限数值")
    seconds = {"features": round(perf_counter()-start, 3)}
    models, pred = {}, {}
    for name, names in PLANS.items():
        start = perf_counter()
        z = columns(x, name)
        scaler, clf = E.fit_linear(z[:n], y[:n])
        seconds[name] = round(perf_counter()-start, 3)
        pred[name] = clf.predict_proba(scaler.transform(z[n:]))[:, 1]
        models[name] = linear_params(names, scaler, clf)
        models[name]["classification"] = E.threshold(y[n:], pred[name])
    pred["routed"] = np.array([pred[people[u].plan][i] for i, u in enumerate(ui[n:])])
    hashes = source_hashes()
    save_bundle(BUNDLE, package(SCHEMA, vectorizer, models, policy=POLICY, city_mean=city_mean,
                                 inputs=hashes, target="delivered", training_pairs=n,
                                 threshold_rule="validation max F1, lowest threshold on ties, >="))
    model = SharedRanker()
    print("逐人回放全部验证候选…", flush=True)
    checks, routes = replay(model, people, jobs, ui[n:], ji[n:], parts, pred, x[n:])
    batch = {name: check_scores(pred[name], model.predict(name, x[n:]), parts) for name in PLANS}
    seen = np.isin(ji[n:], tj)
    rows, tests, examples = compare(y[n:], parts, pred, seen, baseline)
    vocab = inspect_vocabulary(model.vectorizer, jobs, tj, np.unique(ji[n:]))
    REPORTS.mkdir(parents=True, exist_ok=True)
    val.assign(**pred).to_parquet(path, index=False, compression="zstd")
    write_report(REPORTS/"validation.json", dict(schema=SCHEMA, inputs=hashes, versions=versions(),
                 bundle_sha256=digest(BUNDLE), scores_sha256=digest(path), validation=rows,
                 training=dict(pairs=n, users=len(tu), jobs=len(tj), positives=y[:n].sum(),
                               city_unknown=int((~known).sum()), city_mean=city_mean),
                 candidates=dict(pairs=len(val), users=len(parts), positives=y[n:].sum(),
                                 new_id=int((~seen).sum()), routed_users=routes),
                 vocabulary_size=len(vectorizer.vocabulary_), coverage=vocab, plans=PLANS, policy=POLICY,
                 models={k: dict(columns=v["columns"], weights=v["weights"], intercept=v["intercept"])
                         for k, v in models.items()}, paired=tests, examples=examples,
                 batch_reload=batch, per_user_reload=checks, seconds=seconds))
    print("S8 vs S4", tests["S8_vs_S4"], "\n校园覆盖", vocab["campus"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="不拟合，只从原始字段逐人重放")
    with threadpool_limits(limits=2):
        run(parser.parse_args().verify)
