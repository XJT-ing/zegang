"""The same eight inputs and inference path for historical and campus rankings."""
from dataclasses import dataclass
import re
import zlib

import numpy as np

from tools.eda_features import DEGREE, GROUPS, new_vectorizer, normalize, paired_cosines
from tools.model_io import MODELS, components, digest, load_bundle, predict_linear

SCHEMA = "transfer-v1"
BUNDLE = MODELS / (SCHEMA + ".json.gz")
TEXT = GROUPS["title"] + GROUPS["body96"]
FIELDS = TEXT + ["city_match"] + GROUPS["education"]
PLANS = {"S4": TEXT, "S5": FIELDS[:5], "S7": TEXT + GROUPS["education"], "S8": FIELDS}
LEVELS = {**DEGREE, "专科": 3, "学士": 4, "研究生": 5}
POLICY = {
    "intent": "normalize individual roles and join with a single space",
    "experience": "normalized evidence text; empty produces zero similarity",
    "title": "jd_title only", "body": "first 96 normalized description characters",
    "city": "within-domain set intersection; unknown = training known-pair mean",
    "degree": "applicant minus minimum; unknown -> gap=low=0, unknown=1",
    "routing": "missing applicant city/degree drops whole group; no direction -> rules",
    "levels": LEVELS,
}


def city_names(value):
    tokens = re.split(r"[\s,、/;。|]+", normalize(value))
    return frozenset(s.removesuffix("市") for s in tokens
                     if s not in ("", "全国", "不限", "市", "地点不限", "待确认", "待定"))


def direction_text(value):
    return " ".join(s.strip() for s in re.split(r"[,、/;。|]+", normalize(value)) if s.strip())


@dataclass(frozen=True, slots=True)
class Profile:
    intent: str
    experience: str
    cities: frozenset
    degree: str | None

    @property
    def plan(self):
        return "S" + str(4 + bool(self.cities) + 3 * (self.degree in LEVELS))


@dataclass(frozen=True, slots=True)
class Posting:
    title: str
    description: str
    cities: frozenset
    degree: str | None


def fit_vocabulary(profiles, jobs):
    return new_vectorizer().fit(
        [normalize(p.intent) for p in profiles] + [normalize(p.experience) for p in profiles]
        + [normalize(j.title) for j in jobs])


def relationships(person, job):
    city = float(bool(person.cities & job.cities)) if person.cities and job.cities else np.nan
    a, b = LEVELS.get(person.degree), LEVELS.get(job.degree)
    if a is None or b is None:
        return city, 0, 0, 1
    return city, a - b, int(a < b), 0


def features(vectorizer, people, jobs, ui, ji, city_mean=None, verbose=False):
    """No cross product. ui/ji hold only the paired rows under evaluation."""
    cos = paired_cosines(vectorizer, [normalize(p.intent) for p in people],
                         [normalize(p.experience) for p in people],
                         [normalize(j.title) for j in jobs], [j.description for j in jobs],
                         ui, ji, verbose=verbose)
    relations = np.array([relationships(people[u], jobs[j]) for u, j in zip(ui, ji, strict=True)],
                         dtype=np.float32)
    if city_mean is not None:
        relations[np.isnan(relations[:, 0]), 0] = city_mean
    return np.column_stack([*(cos[c] for c in TEXT), relations])


def columns(x, name):
    return x[:, [FIELDS.index(c) for c in PLANS[name]]]


class SharedRanker:
    def __init__(self, path=BUNDLE):
        data, self.vectorizer = load_bundle(path, SCHEMA)
        self.version = SCHEMA + " · " + digest(path)[:10]
        self.models = data["models"]
        self.city_mean = float(data["city_mean"])
        if data["policy"] != POLICY or set(self.models) != set(PLANS) or not 0 <= self.city_mean <= 1:
            raise ValueError("模型字段或缺失约定不匹配")
        for name, names in PLANS.items():
            params = self.models[name]
            if params["columns"] != names or not np.isfinite(float(params["intercept"])):
                raise ValueError("线性模型列顺序错误")
            for key in ("mean", "scale", "weights"):
                arr = np.asarray(params[key], dtype=float)
                if arr.shape != (len(names),) or not np.isfinite(arr).all() or (key == "scale" and (arr <= 0).any()):
                    raise ValueError("标准化参数或权重异常")
                params[key] = arr

    def predict(self, name, x):
        return predict_linear(self.models[name], columns(x, name))

    def one(self, profile, jobs):
        x = features(self.vectorizer, [profile], jobs, np.zeros(len(jobs), dtype=int),
                     np.arange(len(jobs)), self.city_mean)
        return x, {name: self.predict(name, x) for name in {"S4", profile.plan}}

    def explain(self, name, row):
        params = self.models[name]
        x = columns(row[None, :], name)
        terms = components(params, x)[0]
        return dict(model=name, intercept=params["intercept"],
                    logit=float(terms.sum()+params["intercept"]),
                    terms=[dict(field=field, value=float(value), contribution=float(weight))
                           for field, value, weight in zip(params["columns"], x[0], terms, strict=True)])


def optional_ranker(path=BUNDLE):
    if not path.is_file():
        return None, "未安装共享模型包，当前使用工作台策略。"
    try:
        return SharedRanker(path), ""
    except (OSError, ValueError, KeyError, TypeError, EOFError, OverflowError, AttributeError, zlib.error) as exc:
        return None, f"共享模型包未通过检查（{type(exc).__name__}），当前使用工作台策略。"
