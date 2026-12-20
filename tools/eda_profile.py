"""训练集关联与数据质量审计。验证集留给独立的评估和稳健性脚本。"""
import json
from itertools import combinations
import numpy as np
import pandas as pd

from eda_evaluate import load, diff, RESULTS
from eda_features import DATA, ROOT, COLS, YEARS
from eda_campus import analyze


def describe(s):
    return {k: float(v) for k, v in s.describe(percentiles=[.25, .5, .75, .9, .99]).items()}


def stats(frame):
    n, d, j = len(frame), int(frame.delivered.sum()), int(frame.joint_positive.sum())
    return dict(rows=n, users=frame.user_id.nunique(), delivered=d, joint=j, d_rate=d/n if n else None,
                q_rate=j/d if d else None, joint_rate=j/n if n else None)


def history(t):
    u = pd.read_parquet(DATA / "users.parquet").set_index("user_id").loc[t.user_id.unique()]
    j = pd.read_parquet(DATA / "jobs.parquet", columns=["jd_no","jd_title","jd_sub_type","city",
                       "job_description","start_date","min_years_code","min_salary","max_salary",
                       "min_edu_level","require_nums"]).set_index("jd_no").loc[t.jd_no.unique()]
    by_user = t.groupby("user_id").agg(n=("jd_no","size"), d=("delivered","sum"), j=("joint_positive","sum"))
    by_job = t.groupby("jd_no").size()
    cohort = {
        **stats(t), "jobs":len(j), "candidate_counts":describe(by_user.n),
        "zero_delivery":int((by_user.d==0).sum()), "zero_joint":int((by_user.j==0).sum()),
        "short_lists":int((by_user.n<10).sum()), "macro_d":(by_user.d/by_user.n).mean(),
        "single_user_jobs":int((by_job==1).sum()),
        "multi_cities":int((u.desired_cities.str.len()>1).sum()),
        "top_industries":u.current_industry.value_counts().head(7).to_dict(),
        "salary_code_counts":u.desired_salary_code.value_counts(dropna=False).to_dict(),
        "job_degrees":j.min_edu_level.fillna("未注明").value_counts().to_dict(),
        "years_counts":j.min_years_code.fillna("缺失").value_counts().to_dict(),
        "unmapped_year_codes":int((~j.min_years_code.isin(YEARS)&j.min_years_code.notna()).sum()),
        "user_nulls":u.isna().sum().to_dict(), "job_nulls":j.isna().sum().to_dict(),
        "jd_chars":describe(j.job_description.str.len()), "exp_chars":describe(u.experience.str.len()),
        "min_salary":describe(j.min_salary), "max_salary":describe(j.max_salary),
        "posting_year":j.start_date.dt.year.fillna(-1).astype(int).value_counts().to_dict(),
        "positions_999":int(j.require_nums.eq(999).sum()),
        "nonempty_exp_with_pipe":int(u.experience.str.contains(r"\|", na=False).sum()),
        "duplicates_by_title_body":int(j.duplicated(["jd_title","job_description"]).sum()),
    }
    del u,j
    view = {}
    for name, column in {
        "city":np.select([t.n_cities==0,t.city_match==1],["未填意向城市","意向城市内"],"意向城市外"),
        "first_city":np.select([t.n_cities==0,t.first_city==1,t.city_match==1],
                             ["未填意向城市","列表首个城市","其他意向城市"],"意向城市外"),
        "role":np.select([t.role_unknown==1,t.role_match==1],["未知","精确命中"],"未精确命中"),
        "edu":np.select([t.degree_unknown==1,t.degree_low==1,t.degree_gap==0],
                        ["未知","低于要求","等于要求"],"高于要求"),
        "years":np.select([t.years_unknown==1,t.years_low==1,t.years_gap<3],
                          ["未知","低于下限","达到下限 0–2 年"],"超过下限至少 3 年"),
        "pay":np.select([t.pay_unknown==1,t.pay_low==1,t.pay_overlap==1],
                         ["未知或面议","岗位上限偏低","区间相交"],"岗位下限偏高"),
        "text":np.select([t.exp_body96==0,t.exp_body96<.05,t.exp_body96<.15],
                          ["词表内相似度为 0","(0, 0.05)","[0.05, 0.15)"],"≥0.15"),
        "candidate_size":pd.cut(t.user_id.map(by_user.n),[0,9,49,99,199,np.inf],
                             labels=["1–9","10–49","50–99","100–199","200+"]),
        "joint_intent":np.select([t.n_cities==0,t.role_unknown==1,(t.city_match+t.role_match)==2,
                                  t.city_match==1,t.role_match==1],
                        ["未填意向城市","职类缺失","同城同类","仅同城","仅同类"], "均未命中"),
    }.items():
        view[name] = [{"name":key,**stats(s)} for key,s in t.groupby(column,observed=True,sort=True)]
        assert sum(a["rows"] for a in view[name]) == len(t)

    within = {}
    for name, yes, no in [
        ("city",t.city_match==1,t.city_match==0),
        ("role",t.role_match==1,(t.role_unknown==0)&(t.role_match==0)),
        ("education",(t.degree_unknown==0)&(t.degree_low==0),t.degree_low==1),
        ("experience",(t.years_unknown==0)&(t.years_low==0),t.years_low==1),
        ("salary",t.pay_overlap==1,t.pay_low==1),
        ("text",t.exp_body96>0,t.exp_body96==0)]:
        # 限同一人两种条件都有记录，先求个人差，再给每人同等权重。
        a, b = [t.loc[mask].groupby("user_id").delivered.mean() for mask in (yes,no)]
        left,right = a.align(b,join="inner")
        within[name] = dict(yes=left.mean(), no=right.mean(), **diff(left.values, right.values))
    features = []
    for c in COLS:
        v = t[c]
        features.append(dict(name=c, min=float(v.min()), max=float(v.max()), mean=float(v.mean()),
                             zeros=float(v.eq(0).mean()), unique=int(v.nunique())))
    corr = t[COLS].corr()
    strong = [[a,b,corr.loc[a,b]] for a,b in combinations(COLS,2) if abs(corr.loc[a,b])>.8]
    return dict(cohort=cohort, groups=view, within=within, features=features, high_correlation=strong)


def main():
    report = {"train":history(load("train")), "campus":analyze(ROOT)}
    RESULTS.mkdir(exist_ok=True, parents=True)
    (RESULTS/"profile.json").write_text(json.dumps(report, ensure_ascii=False, indent=2,
        allow_nan=False,default=lambda v:v.item())+"\n", encoding="utf-8")
    print("已保存训练集及校园库的聚合结果。")


if __name__ == "__main__":
    main()
