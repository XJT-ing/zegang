"""Predeclared employment-type baselines. Never sent to the annotation client."""
import re
import unicodedata

METHODS = ("title", "keyword", "context")
EMPLOYMENT = ("实习", "全职", "待核实")
SEASONS = ("日常", "暑期", "两者均明示", "未注明", "不适用")


def _season(text, employment):
    if employment != "实习":
        return "不适用"
    daily = "日常实习" in text
    summer = bool(re.search(r"暑[期假]实习", text))
    return "两者均明示" if daily and summer else "日常" if daily else "暑期" if summer else "未注明"


def predict(item, method):
    if method not in METHODS:
        raise ValueError("岗位类型方法未知")
    fields = ("title",) if method == "title" else ("title", "description", "requirements")
    text = "\n".join(unicodedata.normalize("NFKC", item[k]) for k in fields)
    if method == "context":
        # "全职实习" describes availability. Prior internships describe the applicant.
        text = re.sub(r"实习(?:工作)?(?:经验|经历|背景|证明者)|曾(?:在.{0,12})?实习过", "", text)
        text = re.sub(r"全职(?:到岗)?实习", "实习生", text)
        intern = bool(re.search(r"实习生|(?:日常|暑期|暑假|招聘|招募|提供)实习|实习(?:岗|职位|时长|周期|时间|地点|津贴|期间|转正)|\bintern(?:ship)?\b", text, re.I))
        full = bool(re.search(r"全职(?:岗位|招聘|员工|职位|工作)|正式(?:员工|岗位)|用工性质[：:]?全职|全职", text))
        if intern and full:
            nature = "待核实"
        else:
            nature = "实习" if intern else "全职" if full else "待核实"
    else:
        nature = "实习" if "实习" in text else "全职" if "全职" in text else "待核实"
    return nature, _season(text, nature)


def compare(items, labels, method):
    """Preserve denominators. Unknown is a class, not an omitted response."""
    matrix = {a: {b: 0 for b in EMPLOYMENT} for a in EMPLOYMENT}
    season_correct = interns = 0
    mismatches = []
    for item in items:
        key = item["key"]
        truth = labels[key]
        observed = truth["employment_type"]
        nature, season = predict(item, method)
        matrix[observed][nature] += 1
        if observed == "实习":
            interns += 1
            season_correct += int(season == truth["internship_type"])
        if (nature, season) != (observed, truth["internship_type"]):
            mismatches.append(key)
    n = len(items)
    decided = n - sum(row["待核实"] for row in matrix.values())
    correct = sum(matrix[a][a] for a in EMPLOYMENT)
    return dict(n=n, correct=correct, accuracy=correct/n if n else None, matrix=matrix,
                decided=decided, coverage=decided/n if n else None,
                accuracy_decided=(correct-matrix["待核实"]["待核实"])/decided if decided else None,
                full_as_intern=matrix["全职"]["实习"], intern_as_full=matrix["实习"]["全职"],
                unsure_as_definite=matrix["待核实"]["实习"]+matrix["待核实"]["全职"],
                human_interns=interns, season_correct=season_correct, mismatches=mismatches)
