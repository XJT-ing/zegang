"""Evidence-first eligibility extraction for the student desk. No labels or job IDs."""
from dataclasses import dataclass, replace
import re
import unicodedata

DEGREES = ("", "大专", "本科", "硕士", "博士")
LEVEL = {"专科": 1, "大专": 1, "本科": 2, "学士": 2, "硕士": 3, "研究生": 3, "博士": 4}
_NUM = "[1-7一二两三四五六七]"
_WEEK = re.compile(
    rf"(?:(?:每周|一周)(?:至少|不少于|不低于|可(?:以)?|能(?:够)?|到岗|实习|出勤|保证|确保|"
    rf"工作|需要?|以|在岗|来|达|:|≥|线下|到店铺|到场|在公司|到办公室|到公司|必须|连续|正常|稳定){{0,8}}"
    rf"|(?={_NUM}(?:\.5)?天(?:/|每)周))"
    rf"(?P<num>{_NUM})(?P<decimal>\.5)?(?:[-~～至到—]{_NUM})?天(?P<half>半)?(?:及以上|以上)?")
_DEG = r"(?:博士(?:研究生)?|硕士(?:研究生)?|研究生|学士|本科生?|专科生?|大专生?)"
_LEVELS = re.compile(rf"{_DEG}(?:(?:或|和|、|/|及|与|或者)(?:优秀|在读)?{_DEG})*")
_YEAR = r"(?:20)?[2-9]\d"
_COHORT = re.compile(
    rf"(?<!\d)(?P<first>{_YEAR})(?:(?:届)?(?P<sep>[-~～至到—、/或和])(?P<last>{_YEAR}))?"
    rf"届(?P<side>(?:及|或)?(?:以后|之后|以前|之前))?")
_SOFT = re.compile(r"(?:优先|为佳|更佳|最好|加分|可协商|可商议|可放宽|可灵活|不限|非必须|非必需|非硬性|不强制)")
_DETAIL = "详情页标注"
_NAMES = {"degree": "学历", "days": "每周出勤", "year": "毕业届别"}


def _number(text):
    return int(text) if text.isdigit() else " 一二三四五六七".index(text.replace("两", "二"))


def _strength(before, after):
    # Stay inside a short clause. A later skill preference must not soften a degree.
    head = re.split("[,、:]", before)[-1][-8:]
    tail = re.split("[,、:]", after)[0][:12]
    if re.search(r"优先(?:考虑|招聘)?$|最好|鼓励|希望|建议|可协商|无需|不要求|不限", head):
        return "偏好"
    if _SOFT.search(tail) or re.match(r"^,?(?:优先|可协商|可商议|可放宽|非必需)", after):
        return "偏好"
    if re.search("至多|最多|不超过|不高于|低于|不需要|小于|不必|不限制", head) or re.match("以下|以内", after):
        return "待核实"
    return "要求"


def _graduation(m):
    first, last = (2000 + int(m[g] or m["first"]) % 100 for g in ("first", "last"))
    if m["side"]:
        if "后" in m["side"]:
            start = first + int(m["side"] == "之后")
            return frozenset(range(start, 2100)), f"{start} 届及以后"
        end = first - int(m["side"] == "之前")
        return frozenset(range(2000, end + 1)), f"{end} 届及以前"
    if last != first and m["sep"] in "-~～至到—":
        return frozenset(range(min(first, last), max(first, last)+1)), f"{first}–{last} 届"
    return frozenset((first, last)), "、".join(map(str, sorted({first, last}))) + " 届"


@dataclass(frozen=True)
class Finding:
    field: str
    value: object
    summary: str
    kind: str
    source: str
    quote: str

    def public(self):
        return dict(field=self.field, label=_NAMES[self.field], summary=self.summary,
                    kind=self.kind, source=self.source, quote=self.quote)


