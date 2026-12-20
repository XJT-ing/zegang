"""Re-fit, archive and audit the legacy experiments without rewriting their outputs."""
import argparse
import json
from time import perf_counter

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score
from threadpoolctl import threadpool_limits

from . import eda_features as F
from . import eda_evaluate as E
from .model_io import (MODELS, REPORTS, check_scores, digest, linear_params, load_bundle,
                       package, predict_linear, save_bundle, write_report)

SCHEMA = "history-v1"
BUNDLE = MODELS / (SCHEMA + ".json.gz")
KEYS = ["user_id", "jd_no"]
TEXT = E.colnames(E.BASE)
PLANS = {"B2": TEXT, "E1_no_role": TEXT + ["city_match"] + F.GROUPS["education"],
         "R": E.colnames(E.BASE + E.REL), "ALL": E.colnames(E.FULL)}
TARGETS = {"TREE": "delivered", "J": "joint_positive", "Q": "satisfied_given_delivery"}


def fit_archive(tr, va):
    vocabulary = pd.read_parquet(F.OUT / "vocabulary.parquet")
    # Save the original training vocabulary. The independent audit below fits
    # it again from training fields and compares all terms and IDFs.
    vectorizer = F.new_vectorizer().set_params(vocabulary=vocabulary.term.tolist())
    vectorizer.idf_ = vocabulary.idf.to_numpy(dtype=np.float32)
    y = tr.delivered.to_numpy(int)
    models, scores, durations = {}, {}, {}
    for name, cols in PLANS.items():
        start = perf_counter()
        scaler, clf = E.fit_linear(tr[cols], y)
        durations[name] = round(perf_counter() - start, 3)
        scores[name] = clf.predict_proba(scaler.transform(va[cols]))[:, 1]
        models[name] = linear_params(cols, scaler, clf)
    for name, target in TARGETS.items():
        sample = tr.loc[y == 1] if name == "Q" else tr
        cols = PLANS["ALL"]
        start = perf_counter()
        scores[name], clf = E.fit(sample[cols], sample[target].to_numpy(int), va[cols], tree=True)
        durations[name] = round(perf_counter() - start, 3)
        models[name] = dict(columns=cols, target=target, train_rows=len(sample),
                            booster=clf.booster_.model_to_string())
    for name in ("B2", "R", "TREE"):
        models[name]["classification"] = E.threshold(va.delivered.to_numpy(int), scores[name])
    files = [F.OUT / f"{k}.parquet" for k in ("train", "validation", "vocabulary", "validation_scores")]
    data = package(SCHEMA, vectorizer, models,
                   threshold_rule="validation max F1, first (lowest) threshold on ties; score >= threshold",
                   train_rate=float(y.mean()), degree=F.DEGREE, years=F.YEARS,
                   pay={k: [lo, hi if np.isfinite(hi) else None] for k, (lo, hi) in F.PAY.items()},
                   title="jd_title + space + jd_sub_type", body_chars=96,
                   missing="zero + explicit unknown flags per eda_features.numeric_features",
                   sha256={p.name: digest(p) for p in files})
    save_bundle(BUNDLE, data)
    return scores, durations


def raw_validation(vectorizer, va):
    pairs, users, jobs = F.load_inputs()
    train = pairs.loc[pairs.split.eq("train")]
    u = users.loc[train.user_id.unique()]
    j = jobs.loc[train.jd_no.unique()]

    def titles(frame):
        return [F.normalize(f"{x} {y or ''}") for x, y in zip(frame.jd_title, frame.jd_sub_type)]

    fitted = F.new_vectorizer().fit([F.normalize(" ".join(v)) for v in u.desired_roles] +
                                     [F.normalize(s) for s in u.experience] + titles(j))
    np.testing.assert_array_equal(fitted.get_feature_names_out(), vectorizer.get_feature_names_out())
    np.testing.assert_allclose(fitted.idf_, vectorizer.idf_, rtol=0, atol=1e-6)
    pd.testing.assert_frame_equal(pairs.loc[pairs.split.eq("validation"), KEYS].reset_index(drop=True),
                                  va[KEYS])
    u = users.loc[va.user_id.unique()]
    j = jobs.loc[va.jd_no.unique()]
    ui, ji = u.index.get_indexer(va.user_id), j.index.get_indexer(va.jd_no)
    values = F.paired_cosines(vectorizer, [F.normalize(" ".join(v)) for v in u.desired_roles],
                              [F.normalize(s) for s in u.experience], titles(j),
                              j.job_description.to_numpy(), ui, ji)
    values.update(F.numeric_features(u, j, ui, ji))
    table = pd.DataFrame(values, dtype="float32").fillna(0)[PLANS["ALL"]]
    np.testing.assert_allclose(table, va[table.columns], rtol=0, atol=1e-6)
    return table


