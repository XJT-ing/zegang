"""历史三表读入、双格式核对、行为聚合与冷启动用户划分。"""
from collections import Counter
import csv
from itertools import zip_longest
from pathlib import Path
import re

import numpy as np
import pandas as pd

MISSING = {"", "-", r"\N", "null", "NULL"}
CONTACT = re.compile(
    r"[a-z0-9_.+-]+@[a-z0-9.-]+\.[a-z]{2,}|(?<!\d)(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}(?!\d)"
    r"|(?<!\d)0\d{2,3}[- ]\d{7,8}(?!\d)|(?:微信号?|QQ|WeChat)\s*[:：]\s*[a-z\d_-]{5,}", re.I
)
SPLIT_SIZES = {"train": 3146, "validation": 674, "test": 675}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_pair(data: Path, stem: str, audit: dict):
    """以 TXT 行为准。同序逐字段比较 CSV，遇到新差异立即停止。"""
    counts = Counter()
    with (data / (stem + ".txt")).open(encoding="utf-8-sig") as t, (
        data / (stem + ".csv")
    ).open(encoding="utf-8-sig", newline="") as c:
        head = next(t).rstrip("\r\n").split("\t")
        is_job = stem == "table2_jd"
        reader = csv.reader(c, delimiter="\t" if is_job else ",", strict=True)
        require([v.rstrip("\r\n") for v in next(reader)] == head, stem + " 表头不符")
        for idx, (raw, values) in enumerate(zip_longest(t, reader), 1):
            require(raw is not None and values is not None, stem + " 行数不符")
            row = raw.rstrip("\r\n").split("\t")
            if len(row) == 12 and stem == "table1_user":
                counts["missing_last_field"] += 1
                row.append("")
            if is_job:
                values[-1] = values[-1].rstrip("\r\n")
                if len(row) > len(head):
                    row = row[:12] + ["".join(row[12:-5])] + row[-5:]
                    counts["repaired_key"] += 1
            require(len(row) == len(head) == len(values), f"{stem} 第 {idx} 条列数错误")
            if (stem == "table1_user" and row[5] != values[5] and values[5].isdigit()
                    and values[5].zfill(len(row[5])) == row[5]):
                counts["csv_salary_lost_zeros"] += 1
                values[5] = row[5]
            require(row == values, f"{stem} 第 {idx} 条 TXT 与 CSV 不符")
            counts["rows"] += 1
            yield row
    audit[stem] = dict(counts)


def clean(value):
    value = value.strip()
    return None if value in MISSING else value


def split_values(value):
    return list(dict.fromkeys(v for part in (value or "").split(",") if (v := clean(part))))


def mask(text, counts, key):
    if text is None:
        return None
    text, total = CONTACT.subn("[联系方式]", text)
    if total:
        counts[key] += 1
    return text


def load_profiles(data, audit):
    contacts = Counter()
    records = []
    for row in read_pair(data, "table1_user", audit):
        (uid, city, wanted_cities, wanted_industries, wanted_roles, salary, industry, role,
         current_salary, degree, _, start, experience) = map(clean, row)
        records.append((uid, city, split_values(wanted_cities), split_values(wanted_industries),
                        split_values(wanted_roles), salary, industry, role, current_salary, degree,
                        int(start) if start and re.fullmatch(r"\d{4}", start) else None,
                        mask(experience, contacts, "experience")))
    users = pd.DataFrame(records, columns=[
        "user_id", "live_city_id", "desired_cities", "desired_industries", "desired_roles",
        "desired_salary_code", "current_industry", "current_role", "current_salary_code",
        "degree", "work_start_year", "experience"])
    users["work_start_year"] = users["work_start_year"].astype("Int16")
    records = []
    trim_degree = 0
    for row in read_pair(data, "table2_jd", audit):
        trim_degree += row[13] != row[13].strip()
        (jid, title, _, city, subtype, n, upper, lower, begin, end, travel, years,
         keywords, edu, _, _, _, description) = map(clean, row)
        records.append((jid, mask(title, contacts, "title"), city, subtype, n, lower, upper,
                        begin, end, travel, None if years == "-1" else years,
                        mask(keywords, contacts, "keywords"), edu,
                        mask(description, contacts, "job_description")))
    jobs = pd.DataFrame(records, columns=[
        "jd_no", "jd_title", "city", "jd_sub_type", "require_nums", "min_salary", "max_salary",
        "start_date", "end_date", "travel_code", "min_years_code", "keywords", "min_edu_level",
        "job_description"])
    for col in ("start_date", "end_date"):
        jobs[col] = pd.to_datetime(jobs[col], format="%Y%m%d", errors="raise")
    for col in ("min_salary", "max_salary", "require_nums"):
        values = pd.to_numeric(jobs[col], errors="raise").astype("Int32")
        jobs[col] = values.where(values > 0)
    jobs["salary_reversed"] = (jobs.min_salary > jobs.max_salary).fillna(False)
    jobs["dates_reversed"] = jobs.start_date > jobs.end_date
    for frame, col, n in [(users, "user_id", 4500), (jobs, "jd_no", 269534)]:
        require(len(frame) == n and frame[col].is_unique and frame[col].notna().all(), col)
    audit["masked_records_by_column"] = dict(contacts)
    audit["degree_whitespace_trimmed"] = trim_degree
    audit["salary_reversed"] = int(jobs.salary_reversed.sum())
    audit["dates_reversed"] = int(jobs.dates_reversed.sum())
    audit["multi_city_users"] = int((users.desired_cities.str.len() > 1).sum())
    audit["users_nulls"] = users.isna().sum().to_dict()
    audit["jobs_nulls"] = jobs.isna().sum().to_dict()
    return users, jobs


