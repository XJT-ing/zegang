"""Shared blind page data, rubric and human-only response validation."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from . import employment_rules as rules

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "Dataset/processed"
FROZEN = ROOT / "Dataset/evaluation"
TYPES = FROZEN / "employment-v1.json"
QUEUE = DATA / "annotation_queue.jsonl"
PAGE = ROOT / "results/transfer/review.html"
GUIDE = {
    "match": [
        ["2 分 · 优先申请", "档案能证明核心任务所需的能力，没有已知硬冲突。技能同名本身不够。"],
        ["1 分 · 有待核实", "部分任务有相关经验，或缺少足以决定是否申请的关键证据。"],
        ["0 分 · 不建议", "方向明显不相关，或有明确硬冲突。方向不符本身不用勾为硬冲突。"],
        ["硬冲突", "按评估日核对明确的学历下限、必须到岗的天数、限定城市、毕业届别和截止日。优先、加分、最好不算硬要求。"],
        ["未知条件", "写明的必要条件无法从档案核实，或缺少会影响申请的条件信息。无截止日不推定过期。2 分可以有次要未知项。"],
        ["理由", "用一句话对照岗位任务和档案证据。可以先点选原句，再写自己的判断。不把未提及的经历当作没有能力。"],
    ],
    "type": [
        ["用工性质", "判断该职位本身是实习、全职，还是证据不足须待核实。校招、毕业届别或要求实习经历都不足以单独判定。"],
        ["实习类别", "仅在实习岗位中判断。明确写日常或暑期才选对应项，同时明确招两种选两者均明示。只知道是实习就选未注明。"],
        ["原文证据", "点选标题或正文中的一句，也可划选更短的原文。没有足够证据时选待核实，可以注明未找到原句并解释。"],
        ["附加条件", "可选。只记录原文明示的学历和每周天数。区分必须和优先，未填写表示未标注，不会当成没有要求。"],
    ],
}
RUBRIC = "review-2026-12-16-v1"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def fingerprint(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def type_items():
    checksum = json.loads((DATA/"audit.json").read_text(encoding="utf8"))["output_sha256"]
    check(file_hash(QUEUE) == checksum[QUEUE.name], "原始岗位类型队列已变化")
    rows = [json.loads(line) for line in QUEUE.read_text(encoding="utf8").splitlines()]
    check(len(rows) == 60, "岗位类型队列应为 60 条")
    items = []
    for i, raw in enumerate(rows, 1):
        check(raw["annotation_id"] == f"JD-{i:03}" and raw["stage"] == ("dev" if i <= 15 else "evaluation"),
              "岗位类型队列编号或分区异常")
        check(all(raw[k] is None for k in ("employment_type", "internship_type", "evidence_text", "reviewed_at")),
              "原始队列含人工标签")
        items.append(dict(key=raw["annotation_id"], title=raw["title"], location=" / ".join(raw["cities"]),
                          description=raw["description"], requirements=raw["requirements"]))
    return items


def type_manifest(items):
    return dict(schema="employment-v1", queue=file_hash(QUEUE), source=file_hash(DATA/"campus_jobs.parquet"),
                rubric=RUBRIC, guide=fingerprint(GUIDE), methods=list(rules.METHODS),
                rules_sha256=sha256(Path(rules.__file__).read_text(encoding="utf8").encode()).hexdigest(),
                predictions=fingerprint({k: [rules.predict(i, k) for i in items] for k in rules.METHODS}),
                split={"dev": 15, "random": 30, "challenge": 15},
                identifiers=[i["key"] for i in items])


def payload(match, *, create=False):
    items = type_items()
    frozen = type_manifest(items)
    if not TYPES.exists() and create:
        with TYPES.open("x", encoding="utf8") as f:
            json.dump(frozen, f, ensure_ascii=False, indent=2)
            f.write("\n")
    check(TYPES.is_file() and json.loads(TYPES.read_text(encoding="utf8")) == frozen,
          "岗位类型规则、队列或口径与冻结清单不符，请核对版本")
    tasks = {"match": {k: match[k] for k in ("schema", "token", "items")}}
    for key, rows in (("dev", items[:15]), ("types", items[15:])):
        tasks[key] = dict(schema=f"employment-{key}-v1", token=fingerprint([frozen, key]), items=rows)
    return dict(tasks=tasks, profiles=match["profiles"], as_of=match["as_of"], guide=GUIDE, rubric=RUBRIC)


def render(data):
    here = Path(__file__).parent
    html = (here/"campus_review.html").read_text(encoding="utf8")
    for ext in ("css", "js"):
        html = html.replace("__"+ext.upper()+"__", (here/("campus_review."+ext)).read_text(encoding="utf8"))
    return html.replace("__QUEUE__", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c"))


def load_page():
    html = PAGE.read_text(encoding="utf8")
    data = json.loads(html.split('<script type="application/json" id="queue">', 1)[1].split("</script>", 1)[0])
    frozen = json.loads((FROZEN/"campus-v1.json").read_text(encoding="utf8"))
    match = data["tasks"]["match"]
    check(match["schema"] == frozen["schema"] and match["token"] == fingerprint(frozen)
          and fingerprint(match["items"]) == frozen["items_sha256"], "人岗清单已变化")
    expected = payload(dict(match, profiles=frozen["profiles"], as_of=frozen["as_of"]))
    check(html == render(expected), "评价页已变化，请从冻结清单重建")
    return html, expected["tasks"]


def valid_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate_task(task, response, *, complete):
    """Drafts may be incomplete. A final file must contain every item in the original order."""
    check(isinstance(response, dict) and response.get("schema") == task["schema"]
          and response.get("token") == task["token"], "评价任务或冻结版本不匹配")
    labels = response.get("labels")
    check(isinstance(labels, list) and len(labels) == len(task["items"]), "条目数量不符")
    match = task["schema"] == "campus-review-v1"
    fields = ("title", "description", "requirements") + (("location", "end") if match else ())
    check(response.get("rubric") == RUBRIC, "评分说明版本不一致")
    check(response.get("status") in ("draft", "final") and (not complete or response["status"] == "final"),
          "请选择已确认的答案文件")
    check(response.get("cursor", task["items"][0]["key"]) in {i["key"] for i in task["items"]}, "进度位置无效")
    by_key = {}
    for item, row in zip(task["items"], labels, strict=True):
        key = item["key"]
        check(isinstance(row, dict) and row.get("key") == key and key not in by_key, "编号重复、错位或缺失")
        flag = row.get("flagged", False)
        check(type(flag) is bool and not (complete and flag), f"{key} 请处理稍后复核项")
        when = row.get("date" if match else "reviewed_at", "")
        check((not complete and when == "") or valid_date(when), f"{key} 标注日期无效")
        reason, quote = row.get("reason", ""), row.get("evidence_text", "")
        check(isinstance(reason, str) and len(reason) <= 1200, f"{key} 理由格式错误")
        check(isinstance(quote, str) and (not quote or (quote.strip() and any(
            quote in item[c] for c in fields if c in item))),
              f"{key} 引文与原文不符")
        if match:
            g, conflict, unknown = row.get("grade"), row.get("conflict"), row.get("unknown")
            check((g is None and not complete) or (type(g) is int and g in (0, 1, 2)), f"{key} 相关性无效")
            check(all(type(v) is bool or (v is None and not complete) for v in (conflict, unknown)),
                  f"{key} 请确认硬冲突和未知条件")
            check(not complete or (reason.strip() and (not conflict or g == 0)), f"{key} 核对冲突与判断依据")
        else:
            emp, season = row.get("employment_type"), row.get("internship_type")
            check((not complete and emp is None) or emp in rules.EMPLOYMENT, f"{key} 请选择用工性质")
            check((not complete and season is None) or
                  (season in (rules.SEASONS[:-1] if emp == "实习" else ("不适用",))), f"{key} 实习类别不匹配")
            absent = row.get("no_evidence", False)
            check(type(absent) is bool and not (absent and quote), f"{key} 原句标注冲突")
            check(not complete or quote or (absent and emp == "待核实" and reason.strip()),
                  f"{key} 缺少原句或无法判断的说明")
            for field in ("degree", "days"):
                v, qualifier = row.get(field, ""), row.get(field+"_kind", "")
                allowed = ("", "大专", "本科", "硕士", "博士", "不限", "不明确") if field == "degree" else (
                    "", "不明确", *(f"{i/2:g}" for i in range(2, 15)))
                check(v in allowed and qualifier in ("", "必须", "优先", "不明确"), f"{key} 附加条件无效")
                check(not complete or bool(qualifier) == (v not in ("", "不限", "不明确")),
                      f"{key} 请补充附加条件的性质")
        by_key[key] = row
    return by_key
