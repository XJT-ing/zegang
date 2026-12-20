"""冷启动特征。不读测试标签，特征生成接口不接受行为列。"""
from pathlib import Path
import json
import re
import unicodedata

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "Dataset" / "processed"
OUT = ROOT / "Dataset" / "features"
# 赛题复盘逐码表。面议和未覆盖的编码保留为未知，开放上界不取中点。
PAY = {
    "0000001000": (0, 1000), "0100002000": (1000, 2000), "0200104000": (2001, 4000),
    "0400106000": (4001, 6000), "0600108000": (6001, 8000), "0800110000": (8001, 10000),
    "1000115000": (10001, 15000), "1500120000": (15000, 20000), "1500125000": (15000, 25000),
    "2000130000": (20000, 30000), "2500135000": (25000, 35000), "2500199999": (25000, np.inf),
    "3000150000": (30000, 50000), "3500150000": (35000, 50000), "5000170000": (50000, 70000),
    "70001100000": (70000, 100000), "100001150000": (100000, np.inf),
}
YEARS = {"103": 1, "305": 3, "510": 5, "1099": 10}
DEGREE = {"初中": 1, "高中": 2, "中技": 2, "中专": 2, "大专": 3, "本科": 4,
          "硕士": 5, "MBA": 5, "EMBA": 5, "博士": 6}
GROUPS = {
    "title": ["intent_title", "exp_title"],
    "body96": ["intent_body96", "exp_body96"],
    "body256": ["intent_body256", "exp_body256"],
    "preference": ["city_match", "live_match", "first_city", "role_match", "current_role_match",
                   "role_unknown"],
    "education": ["degree_gap", "degree_low", "degree_unknown"],
    "experience": ["years_gap", "years_low", "years_unknown"],
    "salary": ["pay_overlap", "pay_low", "pay_shortfall", "pay_unknown"],
    "profile": ["n_cities", "n_roles", "exp_chars_log", "exp_missing", "career_years", "career_unknown"],
    "posting": ["body_chars_log", "body_missing", "title_chars", "positions_log", "positions_unknown",
                "salary_min_log", "salary_spread", "min_degree", "required_years"],
}
COLS = sum(GROUPS.values(), [])


def load_inputs():
    pairs = pd.read_parquet(DATA / "pairs.parquet", columns=["user_id", "jd_no", "split"],
                            filters=[("split", "in", ["train", "validation"])])
    pairs = pairs.sort_values(["split", "user_id", "jd_no"], ignore_index=True)
    assert pairs["split"].value_counts().to_dict() == {"train": 330649, "validation": 72894}
    assert not pairs.duplicated(["user_id", "jd_no"]).any()
    assert pairs.groupby("user_id").split.nunique().max() == 1
    users = pd.read_parquet(DATA / "users.parquet").set_index("user_id").loc[pairs.user_id.unique()]
    jobs = pd.read_parquet(DATA / "jobs.parquet", columns=[
        "jd_no", "jd_title", "city", "jd_sub_type", "min_edu_level", "min_salary", "max_salary",
        "start_date", "min_years_code", "job_description", "require_nums",
    ]).set_index("jd_no").loc[pairs.jd_no.unique()]
    return pairs, users, jobs


def numeric_features(users, jobs, ui, ji):
    def user(col):
        return users[col].to_numpy()[ui]

    def job(col):
        return jobs[col].to_numpy()[ji]

    def num(col, idx):
        return col.to_numpy(dtype=np.float64, na_value=np.nan)[idx]

    def contains(fields, values):
        return np.fromiter((v in choices for choices, v in zip(fields, values)), dtype=bool)

    cities = user("desired_cities")
    roles = user("desired_roles")
    city = job("city")
    role = job("jd_sub_type")
    first = np.array([choices[0] if len(choices) else "" for choices in cities])
    deg = num(jobs.min_edu_level.map(DEGREE), ji)
    d_gap = num(users.degree.map(DEGREE), ui) - deg
    years = num(jobs.min_years_code.map(YEARS), ji)
    career = num(jobs.start_date.dt.year, ji) - num(users.work_start_year, ui)
    career[(career < 0) | (career > 60)] = np.nan
    gap = career - years
    lo, hi = np.array([PAY.get(v, (np.nan, np.nan)) for v in users.desired_salary_code])[ui].T
    minimum, maximum = num(jobs.min_salary, ji), num(jobs.max_salary, ji)
    valid_job = (minimum > 0) & (maximum >= minimum)
    valid = valid_job & ~np.isnan(lo)
    exp_len = num(users.experience.str.len().fillna(0), ui)
    job_len = num(jobs.job_description.str.len().fillna(0), ji)
    positions = num(jobs.require_nums, ji)
    invalid_n = ~np.isfinite(positions) | (positions >= 999)
    return {
        "city_match": contains(cities, city), "live_match": user("live_city_id") == city,
        "first_city": first == city, "role_match": contains(roles, role),
        "current_role_match": (user("current_role") == role) & pd.notna(role),
        "role_unknown": pd.isna(role),
        "degree_gap": d_gap, "degree_low": d_gap < 0, "degree_unknown": np.isnan(d_gap),
        "years_gap": gap, "years_low": gap < 0, "years_unknown": np.isnan(gap),
        "pay_overlap": valid & (minimum <= hi) & (maximum >= lo),
        "pay_low": valid & (maximum < lo),
        "pay_shortfall": np.where(valid, np.maximum(0, lo-maximum) / np.maximum(lo, 1), 0),
        "pay_unknown": ~valid,
        "n_cities": num(users.desired_cities.str.len(), ui),
        "n_roles": num(users.desired_roles.str.len(), ui),
        "exp_chars_log": np.log1p(exp_len), "exp_missing": exp_len == 0,
        "career_years": career, "career_unknown": np.isnan(career),
        "body_chars_log": np.log1p(job_len), "body_missing": job_len == 0,
        "title_chars": num(jobs.jd_title.str.len(), ji),
        "positions_log": np.log1p(np.where(invalid_n, 0, positions)), "positions_unknown": invalid_n,
        "salary_min_log": np.where(valid_job, np.log1p(minimum), 0),
        "salary_spread": np.where(valid_job, np.log(maximum / minimum), 0),
        "min_degree": deg, "required_years": years,
    }


