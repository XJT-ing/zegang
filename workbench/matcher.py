"""Local JD retrieval and optional side-by-side replay of the historical rankers.

Only a JD corpus can fit this index. User queries, CVs and imported jobs are
request-local, and are never cached on the shared Ranker.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
import json
from pathlib import Path
import re
import unicodedata

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from .transfer import Profile, Posting, city_names, direction_text
from .conditions import Conditions, extract, task_text

AS_OF = date(2026, 12, 16)
METHODS = ("rule", "text", "shared", "keyword", "campus", "blend")
# v1 is the frozen replay. The two middle variants isolate extraction and ordering.
POLICIES = ("v1", "extract", "guard", "v2")
DEGREE_NAMES = ["", "大专", "本科", "硕士", "博士"]
# Related terms assist recall only. They are never counted as equivalent skills.
RELATED = (
    ("计算机视觉", "视觉算法", "视觉感知", "图像理解", "图像处理", "图像质量", "目标检测",
     "图像分割", "图像识别", "三维视觉", "图像增强", "视觉模型", "视觉推理"),
    ("机器人", "机器人感知", "环境感知", "视觉感知", "感知算法", "具身智能", "自动驾驶",
     "运动控制", "SLAM", "路径规划", "传感器融合", "激光雷达", "传感器"),
    ("嵌入式", "单片机", "固件", "硬件开发", "MCU", "STM32", "RTOS", "驱动开发"),
    ("数据分析", "数据挖掘", "商业分析", "数据开发", "数据仓库", "数据科学", "数据可视化"),
    ("多模态", "大模型", "机器学习", "深度学习", "模型训练", "自然语言处理", "强化学习"),
    ("电子信息", "数字电路", "FPGA", "集成电路", "芯片设计", "模拟电路", "Verilog",
     "数字信号处理", "通信系统", "电路设计", "信号处理", "射频", "PCB", "硬件开发", "嵌入式"),
)
EXTRA = {
    "计算机视觉": ["computer vision"], "图像处理": ["image processing"],
    "机器学习": ["machine learning"], "深度学习": ["deep learning"],
    "自然语言处理": ["NLP"], "大模型": ["LLM"], "强化学习": ["reinforcement learning"],
    "MATLAB": [], "Simulink": [], "SystemVerilog": [], "ROS": [], "JND": [],
    "VHDL": [], "Vivado": [], "DSP": [], "CAN 总线": ["CAN总线"], "ARM": [],
    "Excel": [], "Java": [], "Linux": [], "Git": [], "Docker": [], "JavaScript": [],
    "模型部署": [], "数据清洗": [], "数据标注": [], "模型评估": [], "实验设计": [],
    "数据处理": [], "模型优化": [], "通信协议": [], "算法优化": [], "视频处理": [],
    "用户研究": [], "产品设计": [], "活动策划": [], "项目管理": [], "技术文档": [],
    "软件开发": [], "数据结构": [], "算法部署": [], "可视化": [], "图像压缩": [],
}
_CONTACT = re.compile(r"@|(?<!\d)1[3-9]\d{9}(?!\d)|^(?:姓名|性别|电话|手机|邮箱|联系方式|求职意向)\s*[:：]")
_NEGATED = re.compile(
    r"(?:不会|没有|没用过|没学过|从未|尚未|暂无|未曾|未掌握|未使用|未接触|未参与|未学过|不熟|不具备|"
    r"不懂|不了解|无.{0,14}经验|正在学习|计划学习|希望学习|待学习)"
    r"|\b(?:never|not|no experience)\b", re.I)
_SPLIT = re.compile(r"[,、/;。|\n]+")
_DEGREES = {"专科": 1, "大专": 1, "本科": 2, "学士": 2, "硕士": 3, "研究生": 3, "博士": 4}
_EDUCATION = re.compile(
    r"(?P<prefix>在读|学历(?:要求)?:?|要求)?(?P<name>博士|硕士|研究生|学士|本科|专科|大专)"
    r"(?:研究生|生)?(?P<suffix>(?:学历|学位)?(?:及以上|或以上|以上|在读)|学历|学位)?"
)
_WEEK = re.compile(
    r"每周(?:至少|不少于|不小于|可|能|到岗|实习|出勤|保证|工作|需|以|在岗|来|达|:|≥){0,8}"
    r"(?P<num>[1-7一二两三四五六七])(?:[-~至到][1-7一二两三四五六七])?天(?P<half>半)?"
    r"(?:及以上|以上)?"
)
_PREFER = re.compile(r"^(?:学历|学位)?(?:的|者|同学|考虑)?(?:优先|为佳|更佳|不限|以下)")
_MAJOR = re.compile(r"[^，,。；;]{0,36}专业[^，,。；;]{0,12}")


def _norm(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _pattern(word):
    # Python is not a substring match for Pythonista, nor SQL for MySQL.
    left = r"(?<![a-z0-9_])" if word[0].isascii() else ""
    right = r"(?![a-z0-9_])" if word[-1].isascii() else ""
    return left + re.escape(word) + right


def _vocabulary():
    path = Path(__file__).resolve().parents[1] / "Dataset/supplement/skill_aliases.json"
    aliases = {word: [] for group in RELATED for word in group}
    aliases.update(EXTRA)
    for section in json.loads(path.read_text(encoding="utf8")).values():
        aliases.update(section)
    lookup = {_norm(term): key for key, terms in aliases.items() for term in (key, *terms)}
    pattern = re.compile("|".join(map(_pattern, sorted(lookup, key=len, reverse=True))))
    return lookup, pattern


_LOOKUP, _SKILL = _vocabulary()
_DIRECTION_WORDS = {word for group in RELATED for word in group if not word.isascii()}


def skill_terms():
    """Expose the same aliases to the question and project review UI."""
    result = {}
    for word, name in _LOOKUP.items():
        result.setdefault(name, []).append(word)
    return result


def _skills(text):
    return tuple(dict.fromkeys(_LOOKUP[m[0]] for m in _SKILL.finditer(text)))


def _resume_lines(resume):
    """Return only original, non-negated excerpts for optional review."""
    lines = []
    for sentence in re.split(r"[\r\n]+|(?<=[。！？；;])", resume):
        if _CONTACT.search(sentence.strip()):
            continue
        for line in ([sentence] if not _NEGATED.search(sentence) else re.split(r"[,，]", sentence)):
            line = line.strip()
            if line and not _NEGATED.search(line):
                lines.append((line, set(_skills(_norm(line)))))
    return lines


def _constraints(text):
    compact = text.replace(" ", "")
    minimum = 0
    for m in _EDUCATION.finditer(compact):
        if not (m["prefix"] or m["suffix"]) or _PREFER.match(compact[m.end():]):
            continue
        minimum = _DEGREES[m["name"]]
        # Avoid treating “本科或硕士在读” as a master's requirement.
        for name, level in _DEGREES.items():
            if name in compact[max(m.start()-10, 0):m.start()]:
                minimum = min(minimum, level)
        break
    week = _WEEK.search(compact)
    days = 0
    if week and not _PREFER.match(compact[week.end():]):
        d = week["num"].replace("两", "二")
        days = (int(d) if d.isdigit() else " 一二三四五六七".index(d)) + .5 * bool(week["half"])
    return minimum, days


def _condition_quotes(raw):
    """Display verbatim local context, including preference/exception language."""
    quotes = []
    for field in ("requirements", "description"):
        for sentence in re.split(r"[\n。；;]", raw[field]):
            pos = re.search("专科|大专|学士|本科|硕士|研究生|博士|每周", sentence)
            if pos:
                quotes.append(sentence[max(0, pos.start()-28):pos.end()+65].strip())
    return list(dict.fromkeys(quotes))[:4]


@dataclass(frozen=True)
class _Entry:
    raw: dict
    title: str
    description: str
    work: str
    text: str
    skills: tuple
    degree: int
    days: float
    conditions: Conditions | None
    model_description: str

    @classmethod
    def build(cls, job, policy):
        conditions = None if policy == "v1" else extract(job)
        description_raw = job["description"]
        requirements = job["requirements"]
        if policy == "v2":
            description_raw = task_text(description_raw)
            requirements = task_text(requirements)
        title = _norm(job["title"])
        description = _norm(description_raw)
        body = _norm(requirements) + " " + description
        text = title + " " + body
        # Questions use the first terms. Prefer concrete tools in the JD over
        # generic fields such as “电子信息” in the headline or degree list.
        terms = _skills(body + " " + title)
        if job.get("source") == "market":
            terms = tuple(job["skills"])
            if conditions:
                conditions = replace(conditions, degree=job["degree"], days=job["days"], years=frozenset(job["years"]))
        skills = tuple(sorted(terms, key=lambda term: term in _DIRECTION_WORDS))
        limits = (conditions.degree, conditions.days) if conditions else _constraints(body)
        return cls(job, title, description, _MAJOR.sub(" ", body), text, skills,
                   *limits, conditions, description_raw)

    def posting(self):
        return Posting(self.raw["title"], self.model_description, city_names(self.raw["location"]),
                       DEGREE_NAMES[self.degree])


def _fit(entries):
    # Campus vocabulary is stable across requests. If the campus pool is empty,
    # fit an ephemeral index solely on the imported postings instead.
    if not any(len(e.text.strip()) >= 2 for e in entries):
        return None, None
    model = TfidfVectorizer(analyzer="char", ngram_range=(2, 3), max_features=60_000,
                            sublinear_tf=True, lowercase=False, dtype=np.float32)
    return model, model.fit_transform(e.text for e in entries)


def _directions(value):
    direct = []
    for part in _SPLIT.split(_norm(value)):
        tokens = [part.strip()] if part.strip() in _LOOKUP else part.split()
        for token in tokens:
            short = re.sub(r"(?:工程师|实习生|实习|岗位|方向)+$", "", token) or token
            if short not in direct:
                direct.append(short)
    aliases = {_LOOKUP[w] for w in direct if w in _LOOKUP}
    direct.extend(w for w, key in _LOOKUP.items() if key in aliases and w not in direct)
    related = set()
    for group in RELATED:
        if any(_norm(term) in word for term in group for word in direct):
            related.update(map(_norm, group))
    return ([re.compile(_pattern(w)) for w in direct],
            [re.compile(_pattern(w)) for w in sorted(related.difference(direct), key=lambda x: (-len(x), x))])


def _hit(patterns, text):
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return _LOOKUP.get(match[0], match[0])
    return ""


def _intent(entry, direct, related):
    """Title > neighboring title > work > requirement > major in a degree list."""
    if not direct:
        return False, 0, []
    term = _hit(direct, entry.title)
    if term:
        return True, 31, [f"标题提到「{term}」"]
    term = _hit(direct, entry.text)
    near_title = _hit(related, entry.title)
    if near_title:
        reasons = [f"标题属于相近方向「{near_title}」"]
        if term:
            reasons.append(f"正文提到「{term}」")
        return bool(term), 20, reasons
    if term:
        if not _hit(direct, entry.work):
            return True, 2, [f"「{term}」仅见于专业描述，请核对职责"]
        if _hit(direct, entry.description):
            return True, 17, [f"岗位描述提到「{term}」"]
        return True, 9, [f"岗位要求提到「{term}」"]
    nearby = _hit(related, entry.work)
    if nearby:
        return False, 6, [f"相近方向「{nearby}」"]
    return False, 0, ["方向未直接命中，需核对职责"]


def _duplicates(entry):
    j = entry.raw
    if j.get("group") not in (None, ""):
        yield ("group", j["source"], j["group"])
    identity = (_norm(j["company"]), entry.title, _norm(j["location"]))
    # Query parameters may be removed from URLs before importing.
    # Two distinct complete postings can therefore have identical URLs.
    # Two otherwise identical jobs may still have different eligibility requirements.
    raw_text = (_norm(j["requirements"]), _norm(j["description"])) if entry.conditions else entry.text
    yield ("text", identity, raw_text)


@dataclass
class _Candidate:
    index: int
    entry: _Entry
    matched: list
    missing: list
    reasons: list
    warnings: list
    rule: float
    penalty: float
    keyword: int
    campus: float
    tier: int
    status: str


def _compare(candidates, profile, ranker, method, limit):
    """All methods receive the same representatives, before any UI truncation."""
    postings = [c.entry.posting() for c in candidates]
    x, pred = ranker.one(profile, postings)
    scores = {"rule": [c.rule for c in candidates], "text": pred["S4"],
              "shared": pred[profile.plan], "keyword": [c.keyword for c in candidates],
              "campus": [c.campus for c in candidates]}
    # Same input ordinal for ties, never the order of another method.
    ranks, orders = {}, {}
    for name in METHODS:
        if name == "blend":
            scores[name] = -(ranks["rule"] + ranks["shared"]) / 2
        order = sorted(range(len(candidates)), key=lambda i: (candidates[i].tier, -scores[name][i],
                                                               candidates[i].index))
        orders[name] = order
        ranks[name] = np.argsort(order) + 1
    for i in orders[method][:limit]:
        c, job = candidates[i], postings[i]
        detail = dict(ranks={k: int(r[i]) for k, r in ranks.items()},
                      text=ranker.explain("S4", x[i]), shared=ranker.explain(profile.plan, x[i]),
                      rule=c.rule, penalty=c.penalty, keyword=c.keyword, campus=c.campus,
                      minimum=job.degree, days=c.entry.days, quotes=_condition_quotes(c.entry.raw),
                      city_known=bool(job.cities and profile.cities), body_known=bool(job.description))
        yield c, detail


class Ranker:
    def __init__(self, jobs: list[dict], shared=None, *, policy="v2"):
        if policy not in POLICIES:
            raise ValueError("未知的工作台规则版本。")
        self.policy = policy
        self.entries = [_Entry.build(job, policy) for job in jobs]
        self.model, self.matrix = _fit(self.entries)
        self.shared = shared

    def search(self, resume: str, preferences: dict, imported: list[dict], limit: int = 20,
               *, candidate_ids=None) -> dict:
        method = preferences.get("strategy", "default")
        if method not in ("default", *METHODS):
            raise ValueError("未知的对照方法。")
        experiment = method != "default"
        source = preferences.get("source", "all")
        strict = preferences.get("mode") == "strict"
        degree = _DEGREES.get(preferences.get("degree"), 0)
        days = int(preferences.get("days") or 0)
        year = int(preferences.get("year") or 0)
        cities = [c.removesuffix("市") for c in re.split(r"[\s,、/;。|]+", _norm(preferences.get("city")))
                  if c and c not in ("全国", "不限", "市")]
        target = _norm(preferences.get("direction"))
        direct, related = _directions(target)
        chosen = preferences.get("experience_lines") if experiment else None
        if chosen is not None:
            original = resume.split("\n")
            resume = "\n".join(original[i] for i in chosen)
        lines = _resume_lines(resume)
        experience = " ".join(line for line, _ in lines)
        if self.policy == "v2":
            experience = task_text(experience)
        cv = _norm(experience)
        skills = set().union(*(terms for _, terms in lines))
        # Only confirmed original answers affect the evidence of their permitted jobs.
        # A draft, JD or generated rewrite never changes the common query.
        additions = {}
        for fact in preferences.get("facts", []):
            additions.setdefault(fact["id"], []).extend(_resume_lines(fact["text"]))
        extra_skills = {key: set().union(*(words for _, words in excerpts))
                        for key, excerpts in additions.items()}
        extra = [_Entry.build(j, self.policy) for j in imported] if source != "campus" else []
        campus = self.entries if source != "import" else []
        entries = extra + campus
        if not entries and not experiment:
            return {"jobs": [], "total": 0}

        # L2 normalization means each dot product below is a cosine similarity.
        sims = np.zeros((len(entries), 2), dtype=np.float32)
        model = self.model
        if model is None:
            model, matrix = _fit(entries)
            if model is not None:
                sims[:] = (matrix @ model.transform([target, cv]).T).toarray()
        else:
            query = model.transform([target, cv]).T
            if extra:
                sims[:len(extra)] = (model.transform(e.text for e in extra) @ query).toarray()
            if campus:
                sims[len(extra):] = (self.matrix @ query).toarray()

        if source == "market":
            from tools.market_snapshot import dictionary
            from datetime import datetime, timedelta
            from tools.market_snapshot import CHINA, TTL
            today = datetime.now(CHINA).date()
            cutoff = (today-timedelta(days=TTL)).isoformat()
            if not entries:
                return {"total": 0, "jobs": [], "policy": self.policy}
            vocabulary = dictionary()
            relevant = {word for entry in entries for word in entry.skills}
            def extended(excerpts):
                for line, words in excerpts:
                    t = _norm(line)
                    add = {word for word in relevant if any(re.search(_pattern(w),t)
                           for w in vocabulary.get(word, [_norm(word)]) if w in t)}
                    yield line, set(words) | add
            lines = list(extended(lines))
            skills = set().union(*(words for _, words in lines))
            for k, excerpts in additions.items():
                additions[k] = list(extended(excerpts))
                extra_skills[k] = set().union(*(words for _,words in additions[k]))
        else:
            today = AS_OF if experiment else date.today()
        metadata = {}
        if experiment:
            profile = Profile(direction_text(preferences.get("direction")), experience,
                              city_names(preferences.get("city")), preferences.get("degree"))
            if not self.shared or not profile.intent:
                metadata["fallback"] = ("模型包不可用，已使用工作台策略。" if not self.shared else
                                        "未填方向，已使用工作台策略。补充方向后可比较模型。")
                method = "rule"
            metadata.update(strategy=method, as_of=today.isoformat(),
                            version=self.shared.version if self.shared else "",
                            plan=profile.plan, has_experience=bool(profile.experience))
        ranked = []
        for idx, (entry, (intent_cos, cv_cos)) in enumerate(zip(entries, sims)):
            j = entry.raw
            if source == "market" and j["seen"] <= cutoff:
                continue
            if candidate_ids is not None and j["id"] not in candidate_ids:
                continue
            loc = _norm(j["location"])
            city = next((c for c in cities if c in loc), "")
            exact, direction_score, reasons = _intent(entry, direct, related)
            if strict and ((cities and not city) or (direct and not exact)):
                continue
            warnings = []
            if city:
                reasons.append(f"地点包含{city}")
            elif cities:
                warnings.append("与意向城市不符" if loc else "城市待确认")
            conflicts, verify = [], []
            if entry.conditions:
                conflicts, verify = entry.conditions.compare(degree, days, year)
            else:
                if degree and degree < entry.degree:
                    conflicts.append(f"原文可能要求{DEGREE_NAMES[entry.degree]}及以上")
                if days and days < entry.days:
                    conflicts.append(f"岗位每周约需 {entry.days:g} 天，你最多 {days} 天")
            months = preferences.get("months", 0)
            if source == "market" and months and months < j.get("months", 0):
                conflicts.append(f"要求实习 {j['months']} 个月，你能实习 {months} 个月")
            expired = False
            if j.get("end"):
                try:
                    expired = date.fromisoformat(j["end"][:10]) < today
                except ValueError:
                    warnings.append("截止日期待核实")
            if strict and (conflicts or expired):
                continue
            if expired:
                warnings.append("记录的截止日期已过")
            warnings.extend(conflicts)
            warnings.extend(verify)
            status = "待核实"
            if expired:
                status = "已过期"
            elif conflicts:
                status = "条件冲突"
            elif source == "market" and (not months or not j.get("months")):
                status = "待核实"
            elif entry.conditions and not warnings and all((degree, days, year, entry.degree,
                                                             entry.days, entry.conditions.years)):
                status = "已填条件相符"
            tier = 0
            if self.policy in ("guard", "v2"):
                tier = 2 if expired else int(bool(conflicts))
            supported = skills | extra_skills[j["id"]] if j["id"] in extra_skills else skills
            matched = [s for s in entry.skills if s in supported]
            missing = [s for s in entry.skills if s not in supported]
            # Hand-set display ranking weights, not calibrated probabilities.
            score = (direction_score + 17 * min(1., float(intent_cos) * 3)
                     + 20 * min(1., float(cv_cos) * 4)
                     + 15 * min(1., len(matched) / 4)
                     + 9 * len(matched) / max(len(entry.skills), 1)
                     + 8 * bool(city))
            penalty = .55 ** (len(conflicts) + len(verify)) * (.7 if cities and not city else 1.) * (.12 if expired else 1.)
            ranked.append(_Candidate(idx, entry, matched, missing, reasons, warnings,
                                     score * penalty, penalty, int(exact) + len(matched),
                                     (float(intent_cos) + float(cv_cos)) / 2, tier, status))

        seen, candidates, result = set(), [], []
        for candidate in sorted(ranked, key=lambda r: (r.tier, -r.rule)):
            keys = set(_duplicates(candidate.entry))
            if keys & seen:
                continue
            seen.update(keys)
            candidates.append(candidate)
        ordered = ((c, None) for c in candidates[:limit])
        if experiment and candidates and "fallback" not in metadata:
            ordered = _compare(candidates, profile, self.shared, method, limit)
        for c, detail in ordered:
            scoped = lines + additions.get(c.entry.raw["id"], [])
            excerpts = [(len(words.intersection(c.matched)), line) for line, words in scoped]
            excerpts.sort(key=lambda pair: -pair[0])
            evidence = list(dict.fromkeys(line for count, line in excerpts if count))[:3]
            item = dict(c.entry.raw, score=round(c.rule, 2), matched=c.matched, missing=c.missing,
                        reasons=c.reasons, warnings=c.warnings, evidence=evidence)
            if source == "market":
                hits = len(c.matched)
                item["baseScore"] = round(c.rule - c.penalty * (15 * min(1., hits / 4) +
                                           9 * hits / max(len(c.entry.skills), 1)), 5)
                item["penalty"] = c.penalty
            if c.entry.conditions:
                item["conditions"] = dict(c.entry.conditions.describe(), status=c.status)
            if detail:
                item["comparison"] = detail
                # A rule score has no common scale with a logit or a rank.
                item["rule_score"] = item.pop("score")
            result.append(item)
        response = {"total": len(candidates), "jobs": result}
        if self.policy != "v1":
            response.update(policy=self.policy, conflicts=sum(c.status == "条件冲突" for c in candidates),
                            expired=sum(c.status == "已过期" for c in candidates))
        if metadata:
            response["experiment"] = metadata
        return response