def _scan(raw, source):
    detail_section = False
    for sentence in re.split(r"[。\n；;！？]", raw):
        if _DETAIL in sentence:
            detail_section = True
        elif re.match(r"\s*【?(?:任职要求|职位要求|岗位职责|工作职责|任职资格)", sentence):
            detail_section = False
        # Keep a map to the original, unmodified span even with full-width punctuation.
        chars, offsets = [], []
        for i, ch in enumerate(sentence):
            if not ch.isspace():
                norm = unicodedata.normalize("NFKC", ch)
                chars.append(norm)
                offsets.extend([i] * len(norm))
        text = "".join(chars)

        def quote(m):
            return sentence[max(0, offsets[m.start()]-22):offsets[m.end()-1]+26].strip()

        for m in _LEVELS.finditer(text):
            before, after = text[:m.start()], text[m.end():]
            if (re.search("导师简介|导师介绍|薪资|补贴|补助|津贴|薪酬|团队成员|带教老师", before[-66:])
                    or re.match(r"后|导师|毕业于|录取通知|\d+元|津贴|补贴|薪资|期间曾|及以上人员占", after)):
                continue
            prefix = re.search(r"在读|学历(?:和专业|要求)?[:为]?|要求|面向|招收|招募|招聘|"
                               r"(?:专业|方向|领域)(?:的)?|高校|大学|院校|届(?:在读)?", before[-10:])
            suffix = re.match(r"学历|学位|(?:及|或)?以上|在读|应届|毕业生|优先|及其以上|不限", after)
            if not (prefix or suffix or (not after and source == "任职要求" and not before.strip("1、.()"))):
                continue
            level = min(LEVEL[t[:2]] if t[:2] in LEVEL else LEVEL["研究生"]
                        for t in re.findall(_DEG, m[0]))
            kind = "待核实" if after.startswith("/在读") else _strength(before, after)
            yield Finding("degree", level, DEGREES[level], kind, source, quote(m))

        for m in _WEEK.finditer(text):
            before, after = text[:m.start()], text[m.end():]
            days = _number(m["num"]) + (.5 if m["decimal"] or m["half"] else 0)
            kind = _strength(before, after)
            if detail_section and kind == "要求":
                kind = "详情待核实"
            yield Finding("days", days, f"{days:g} 天", kind, source, quote(m))

        for m in _COHORT.finditer(text):
            before, after = text[:m.start()], text[m.end():]
            if re.search("往届|历届|去年|曾获|大赛|赛事|指导过|历年", before[-10:]):
                continue
            if re.match("赛事|大赛|比赛|竞赛|校友|入职人数", after):
                continue
            if not (source != "岗位描述" or re.search("面向|仅限|招募|招聘|针对|要求|届别|招收", before[-12:])
                    or re.match("毕业|及以后|应届|在读|本科|硕士|博士|学生|同学|高校", after)):
                continue
            years, summary = _graduation(m)
            yield Finding("year", years, summary, _strength(before, after), source, quote(m))


def employment(job):
    """Separate the offered role from previous experience, availability and conversion."""
    evidence = {}
    for key in ("title", "description", "requirements"):
        for sentence in re.split(r"[。；;\n，,]", job.get(key, "")):
            t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", sentence))
            t = re.sub(r"(?:全职|实习)(?:[^\s。；,]{0,12}?)?(?:经验|经历|背景)|曾(?:在.{0,12})?实习过", "", t)
            t = re.sub(r"全职(?:到岗)?实习", "实习生", t)
            t = re.sub(r"(?:转为?|转成|转正为|转正成为|留用为|成为)(?:正式员工|全职岗位|全职)|"
                       r"(?:可|能|需|要求|保证)全职(?:出勤|到岗|工作)", "", t)
            if (re.search(r"实习生|(?:日常|暑期|暑假|招聘|招募|提供)实习|实习(?:岗|职位|时长|周期|时间|地点|津贴|期间|转正|证明)|"
                          r"(?<![a-z])intern(?:ship)?(?![a-z])|byteintern", t, re.I)
                    or (key == "title" and "实习" in t)):
                evidence.setdefault("实习", sentence.strip()[:110])
            if (re.search(r"全职(?:岗位|招聘|职位)|正式岗位|(?:用工性质|工作性质|岗位类型|招聘类型):?全职|招聘全职", t)
                    or (key == "title" and ("全职" in t or "正式员工" in t))):
                evidence.setdefault("全职", sentence.strip()[:110])
    if len(evidence) == 1:
        return next(iter(evidence.items()))
    return "待核实", "岗位类型线索不一致" if evidence else ""