def split_users(pairs):
    ids = sorted(pairs["user_id"].unique())
    require(len(ids) == sum(SPLIT_SIZES.values()), "有效用户总数与方案不符")
    np.random.default_rng(42).shuffle(ids)
    groups = [group for group, n in SPLIT_SIZES.items() for _ in range(n)]
    splits = pd.DataFrame({"user_id": ids, "split": groups}).sort_values("user_id", ignore_index=True)
    pairs["split"] = pairs.user_id.map(splits.set_index("user_id").split)
    require(splits.user_id.is_unique and pairs.split.notna().all(), "用户划分有误")
    return splits


def load_actions(data, users, jobs, audit):
    # 三个二进制位各自取“曾经出现”。重复行计数和冲突标记只供审计。
    flags = {}
    for uid, jid, b, d, s in read_pair(data, "table3_action", audit):
        bits = int(b + d + s, 2)
        key = uid, jid
        old, freq, conflict = flags.get(key, (bits, 0, False))
        flags[key] = (bits | old, freq + 1, conflict or bits != old)
    uids, jids = set(users.user_id), set(jobs.jd_no)
    losses = Counter()
    for (u, j), (v, n, conflict) in flags.items():
        if u not in uids or j not in jids:
            losses["missing_user" if u not in uids else "missing_job"] += 1
            losses["raw_actions"] += n
            losses["ever_delivered"] += int(bool(v & 2))
            losses["joint_positive"] += int((v & 3) == 3)
    audit["excluded"] = dict(losses)
    audit["unique_before_join"] = len(flags)
    audit["repeated_pairs"] = sum(n > 1 for _, n, _ in flags.values())
    audit["conflicting_pairs"] = sum(conflict for _, _, conflict in flags.values())
    rows = [(u, j, v >> 2, (v >> 1) & 1, (v & 1) if v & 2 else None, int((v & 3) == 3),
             n, conflict) for (u, j), (v, n, conflict) in flags.items() if u in uids and j in jids]
    del flags
    frame = pd.DataFrame(rows, columns=["user_id", "jd_no", "browsed", "delivered",
                                       "satisfied_given_delivery", "joint_positive",
                                       "event_rows", "conflicting_flags"])
    for name in ("browsed", "delivered", "joint_positive"):
        frame[name] = frame[name].astype("uint8")
    frame["satisfied_given_delivery"] = frame["satisfied_given_delivery"].astype("UInt8")
    frame["event_rows"] = frame.event_rows.astype("int32")
    frame["delivery_without_browse"] = frame.delivered.eq(1) & frame.browsed.eq(0)
    require((len(frame), frame.jd_no.nunique(), frame.delivered.sum(), frame.joint_positive.sum(),
             frame.delivery_without_browse.sum()) == (473034, 249859, 61293, 28594, 1),
            "标签分布异常")
    require(frame.satisfied_given_delivery.isna().equals(frame.delivered.eq(0)), "条件标签范围异常")
    require(not frame.duplicated(["user_id", "jd_no"]).any(), "人岗主键重复")
    require(frame.event_rows.sum() + losses["raw_actions"] == 700938, "行为行数不守恒")
    return frame

def summarize(users, jobs, pairs):
    """全表描述性统计，禁止使用这里的标签或行为计数作推荐特征。"""
    u = users.set_index("user_id")
    j = jobs.set_index("jd_no")
    cities = u.desired_cities.map(set).to_dict()
    roles = u.desired_roles.map(set).to_dict()
    city = j.city.to_dict()
    role = j.jd_sub_type.to_dict()
    flow = Counter()
    for uid, jid, d, hit in pairs[["user_id", "jd_no", "delivered", "joint_positive"]].itertuples(
            index=False, name=None):
        city_ok, role_ok = city[jid] in cities[uid], role[jid] in roles[uid]
        for rule, matches in (("all", True), ("city", city_ok), ("role", role_ok), ("both", city_ok and role_ok)):
            if matches:
                flow[rule + "_pairs"] += 1
                flow[rule + "_deliveries"] += d
                flow[rule + "_joint"] += hit
    return dict(flow)


def build_history(data: Path, out: Path):
    audit = {}
    users, jobs = load_profiles(data, audit)
    pairs = load_actions(data, users, jobs, audit)
    split = split_users(pairs)
    training_jobs = set(pairs.loc[pairs.split == "train", "jd_no"])
    audit["split_seed"] = 42
    audit["splits"] = {
        name: {"users": int(part.user_id.nunique()), "pairs": len(part),
               "jobs": int(part.jd_no.nunique()),
               "unseen_job_pairs": int((~part.jd_no.isin(training_jobs)).sum())}
        for name, part in pairs.groupby("split", sort=True)}
    audit["filters"] = summarize(users, jobs, pairs)
    for name, df in (("users", users), ("jobs", jobs), ("pairs", pairs), ("user_split", split)):
        df.to_parquet(out / f"{name}.parquet", index=False, compression="zstd")
    return audit
