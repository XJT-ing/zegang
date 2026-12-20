"""Versioned numeric model parameters. No Python object deserialization."""
import gzip
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform

import numpy as np
from scipy.special import expit

from .eda_features import ROOT, new_vectorizer

MODELS = ROOT / "models"
REPORTS = ROOT / "results" / "transfer"
VECTORIZER = dict(analyzer="char", ngram_range=[2, 3], lowercase=False, min_df=3,
                  max_features=60000, sublinear_tf=True, dtype="float32", norm="l2",
                  smooth_idf=True, normalization="NFKC-lower-space-pipe-v1")


def versions():
    return {"python": platform.python_version(), **{k: version(k) for k in
            ("numpy", "scipy", "pandas", "pyarrow", "scikit-learn", "lightgbm")}}


def digest(path):
    h = sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_report(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2,
                               default=lambda x: x.item()) + "\n", encoding="utf8")


def save_bundle(path, data):
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True,
                     separators=(",", ":"), default=lambda x: x.item()).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(raw, mtime=0))


def load_bundle(path, schema):
    data = json.loads(gzip.decompress(path.read_bytes()))
    if data["schema"] != schema or data["vectorizer"] != VECTORIZER:
        raise ValueError("模型或向量器版本不兼容")
    if data["versions"]["scikit-learn"] != version("scikit-learn"):
        raise ValueError("scikit-learn 版本不符，请在 jobmatch 环境重训")
    terms, idf = data.pop("terms"), np.asarray(data.pop("idf"), dtype=np.float32)
    if (not terms or len(set(terms)) != len(terms) or idf.shape != (len(terms),)
            or not np.isfinite(idf).all() or (idf < 1).any()):
        raise ValueError("无效的词表或 IDF")
    vectorizer = new_vectorizer()
    vectorizer.set_params(vocabulary={term: i for i, term in enumerate(terms)})
    vectorizer.idf_ = idf
    return data, vectorizer


def package(schema, vectorizer, models, **metadata):
    return dict(schema=schema, versions=versions(), vectorizer=VECTORIZER,
                terms=vectorizer.get_feature_names_out().tolist(), idf=vectorizer.idf_.tolist(),
                models=models, **metadata)


def linear_params(columns, scaler, model):
    return dict(columns=list(columns), mean=scaler.mean_.tolist(), scale=scaler.scale_.tolist(),
                weights=model.coef_[0].tolist(), intercept=float(model.intercept_[0]),
                solver="lbfgs", C=1, max_iter=400, tol=1e-7)


def components(params, x):
    # Mirror StandardScaler's two in-place float32 operations. The sum of
    # contributions plus intercept is a logit, not a probability or a rank.
    z = np.asarray(x, dtype=np.float32).copy()
    z -= np.asarray(params["mean"], dtype=z.dtype)
    z /= np.asarray(params["scale"], dtype=z.dtype)
    return z * np.asarray(params["weights"])


def predict_linear(params, x):
    return expit(components(params, x).sum(axis=1) + params["intercept"])


def check_scores(expected, actual, parts, tolerance=1e-6):
    error = float(np.max(np.abs(expected - actual)))
    if not np.isfinite(error) or error > tolerance:
        raise ValueError(f"回放分数最大误差 {error} 超过 {tolerance}")
    changed = sum(not np.array_equal(np.argsort(-expected[ix], kind="stable")[:10],
                                      np.argsort(-actual[ix], kind="stable")[:10]) for ix in parts)
    if changed:
        raise ValueError(f"{changed} 人的前十顺序改变，请检查并列或浮点误差")
    return {"max_error": error, "top10_changed": changed, "users": len(parts)}
