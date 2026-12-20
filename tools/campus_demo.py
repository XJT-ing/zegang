"""Reproduce the UI demo. Never use the results as human relevance labels."""
from hashlib import sha256
import json
from pathlib import Path

from .model_io import REPORTS, digest, write_report
from workbench.__main__ import context
from workbench.matcher import AS_OF, METHODS
from workbench.transfer import BUNDLE

PREFS = dict(mode="smart", source="campus", direction="视觉算法、机器人感知", city="深圳",
             degree="本科", days=3, strategy="rule")


def demo(catalog, ranker):
    if not ranker.shared:
        raise ValueError(catalog["model_message"])

    def search(**kwargs):
        return ranker.search(catalog["example"], {**PREFS, **kwargs}, [], limit=catalog["records"])["jobs"]

    rows = search()
    ids = {r["id"] for r in rows}
    if len(ids) != len(rows) or len(ids) != catalog["groups"]:
        raise ValueError("重复组或候选数发生改变")
    top = {}
    for name in METHODS:
        ordered = sorted(rows, key=lambda r: r["comparison"]["ranks"][name])
        top[name] = [r["id"] for r in ordered[:10]]
        actual = search(strategy=name)
        if [r["id"] for r in actual] != [r["id"] for r in ordered]:
            raise ValueError(f"{name} 切换后候选代表或全量名次不一致")
    no_degree = search(degree="", days=0)
    strict = search(mode="strict", degree="", days=0)
    dev = {j["group"] for j in rows if min(j["comparison"]["ranks"].values()) <= 10}
    dev.update(j["group"] for j in no_degree if min(j["comparison"]["ranks"].values()) <= 10)
    dev.update(j["group"] for j in strict)
    moves = []
    for r in rows:
        info = r["comparison"]
        ranks = info["ranks"]
        if min(ranks["text"], ranks["shared"], ranks["rule"]) > 10:
            continue
        moves.append(dict(id=r["id"], title=r["title"], warnings=r["warnings"],
                          ranks=ranks, minimum=info["minimum"], days=info["days"],
                          text=info["text"], shared=info["shared"]))
    days = {j["id"]: j["comparison"]["days"] for j in rows}
    result = dict(snapshot=catalog["snapshot"], last_seen=catalog["date"], as_of=AS_OF.isoformat(),
                  preferences=PREFS, bundle_sha256=digest(BUNDLE), candidates=len(rows),
                  candidate_sha256=sha256("\n".join(sorted(ids)).encode()).hexdigest(),
                  all_orders_checked=list(METHODS), strict_without_degree_days=len(strict),
                  days_conflict10={k: sum(days[i] > PREFS["days"] for i in a) for k, a in top.items()},
                  top10=top, overlap={k: {j: len(set(a) & set(b)) for j, b in top.items()}
                                      for k, a in top.items()}, moves=moves,
                  demo_groups=sorted(dev))
    return result


def render(demo):
    data = {name: json.loads((REPORTS / (name + ".json")).read_text(encoding="utf8"))
            for name in ("validation", "history")}
    if demo["bundle_sha256"] != data["validation"]["bundle_sha256"]:
        raise ValueError("演示模型与验证汇总不一致")
    data["demo"] = demo
    template = Path(__file__).with_name("transfer_dashboard.html").read_text(encoding="utf8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    (REPORTS/"index.html").write_text(template.replace("__DATA__", payload.replace("<", r"\u003c")),
                                      encoding="utf8")


if __name__ == "__main__":
    result = demo(*context(policy="v1"))
    write_report(REPORTS / "demo.json", result)
    render(result)
    print("同一候选", result["candidates"], "演示排除组", len(result["demo_groups"]))
    print("前十重合", result["overlap"])
    for row in sorted(result["moves"], key=lambda r: r["ranks"]["shared"]):
        print(row["id"], row["title"][:40], [row["ranks"][k] for k in ("text", "shared", "rule")],
              row["minimum"], row["days"], row["warnings"])
