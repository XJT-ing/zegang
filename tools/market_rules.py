"""Rules scoped to the current market, independent of the frozen course comparisons."""
import re
import unicodedata
from workbench.conditions import extract, DEGREES

SOFT = re.compile(r"优先|希望|建议|尽量|更佳|加分|优选|最好|为佳|可放宽|可协商|不强制|不限|非必须|非必需")
MONTH = re.compile(r"(?:实习(?:周期|时间|时长|期限|期)?|在岗|连续出勤|在职)"
                   r"(?:[:为需≥>]|至少|最少|起码|要求|时间|保证|不少于|连续|以上|稳定|不低于|达到|超过|可|一共){0,7}"
                   r"(?P<n>1[012]|[1-9一二两三四五六七八九十])(?:[-~至到—–](?:1[012]|[1-9]))?个?月")
SECTIONS = re.compile(r"(?:职位要求|岗位要求|任职要求|任职资格|资格要求|招聘要求|能力要求|任职条件|我们希望你|你需要具备|岗位资格|任职需求|招聘条件)")
PREF = re.compile(r"优先|加分|更佳|更好|优选|非必须|非必需|推荐有|nice.to.have",re.I)


def skill_sections(text, facts):
    task, req, bonus = [], [], []
    active = task
    for line in re.split(r"[。\n;；]", text):
        if SECTIONS.search(line):
            active = req
        elif re.search(r"工作职责|职位描述|岗位职责|工作内容", line):
            active = task
        elif re.match(r"^\s*[【\[]?(?:加分项|优先条件|加分条件)",line):
            active = bonus
        (bonus if PREF.search(line) else active).extend(facts(line))
    req = list(dict.fromkeys(req))
    task = [t for t in dict.fromkeys(task) if t not in req]
    return task, req, [t for t in dict.fromkeys(bonus) if t not in req and t not in task]


def month_limit(text):
    clues={}
    for raw in re.split("[。；;\n，,]", text):
        phrase = re.sub(r"\s+","",raw)
        phrase = re.sub(r"\((?:尽快到岗|有转正意向|可提前到岗)(?:者)?优先\)", "", phrase)
        phrase = re.sub(r"((?:保证|至少|最少)(?:保证|至少|连续)?)"
                        r"(\d{1,2}|[一二两三四五六七八九十])(?:[-~至到—–]\d{1,2})?个?月"
                        r"(?=(?:每周|一周).{0,10}天实习|实习时间)",r"\1实习\2个月",phrase)
        phrase = re.sub(r"(?:保证|至少|不少于|连续)(?:连续)?(\d{1,2}|[一二两三四五六七八九十])个?月(?:及以上|以上)?的?(?:全职)?实习",r"实习\1个月",phrase)
        phrase = re.sub(r"(\d{1,2}|[一二两三四五六七八九十])个月(?:及以上|以上)实习(?:时间|期)",r"实习\1个月",phrase)
        for m in MONTH.finditer(phrase):
            left, right = phrase[:m.start()][-8:],phrase[m.end():][:12]
            if (re.search(r"曾|有过|已有|最多|至多|不超过|无需|不要求|不必", left)
                    or re.search(r"以内|以下|工作经验|实习经历|经验者|经历者|以上经历", right)):
                continue
            val=m["n"]
            n=int(val) if val.isdigit() else ' 一二三四五六七八九十'.index(val.replace("两","二"))
            kind="偏好" if SOFT.search(phrase) or "可商议" in phrase else "要求"
            clues[n,kind]=True
    limits={n for n,k in clues if k=="要求"}
    value=next(iter(limits)) if len(limits)==1 else 0
    return value, [dict(field="months",label="实习时长",summary=f"{n} 个月",
                       kind="待核实" if k=="要求" and not value else k,
                       quote=f"实习时长约 {n} 个月") for n,k in clues]