def predict(data, frame):
    scores = {"B0": np.full(len(frame), data["train_rate"])}
    for name, params in data["models"].items():
        x = frame[params["columns"]]
        if name in TARGETS:
            scores[name] = lgb.Booster(model_str=params["booster"]).predict(x, num_threads=2)
        else:
            scores[name] = predict_linear(params, x.to_numpy())
    scores["DxQ"] = scores["TREE"] * scores["Q"]
    return scores


def sensitivity(va, scores):
    flags = pd.read_parquet(F.DATA / "pairs.parquet", columns=KEYS + ["conflicting_flags"],
                            filters=[("split", "=", "validation")])
    keep = ~va[KEYS].merge(flags, on=KEYS, validate="one_to_one", how="left").conflicting_flags.to_numpy(bool)
    parts = E.slices(va.user_id.to_numpy()[keep])
    y = va.delivered.to_numpy(int)[keep]
    ranks = {k: E.top_metrics(y, scores[k][keep], parts)[:, 0] for k in ("B2", "R")}
    return dict(pairs=len(y), removed=len(va)-len(y), positive=int(y.sum()), users=len(parts),
                B2=ranks["B2"].mean(), R=ranks["R"].mean(), paired=E.diff(ranks["R"], ranks["B2"]))


def run(verify=False):
    va = E.load("validation")
    parts = E.slices(va.user_id.to_numpy())
    y, joint = va.delivered.to_numpy(int), va.joint_positive.to_numpy(int)
    saved = pd.read_parquet(F.OUT / "validation_scores.parquet")
    pd.testing.assert_frame_equal(saved[KEYS], va[KEYS])
    legacy = json.loads((E.RESULTS / "validation.json").read_text(encoding="utf8"))
    refs = {r["model"]: r for r in legacy["experiments"]}
    refs["E1_no_role"] = legacy["plan"]["E1_no_role"]
    predictions, durations = {}, {}
    if not verify:
        tr = E.load("train")
        if not set(tr.user_id).isdisjoint(va.user_id):
            raise ValueError("训练与验证用户重叠")
        predictions, durations = fit_archive(tr, va)
    data, vectorizer = load_bundle(BUNDLE, SCHEMA)
    for name, value in data["sha256"].items():
        if digest(F.OUT / name) != value:
            raise ValueError(f"历史输入摘要发生变化 {name}")
    print("回放验证集原始字段，核对训练词表及完整 35 列…", flush=True)
    raw = raw_validation(vectorizer, va)
    scores = predict(data, raw)
    reload_checks = {k: check_scores(p, scores[k], parts) for k, p in predictions.items()}
    saved_checks = {k: check_scores(saved[k].to_numpy(), scores[k.removeprefix("feedback_")], parts)
                    for k in saved.columns[2:]}
    results = {}
    for name in ("B0", *PLANS, "TREE", "J", "DxQ"):
        label = joint if name in ("J", "DxQ") else y
        pred = scores[name]
        metrics = E.top_metrics(label, pred, parts)
        row = dict(ap=average_precision_score(label, pred), ndcg=metrics[:, 0].mean(),
                   recall=metrics[:, 1].mean(), users=len(metrics), hits=metrics[:, 2].mean())
        expected = refs.get(name) or next(r for r in legacy["joint"] if r["method"] == name)
        for key in ("ap", "ndcg", "recall"):
            np.testing.assert_allclose(row[key], expected[key], rtol=0, atol=1e-6)
        if name in legacy["thresholds"]:
            row["classification"] = data["models"][name]["classification"]
            for key, value in legacy["thresholds"][name].items():
                np.testing.assert_allclose(row["classification"][key], value, rtol=0, atol=1e-6)
        print(name, f"AP {row['ap']:.6f} NDCG {row['ndcg']:.6f}", flush=True)
        results[name] = row
    extra = sensitivity(va, scores)
    print("去除行为标志变化记录后的敏感性检查", extra)
    if not verify:
        write_report(REPORTS / "history.json", dict(schema=SCHEMA, bundle_sha256=digest(BUNDLE),
                     pairs=len(va), users=len(parts), vocabulary=len(vectorizer.vocabulary_),
                     validation=results, reload=reload_checks, vs_saved=saved_checks,
                     no_conflicting_flags=extra, fit_seconds_including_tree_prediction=durations,
                     versions=data["versions"], inputs=data["sha256"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="仅回放，保留已有模型包与汇总")
    with threadpool_limits(limits=2):
        run(parser.parse_args().verify)
