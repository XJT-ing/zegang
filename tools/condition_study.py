"""Post-hoc campus regression study. Only the already-seen AI reference is read."""
import argparse
from collections import Counter
import json

from . import ai_review as ai, campus_review as campus, employment_rules as old
from .model_io import REPORTS, digest
from workbench.conditions import DEGREES, extract
from workbench.matcher import POLICIES, Ranker, _constraints, _norm

OUTPUT = REPORTS / "conditions-v2.json"


def field_counts(truth, predicted):
    exact = sum(bool(v) and predicted[k] == v for k, v in truth.items())
    targets = sum(map(bool, truth.values()))
    decisions = sum(map(bool, predicted.values()))
    return dict(expected=targets, extracted=decisions, correct=exact,
                precision=exact / decisions if decisions else None, recall=exact / targets if targets else None,
                differing=[k for k, v in truth.items() if predicted[k] != v])


def conditions_study(tasks, labels):
    items = tasks["dev"]["items"] + tasks["types"]["items"]
    groups = ai.split_groups(items, {i["key"] for i in tasks["dev"]["items"]})
    results = {}
    for policy in ("v1", "v2"):
        degrees, days, roles = {}, {}, {}
        for i in items:
            key = i["key"]
            if policy == "v1":
                minimum, weekly = _constraints(_norm(i["requirements"]) + " " + _norm(i["description"]))
                roles[key] = old.predict(i, "context")[0]
            else:
                x = extract(i)
                minimum, weekly, roles[key] = x.degree, x.days, x.role
            degrees[key], days[key] = DEGREES[minimum], weekly
        by_group = {}
        for group in ai.STRATA:
            keys = [k for k, g in groups.items() if g == group]
            errors = [k for k in keys if roles[k] != labels[k]["employment_type"]]
            by_group[group] = dict(n=len(keys), correct=len(keys)-len(errors), differing=errors,
                                   decided=sum(roles[k] != "待核实" for k in keys),
                                   false_definite=sum(labels[k]["employment_type"] == "待核实" for k in errors))
        results[policy] = dict(
            degree=field_counts({k: v["degree"] if v["degree_kind"] == "必须" else ""
                                 for k, v in labels.items()}, degrees),
            days=field_counts({k: float(v["days"]) if v["days_kind"] == "必须" else 0
                               for k, v in labels.items()}, days), employment=by_group)
    return results


def run():
    _, tasks = ai.blind.load_page()
    protocol, tables = ai.load_reference(tasks)
    labels = tables["match"]
    catalog, baseline = campus.context()
    token, _, original = campus.prepare_snapshot(catalog, baseline, verify=True)
    frozen = json.loads(campus.MANIFEST.read_text(encoding="utf8"))
    if token != protocol["tasks"]["match"]:
        raise ValueError("标签与冻结任务不一致")
    items = frozen["assignments"]
    jobs = [e.raw for e in baseline.entries]
    results = {}
    for policy in POLICIES:
        model = baseline if policy == "v1" else Ranker(jobs, baseline.shared, policy=policy)
        diag = {}
        orders = campus.rankings(items, model, diagnostics=diag)
        if policy == "v1" and orders != original:
            raise ValueError("原始排序未能复现")
        if any(set(orders[p][m]) != set(original[p][m]) for p in orders for m in orders[p]):
            raise ValueError("对照候选不一致")
        blocked, provisional = [], []
        entries = {e.raw["id"]: e for e in model.entries}
        for row in items:
            entry = entries[row["id"]]
            p = frozen["profiles"][row["profile"]]
            if entry.conditions:
                hard, soft = entry.conditions.compare(DEGREES.index(p["degree"]), p["days"], 0)
                if hard:
                    blocked.append(row["key"])
                if soft:
                    provisional.append(row["key"])
            elif entry.degree > DEGREES.index(p["degree"]) or entry.days > p["days"]:
                blocked.append(row["key"])
        results[policy] = dict(
            **ai.score(labels, orders), orders=orders, blocked=blocked, provisional=provisional,
            missed_hard_reference=[k for k, r in labels.items() if r["conflict"] and k not in blocked],
            blocked_nonconflict=[k for k in blocked if not labels[k]["conflict"]],
            blocked_relevant=[k for k in blocked if labels[k]["grade"] > 0],
            coverage=dict(records=len(entries), degree=sum(bool(e.degree) for e in model.entries),
                          days=sum(bool(e.days) for e in model.entries),
                          year=sum(bool(e.conditions and e.conditions.years) for e in model.entries),
                          detail_days=sum(bool(e.conditions and e.conditions.detail_days) for e in model.entries)),
            experience_body96={k: next(t["value"] for t in v["shared"]["terms"] if t["field"] == "exp_body96")
                               for k, v in diag.items()})
    return dict(schema="conditions-v2", reference=ai.SOURCE, exploratory=True,
                independent_human_evaluation=False, snapshot=catalog["snapshot"], as_of=frozen["as_of"],
                model=frozen["bundle"], candidates=digest(campus.MANIFEST),
                label_counts=dict(Counter(r["conflict_basis"] or "无明确冲突" for r in labels.values())),
                conditions=conditions_study(tasks, tables["employment"]), rankings=results)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--write", action="store_true", help="首次保存。若已有不同结果则拒绝覆盖")
    args = parser.parse_args()
    result = run()
    for name, part in result["rankings"].items():
        print(name, " / ".join(f"{m} {v['ndcg5']:.4f} ({v['conflicts5']}/15)"
                               for m, v in part["overall"].items()))
        print(part["coverage"], "冲突", part["blocked"], "详情待核实", part["provisional"])
    print(json.dumps(result["conditions"], ensure_ascii=False))
    if args.verify or args.write:
        if OUTPUT.exists():
            if json.loads(OUTPUT.read_text(encoding="utf8")) != result:
                raise ValueError("已存结果与本次不同，请另开实验版本，拒绝覆盖")
        elif args.verify:
            raise FileNotFoundError(OUTPUT)
        else:
            with OUTPUT.open("x", encoding="utf8") as f:
                json.dump(result, f, indent=2, ensure_ascii=False, allow_nan=False)
                f.write("\n")
        print("已核对", OUTPUT)


if __name__ == "__main__":
    main()