def normalize(s):
    return re.sub(r"[\s|]+", " ", unicodedata.normalize("NFKC", s or "").lower()).strip()


def new_vectorizer():
    return TfidfVectorizer(analyzer="char", ngram_range=(2, 3), lowercase=False, min_df=3,
                           max_features=60000, sublinear_tf=True, dtype=np.float32)


def text_features(users, jobs, ui, ji, n_train):
    # 先按用户、岗位去重，三组文本用相同词表，避免正文实验同时改变标题向量。
    intent = [normalize(" ".join(values)) for values in users.desired_roles]
    exp = [normalize(s) for s in users.experience]
    title = [normalize(f"{x} {y or ''}") for x, y in zip(jobs.jd_title, jobs.jd_sub_type)]
    train_u = np.unique(ui[:n_train])
    train_j = np.unique(ji[:n_train])
    assert len(train_u) == 3146 and len(train_j) == 193412
    tfidf = new_vectorizer()
    tfidf.fit([intent[i] for i in train_u] + [exp[i] for i in train_u] + [title[i] for i in train_j])
    vocab = pd.DataFrame({"term": tfidf.get_feature_names_out(), "idf": tfidf.idf_})
    vocab.to_parquet(OUT / "vocabulary.parquet", index=False, compression="zstd")
    return paired_cosines(tfidf, intent, exp, title, jobs.job_description.to_numpy(), ui, ji,
                          lengths=(96, 256), verbose=True), len(vocab)


def paired_cosines(tfidf, intent, exp, title, body, ui, ji, lengths=(96,), verbose=False):
    """共享稀疏点积。标题、意向和经历已规范化，职责在这里先规范化再截断。"""
    q = {"intent": tfidf.transform(intent), "exp": tfidf.transform(exp)}
    # 按岗位稀疏批次做行点积，只算有记录的配对。
    order = np.argsort(ji, kind="stable")
    bounds = np.searchsorted(ji[order], np.arange(len(title)+1))
    cos = {col: np.zeros(len(ji), dtype=np.float32) for g in ["title", *(f"body{n}" for n in lengths)]
           for col in GROUPS[g]}
    for start in range(0, len(title), 3000):
        stop = min(len(title), start+3000)
        rows = order[bounds[start]:bounds[stop]]
        docs = [normalize(s)[:max(lengths)] for s in body[start:stop]]
        for name, seq in [("title", title[start:stop]),
                          *((f"body{n}", [s[:n] for s in docs]) for n in lengths)]:
            mat = tfidf.transform(seq)
            for ix in range(0, len(rows), 4096):
                piece = rows[ix:ix+4096]
                jobmat = mat[ji[piece]-start]
                for source, vectors in q.items():
                    score = vectors[ui[piece]].multiply(jobmat).sum(axis=1)
                    cos[f"{source}_{name}"][piece] = np.clip(np.asarray(score).ravel(), 0, 1)
        if verbose and start % 60000 == 0:
            print("已计算岗位", stop, "/", len(title), flush=True)
    return cos


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    pairs, users, jobs = load_inputs()
    ui = users.index.get_indexer(pairs.user_id)
    ji = jobs.index.get_indexer(pairs.jd_no)
    assert min(ui.min(), ji.min()) >= 0
    n_train = int(pairs.split.eq("train").sum())
    assert pairs.split.iloc[:n_train].eq("train").all()
    cosine, vocab_size = text_features(users, jobs, ui, ji, n_train)
    cosine.update(numeric_features(users, jobs, ui, ji))
    assert set(cosine) == set(COLS)
    table = pd.DataFrame({col: cosine[col].astype("float32") for col in COLS}).fillna(0)
    assert np.isfinite(table.to_numpy()).all()
    for part, cut in [("train", slice(0,n_train)), ("validation", slice(n_train,None))]:
        features = pd.concat([pairs.iloc[cut][["user_id", "jd_no"]], table.iloc[cut]], axis=1)
        features.to_parquet(OUT / f"{part}.parquet", index=False, compression="zstd")
    meta = {"columns": GROUPS, "vocabulary_size": vocab_size, "training_users": 3146,
            "training_jobs": 193412, "train_rows": n_train, "validation_rows": len(pairs)-n_train}
    (OUT / "schema.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print("训练与验证特征已保存。", len(COLS), "列，词表", vocab_size)


if __name__ == "__main__":
    build()