def limits_for(title, body, detail):
    text=unicodedata.normalize("NFKC",body)
    # “研究生成模型” can describe the job task. It is not a graduate degree.
    text=re.sub("研究生成(?:式|模型)", "生成模型", text)
    text=re.sub(r"(?<=\d)\s*个?工作日", "天", text)
    text=re.sub(r"(?:周出勤|周到岗|周到班)(?=\s*[≥1-7一二三四五六七])",lambda m:m[0] if m.start() and text[m.start()-1] in "每一" else "每周出勤",text)
    text=re.sub(r"(每周|一周)(?:须|要求|可|需要|需)?(?:保持|安排|保障|可提供|能够保证|可以保证|支持|出席|至少保证|保证稳定)(?=.{0,9}天)",r"\1保证", text)
    text=re.sub(r"(?<!\d)([一二三四五六七1-7])\s*天\s*[/／]\s*周",r"每周\1天",text)
    text=re.sub(r"每周(?:工作时间保证|可办公|需实习|实习时间|要求可到岗|有至少|能保证|能到岗|来公司|到岗时间)", "每周", text)
    text=re.sub(r"(?<!\d)((?:20)?[2-9]\d)(?:年|届)?(?:或者|或是|和|或|/|、)((?:20)?[2-9]\d)(?=届|年毕业)",r"\1/\2",text)
    text=re.sub(r"(?<!\d)(20[2-9]\d)年\s*(及以后|及之后|以后|及以前|之后|以前)?\s*(?:的)?(?:应届)?毕业",r"\1届\2毕业",text)
    text=re.sub(r"(?<!\d)(20[2-9]\d)应届毕业生",r"\1届毕业生",text)
    text=re.sub(r"(?:统招|全日制(?:院校)?)本科(?:院校)?(?=大[一二三四]|在读|在校|[\n,。]|$)","在读本科",text)
    grade=bool(re.search(r"本科高年级(?=(?:或|、|/)(?:硕士|研究生|博士))",text))
    text=re.sub(r"本科高年级(?=(?:或|、|/)(?:硕士|研究生|博士))","本科",text)
    text=re.sub(r"(本科|硕士|博士)生(?=[、或/和,。\n]|$)",r"\1",text)
    text=re.sub(r"(本科|硕士|博士|研究生)(?=在校|全日制)",r"\1在读",text)
    text=re.sub(r"(?<=在读)\s*[(（](?:大[一二三四]|研[一二三])[^()（）]{0,20}优先[)）]","",text)
    def remove_conversion(s):
        return re.sub(r"(?<!\d)(?:20)?[2-9]\d届(?=(?:的)?(?:有|享有|可获得|可|有机会)?(?:转正|留用))","",s)
    title=remove_conversion(title)
    text=remove_conversion(text)
    text=re.sub(r"(本科|硕士|博士|专科)(?:及|或)以上(?:学位|学历)?(?:者)?优先",r"\1优先",text)
    info=extract(dict(title=title,requirements=text,description=""))
    months, extra=month_limit(text)
    desc=info.describe()
    desc.update(role="实习",role_quote="原站标注实习")
    if grade:
        extra.append(dict(field="degree",label="本科年级",summary="提到高年级，需核对原文",kind="待核实"))
    if not months:
        desc["unknown"].append("实习时长")
    # Keep extracted facts and provenance only. No JD fragments or contact data.
    distinct = {}
    for item in desc["items"]+extra:
        item["source"]=("详情" if detail else "列表")+"条件摘要"
        item["quote"]=item["label"]+" "+item["summary"]+" · "+item["kind"]
        distinct[item["field"],item["summary"],item["kind"]]=item
    desc["items"]=list(distinct.values())
    limits=[]
    if info.degree:
        limits.append(DEGREES[info.degree]+"及以上")
    if info.days:
        limits.append(f"每周至少{info.days:g}天")
    if info.years:
        limits.extend(dict.fromkeys(f.summary.replace(" ","") for f in info.findings if f.field=="year" and f.kind=="要求"))
    if months:
        limits.append(f"实习{months}个月")
    return info,months,"实习，"+("，".join(limits) if limits else "具体要求请核实原站"),desc
