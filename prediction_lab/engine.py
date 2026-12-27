"""Replay on six validation rows, or transform the same fictional person for two jobs."""
import math

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.special import expit

from tools import explain_tree, history_data as D, model_io, tuning_diagnostics as diagnostics
from tools.history_data import require
from . import archive, research
from .archive import MODELS

DEFAULT_DEGREE = "本科"
DEFAULT_PAY = "0800110000"
DEGREES = ("大专", "本科", "硕士", "博士", "未知")
PAYS = ("0400106000", "0600108000", DEFAULT_PAY, "1000115000", "1500120000", "未知")
EXPERIENCE = "我用 SQL 清洗订单数据并制作报表。"
JOBS = (
    ("数据分析师", "硕士", 8000, 10000, "使用 SQL 清洗订单数据，制作数据分析报表。"),
    ("运营分析师", "本科", 8000, 12000, "用 SQL 分析订单和用户行为，每周制作运营报表。"),
)
TOLERANCE = 1e-6


def setup():
    return dict(degrees=DEGREES, salaries=[dict(code=k, range=D.F.PAY.get(k)) for k in PAYS],
                defaults=dict(degree=DEFAULT_DEGREE, pay=DEFAULT_PAY), experience=EXPERIENCE,
                jobs=[dict(title=t, degree=d, low=lo, high=hi, text=txt) for t, d, lo, hi, txt in JOBS],
                columns=D.FULL)


def transform(vectorizer, degree, pay):
    require(degree in DEGREES and pay in PAYS, "请选择列表中的学历和月薪区间")
    keys = pd.DataFrame([["U", "J"], ["U", "K"]], columns=D.KEYS)
    users = pd.DataFrame([[["城市甲"], ["数据分析"], "城市甲", "数据分析", degree, 2017, pay,
                           EXPERIENCE]], columns=D.USER, index=pd.Index(["U"], name="user_id"))
    jobs = pd.DataFrame([[title, "城市甲", "数据分析", limit, lo, hi, pd.Timestamp("2019-06-01"),
                          "103", text, 2] for title, limit, lo, hi, text in JOBS],
                        columns=D.JOB, index=pd.Index(["J", "K"], name="jd_no"))
    return D.transform(vectorizer, keys, users, jobs)


def explanation(base, terms, raw, score, *, logit):
    require(terms.shape == (35,) and np.isfinite(terms).all(), "贡献列异常")
    restored = float(base + math.fsum(terms))
    result = float(expit(restored) if logit else restored)
    error = max(abs(result - score), abs(restored - raw))
    require(error <= TOLERANCE, "贡献未能还原冻结模型的输出")
    return dict(base=float(base), terms=terms.tolist(), raw=float(raw), restored=result, error=error)


def order(a, b):
    return "A" if a > b else "B" if b > a else "tie"


class Lab:
    """Single server instance. Inference is serialized by the HTTP service."""

    def __init__(self):
        manifest, self.vectorizer = archive.frozen()
        specs = manifest["models"]
        self.cuts = {code: specs[code]["threshold"] for code in MODELS}

        def path(code):
            return archive.ROOT / specs[code]["file"]

        self.linear = diagnostics.numeric(path("LR01"))
        self.booster = lgb.Booster(model_str=diagnostics.numeric(path("GB10"))["booster"])
        self.trees = {}
        for code in ("DT02", "RF02"):
            with np.load(path(code), allow_pickle=False) as f:
                self.trees[code] = dict(f)
        require(self.linear["columns"] == D.FULL and self.booster.feature_name() == D.FULL
                and len(self.trees["RF02"]["starts"]) == 161
                and len(self.trees["DT02"]["starts"]) == 2, "模型结构不一致")
        self.original = self._scenario(DEFAULT_DEGREE, DEFAULT_PAY)
        self._cases, self.pair, importance = archive.validation_cases(manifest)
        self.study = dict(overview=research.overview(manifest), models=research.experiment(manifest),
                          importance=importance)
        self._answers = {}
        for key, (_, label, expected, base, phi) in self._cases.items():
            predicted = self.history(key)
            for code, point in predicted.items():
                require(abs(point["score"] - expected[code]) <= TOLERANCE
                        and point["positive"] == (expected[code] >= self.cuts[code]),
                        f"{code} 验证回放不一致")
            rf = explanation(base, phi, expected["RF02"], predicted["RF02"]["score"], logit=False)
            self._answers[key] = dict(delivered=bool(label), rf=rf)

    def _point(self, code, score):
        require(0 <= score <= 1, "模型分数越界")
        return dict(score=float(score), cut=self.cuts[code], positive=bool(score >= self.cuts[code]))

    def _predict(self, x):
        D.validate_x(x)
        lr = model_io.predict_linear(self.linear, x.to_numpy())
        gb = self.booster.predict(x, num_threads=1, validate_features=True)
        for i, row in enumerate(x.to_numpy()):
            dt = diagnostics.trace(self.trees["DT02"], row, record_path=True)
            rf = diagnostics.trace(self.trees["RF02"], row)
            scores = dict(LR01=lr[i], DT02=dt["mean"], RF02=rf["mean"], GB10=gb[i])
            yield {k: self._point(k, v) for k, v in scores.items()}, dt["path"], rf["tree_scores"]

    def _scenario(self, degree, pay):
        x = transform(self.vectorizer, degree, pay)
        contributions, raw = explain_tree.explain_batch(self.booster, x)
        jobs = []
        for i, (scores, path, trees) in enumerate(self._predict(x)):
            gb = explanation(contributions[i, -1], contributions[i, :-1], raw[i],
                             scores["GB10"]["score"], logit=True)
            jobs.append(dict(features=x.iloc[i].tolist(), models=scores, path=path, trees=trees, gb=gb))
        return dict(jobs=jobs, order={k: order(*(j["models"][k]["score"] for j in jobs))
                                       for k in MODELS})

    def compare(self, degree, pay):
        current = self._scenario(degree, pay)
        changes = []
        for before, after in zip(self.original["jobs"], current["jobs"]):
            delta = np.subtract(after["trees"], before["trees"])
            direction = np.sign(delta).astype(int)
            changes.append(dict(changed=[key for key, a, b in zip(D.FULL, before["features"], after["features"])
                                         if a != b],
                                up=int((direction > 0).sum()), same=int((direction == 0).sum()),
                                down=int((direction < 0).sum()), direction=direction.tolist()))
        return dict(original=self.original, current=current, changes=changes)

    def preview(self, key):
        x = self._cases[key][0].iloc[0]
        return dict(city=bool(x.city_match), role=None if x.role_unknown else bool(x.role_match),
                    degreeOk=None if x.degree_unknown else not x.degree_low,
                    yearsOk=None if x.years_unknown else not x.years_low,
                    payBelow=None if x.pay_unknown else bool(x.pay_low), experience=not x.exp_missing)

    def history(self, key):
        return next(self._predict(self._cases[key][0]))[0]

    def reveal(self, key):
        return self._answers[key]
