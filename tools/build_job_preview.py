"""Build a private offline HTML prototype from the existing Job Radar snapshot."""
from pathlib import Path
import json
import re
from urllib.parse import urlsplit

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "归档" / "离线原型" / "index.html"


def clean(value):
    text = re.sub(r"[\s\u200b]+", " ", str(value or "")).strip()
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)|\S+@\S+\.\S+", "[联系方式已遮盖]", text)
    return text


def load_snapshot():
    """One data boundary for both the file preview and local web app."""
    table = pd.read_parquet(ROOT / "Dataset/processed/campus_jobs.parquet")
    holdout = set(table.loc[table.annotation_role.notna(), "dedup_group"])
    data = table.loc[table.pool.eq("internship") & ~table.dedup_group.isin(holdout)].copy()
    assert not set(data.dedup_group) & holdout and data.snapshot.nunique() == 1
    groups = {}
    jobs = []
    for row in data.itertuples():
        link = urlsplit(row.url)
        if link.scheme != "https" or not link.hostname or link.username:
            raise ValueError("Unexpected source address")
        jobs.append([groups.setdefault(row.dedup_group, len(groups)), clean(row.company),
                     clean(row.title), " / ".join(row.cities), row.url, row.last_seen[:10],
                     row.apply_end or "", clean(row.description), clean(row.requirements),
                     list(row.skill_hits)])
    return dict(jobs=jobs, snapshot=data.snapshot.iloc[0], groups=len(groups),
                companies=int(data.company.nunique()), date=max(j[5] for j in jobs))


def build():
    payload = load_snapshot()
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    template = Path(__file__).with_name("job_preview.html").read_text(encoding="utf8")
    assert template.count("__DATASET__") == 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(template.replace("__DATASET__", encoded.replace("<", r"\u003c")), encoding="utf8")
    print(len(payload["jobs"]), "条记录，", payload["groups"], "个去重组，", payload["companies"], "家企业。", OUT)


if __name__ == "__main__":
    build()