@dataclass(frozen=True)
class Conditions:
    degree: int
    days: float
    years: frozenset
    detail_days: float
    findings: tuple
    role: str
    role_quote: str

    def compare(self, degree, days, year):
        conflicts, verify = [], []
        if degree and self.degree > degree:
            conflicts.append(f"岗位要求{DEGREES[self.degree]}，你填的是{DEGREES[degree]}")
        if days and self.days > days:
            conflicts.append(f"岗位每周至少 {self.days:g} 天，你最多 {days} 天")
        if year and self.years and year not in self.years:
            conflicts.append(f"毕业届别不符，你填的是 {year} 届")
        if days and self.detail_days > days:
            verify.append(f"仅详情页标注每周 {self.detail_days:g} 天，你最多 {days} 天，请向单位核实")
        return conflicts, verify

    def describe(self):
        return dict(role=self.role, role_quote=self.role_quote,
                    items=[f.public() for f in self.findings],
                    unknown=[_NAMES[k] for k, val in (("degree", self.degree), ("year", self.years),
                                                       ("days", self.days)) if not val])


def extract(job):
    found = tuple(dict.fromkeys(f for key, name in (
        ("requirements", "任职要求"), ("description", "岗位描述"), ("title", "标题")
    ) for f in _scan(job.get(key, ""), name)))
    agreed = {}
    for field in _NAMES:
        values = {f.value for f in found if f.field == field and f.kind == "要求"}
        if len(values) == 1:
            agreed[field] = values.pop()
        elif field == "year" and values:
            years = frozenset.intersection(*values)
            if years:
                agreed[field] = years
        if values and field not in agreed:
            found = tuple(replace(f, kind="待核实") if f.field == field and f.kind == "要求" else f
                          for f in found)
    detail = {f.value for f in found if f.kind == "详情待核实"}
    has_body_days = any(f.field == "days" and f.kind != "详情待核实" for f in found)
    return Conditions(agreed.get("degree", 0), agreed.get("days", 0), agreed.get("year", frozenset()),
                      detail.pop() if len(detail) == 1 and not has_body_days else 0,
                      found, *employment(job))


def task_text(text):
    """Remove recruiting headers and cohort tokens only from the retrieval copy."""
    text = re.sub(r"^\s*(?:ByteIntern|日常实习|暑期实习)\s*[:：]\s*面向[^。\n]{0,130}[。]", "", text,
                  flags=re.I)
    if re.match(r"^\s*(?:【?(?:团队|公司|部门|业务|导师)(?:介绍|简介)】?)\s*[:：]?", text):
        start = re.search(r"(?:【?(?:岗位职责|工作职责|职位描述|工作内容|你将负责)】?\s*[:：]?|"
                          r"(?:^|\s)1[、.．）)]\s*(?=[^\d]))", text)
        if start:
            text = text[start.start():]
    text = re.split("实习僧详情页标注", text, maxsplit=1)[0]
    return re.sub(r"(?<!\d)(?:20)?[2-9]\d\s*届(?:及以后|及以前)?", " ", text).strip()


def parse_intent(text):
    """Suggest editable fields only. Never convert free text to CV evidence."""
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    result = {}
    cities = re.findall(r"深圳|广州|北京|上海|杭州|东莞|珠海|佛山|南京|武汉|成都|重庆|长沙|苏州|西安|厦门|香港|惠州|中山", t)
    if cities:
        result["city"] = "、".join(dict.fromkeys(cities))
    degrees = {LEVEL[x] for x in re.findall(r"博士|硕士|研究生|学士|本科|专科|大专", t)}
    if len(degrees) == 1:
        result["degree"] = DEGREES[degrees.pop()]
    years = {2000 + int(y) % 100 for y in re.findall(rf"(?<!\d)({_YEAR})(?:届|年毕业)", t)}
    if len(years) == 1:
        result["year"] = years.pop()
    match = re.search(rf"(?:每周|一周)(?:最多|可|能|到岗|出勤|实习|工作|以|只有|仅|去|保证)*({_NUM})天", t)
    if match:
        result["days"] = _number(match[1])
    roles = re.findall(r"嵌入式(?:软件|硬件|系统)?(?:开发)?|固件开发|单片机|计算机视觉|视觉算法|图像处理|"
                       r"机器人感知|数据分析|商业分析|机器学习|深度学习|算法工程师|前端开发|后端开发|"
                       r"测试开发|软件测试|产品经理|产品运营|硬件开发|数字电路设计|通信工程", t)
    if roles:
        result["direction"] = "、".join(dict.fromkeys(roles))
    return result
