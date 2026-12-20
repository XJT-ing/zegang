"""Project only the two experience terms of the trained S4 model onto current public job facts."""
from collections import Counter
from datetime import datetime
import json
import re

import numpy as np

from tools.eda_features import normalize
from tools.market_snapshot import CURRENT, read_snapshot, dictionary, CHINA
from workbench.transfer import SharedRanker, Posting, Profile


def project(jobs, model):
    """Each coefficient belongs to an n-gram of a listed title/body. No original training documents."""
    p = model.models["S4"]
    names = p["columns"]
    coef = p["weights"] / p["scale"]
    title_weight = float(coef[names.index("exp_title")])
    body_weight = float(coef[names.index("exp_body96")])
    v = model.vectorizer
    titles = v.transform([normalize(j["title"]) for j in jobs])
    bodies = v.transform([normalize(j["description"])[:96] for j in jobs])
    matrix = (title_weight*titles + body_weight*bodies).multiply(v.idf_).tocsr()
    terms = v.get_feature_names_out()
    sparse = []
    for row in matrix:
        sparse.append({terms[i]:round(float(x), 9) for i, x in zip(row.indices, row.data, strict=True)})
    return dict(version=model.version, fields=["exp_title", "exp_body96"], rows=sparse)


def public_feed(path=CURRENT):
    snap = read_snapshot(path)
    jobs = snap["jobs"]
    return dict(scope=snap["scope"], as_of=snap["as_of"], ttl=snap["ttl"], version=snap["version"],
                jobs=jobs, dictionary=dictionary(), model=project(jobs, SharedRanker()))


def evaluate(doc):
    from tools.campus_review import PROFILES
    model = SharedRanker()
    jobs = doc["jobs"]
    postings = [Posting(j["title"], j["description"], frozenset(), None) for j in jobs]
    projection = doc["model"]["rows"]
    errors = []
    results = {}
    for name, profile in PROFILES.items():
        text = normalize(profile["resume"])
        _, pred = model.one(Profile("",text,frozenset(),None), postings)
        features = Counter(model.vectorizer.build_analyzer()(text))
        q = {g: 1+np.log(n) for g,n in features.items()}
        raw = np.array([sum(w*q.get(g,0) for g,w in row.items()) for row in projection])
        baseline = np.log(pred["S4"]/(1-pred["S4"]))
        # Omitted query norm and centering/intercept are the same for every job.
        token_ids = model.vectorizer.vocabulary_
        idfs = model.vectorizer.idf_
        length = np.linalg.norm([w*idfs[token_ids[g]] for g,w in q.items() if g in token_ids])
        p = model.models["S4"]
        blank = p["intercept"] - np.sum((p["mean"]/p["scale"])*p["weights"])
        error = np.max(np.abs(baseline - (blank+raw/(length or 1))))
        errors.append(float(error))
        top = np.argsort(-raw, kind="stable")[:10]
        ref = np.argsort(-baseline, kind="stable")[:10]
        results[name] = dict(overlap10=len(set(top)&set(ref)), max_logit_difference=float(error))
    if max(errors) > 1e-5:
        raise ValueError("S4 投影与原模型不一致")
    return dict(version=doc["version"], model=doc["model"]["version"], jobs=len(jobs), profiles=results)


if __name__ == "__main__":
    print(json.dumps(evaluate(public_feed()), ensure_ascii=False, indent=2))
