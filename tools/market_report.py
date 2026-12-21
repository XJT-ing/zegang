"""Rebuild the fixed 2026-12-20 descriptive report without mixing in later market updates."""
from collections import Counter
import gzip
from hashlib import sha256
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/"results/release"
PREVIOUS=ROOT/"Dataset/market/2026-12-20-694dfe73f0b6.json"


def stats(rows):
    return {k:sum(bool(x.get(k)) for x in rows) for k in ('detail','degree','days','months','years','published')}


def field_check(doc):
    """Replay frozen AI-assisted labels. Do not apply them to newer snapshots."""
    folder=PREVIOUS.parent
    labels=json.loads((folder/"field_check_20261220.json").read_text("utf8"))
    if doc["version"]!=labels["target"]:
        return None
    old=json.loads((folder/f"2026-12-20-{labels['source']}.json").read_text("utf8"))
    before, after=({j["id"]:j for j in version["jobs"]} for version in (old,doc))
    groups=[]
    for published in (True,False):
        ids=[k for k in labels["candidates"] if bool(before[k].get("published"))==published]
        groups.append(sorted(ids,key=lambda k:sha256(("sz-test01"+k).encode()).hexdigest()))
    def vector(row):
        y=row["years"]
        span=str(y[0])+"+" if y and y==list(range(y[0],2100)) else "/".join(map(str,y))
        return [row["degree"],row["days"],row.get("months",0),span]
    report={}
    for group,offset in [("dev",0),("check",12)]:
        trace=[r for r in labels["rows"] if r["group"]==group]
        if [r["id"] for r in trace] != [k for g in groups for k in g[offset:offset+12]]:
            raise ValueError("分层抽样编号与冻结记录不一致")
        pairs=[(r["expected"],vector(before[r["id"]]),vector(after[r["id"]])) for r in trace]
        report[group]=dict(n=len(pairs),positive=[sum(bool(a[i]) for a,_,_ in pairs) for i in range(4)],
                           matched_before=sum(x==y for a,b,_ in pairs for x,y in zip(a,b,strict=True)),
                           matched_after=sum(x==y for a,_,b in pairs for x,y in zip(a,b,strict=True)),
                           exact=sum(a==b for a,_,b in pairs))
    return report


def make():
    old=json.loads(PREVIOUS.read_text('utf8'))["jobs"]
    with gzip.open(DEST/"market-76003ddc8ae5.json.gz","rt",encoding="utf8") as source:
        doc=json.load(source)
    data=json.loads((DEST/"追问对照.json").read_text("utf8"))
    if doc["version"]!=data["version"]:
        raise ValueError("市场样本与追问实验的版本不同，未写入报告。")
    jobs=doc["jobs"]
    rows=[]
    for name,items in [('全部方向',jobs)]+[(key,[j for j in jobs if j["category"]==key])
                                     for key,_ in Counter(j['category'] for j in jobs).most_common()]:
        skills=Counter(s for j in items for s in set(j["skills"]))
        rows.append(dict(name=name,n=len(items),companies=len(set(j["company"] for j in items)),
                         skills=sorted(skills.items(),key=lambda x:(-x[1],x[0]))[:8],fields=stats(items)))
    seen={j["id"]:j for j in old}
    paired=[j for j in jobs if j["id"] in seen]
    org=Counter(j['company'] for j in jobs)
    metrics=dict(old=stats(old),oldN=len(old),matchedN=len(paired),before=stats([seen[j["id"]] for j in paired]),
                 after=stats(paired),groups=rows,top=sum(x[1] for x in org.most_common(3)),study=data)
    metrics["audit"]=field_check(doc)
    print("field check",metrics["audit"])
    payload=json.dumps(metrics,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    page=(ROOT/'tools/market_report.html').read_text('utf8').replace('/*DATA*/',payload)
    out=DEST/'市场与追问实验.html'
    out.write_text(page,'utf8')
    print(len(jobs),len(paired),stats(jobs),metrics["before"],metrics["after"],metrics["top"])


if __name__=='__main__':
    make()
