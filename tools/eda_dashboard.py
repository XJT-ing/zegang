"""Render the stand-alone HTML with aggregate results only."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "results" / "eda"


def main():
    data = {k: json.loads((OUT / (k+".json")).read_text(encoding="utf-8"))
            for k in ["profile", "validation", "stress"]}
    v, p = data["validation"], data["profile"]["train"]
    assert sum(row["rows"] for row in p["groups"]["edu"]) == p["cohort"]["rows"]
    assert v["hard"][0]["kept"] == v["validation"]["n"]
    assert len(p["features"]) == 37
    assert abs(data["stress"]["min_candidates"][0]["tree"] -
               next(x["ndcg"] for x in v["experiments"] if x["model"] == "TREE")) < 1.e-10
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    template = (HERE/"eda_template.html").read_text(encoding="utf-8")
    assert template.count("__REPORT__") == 1
    html = template.replace("__REPORT__", payload.replace("<", r"\u003c"))
    (OUT/"index.html").write_text(html, encoding="utf-8")
    print("已生成离线分析页", OUT/"index.html")


if __name__ == "__main__":
    main()
