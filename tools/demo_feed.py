"""Versioned, offline, synthetic source. No production or user data is read."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2026-12-19"
SCOPE = "self-authored-demo"
# Stable keys. No real companies or third-party advertisements.
CARDS = [
    ("fw", "嵌入式固件开发实习生", "青屿智造", "深圳·南山", "为小型巡检车编写驱动，用 STM32 读取传感器并调试串口通信。", "本科及以上，每周至少三天。熟悉 C++，有 STM32 调试经历加分。"),
    ("iot", "嵌入式测试实习生", "晴川仪器", "深圳·宝安", "使用 STM32 复现设备通信异常，整理串口日志，对照测试步骤复测。", "本科及以上，每周三天。熟悉 Python，了解串口通信。"),
    ("vision", "计算机视觉算法实习生", "折光实验组", "深圳·南山", "用 Python 和 OpenCV 检查图像标注，训练目标检测模型，归纳误检。", "本科及以上，每周至少三天。熟悉 PyTorch 或图像处理。"),
    ("image", "图像处理实习生", "描光工坊", "深圳·福田", "用 OpenCV 和 Python 对比降噪方案，整理图像质量和耗时结果。", "面向2027届本科及以上学生，每周五天优先。"),
    ("data", "数据分析实习生", "青藤数据组", "深圳·南山", "用 SQL 整理活动记录，用 Python 清洗重复数据，解释周留存和订单变化。", "本科及以上，每周至少三天。熟悉 Excel，能说明数据口径。"),
    ("bi", "商业数据分析实习生", "北岸零售组", "深圳·龙岗", "用 SQL 合并门店数据，用 Excel 核对库存与销售趋势，维护周报。", "每周至少两天。熟悉数据清洗与可视化。"),
    ("robot", "机器人感知实习生", "海风机器人", "深圳·宝安", "联合调试传感器与相机，用 Python 分析时间同步问题，维护 ROS 节点。", "本科及以上，每周至少四天。熟悉 OpenCV。"),
    ("dev", "前端开发实习生", "松涛应用组", "广州·天河", "使用 JavaScript 制作适配移动端的表单组件，负责测试与交互优化。", "本科及以上，每周三天。熟悉 Git。"),
    ("backend", "后端开发实习生", "溪桥云端", "深圳·福田", "使用 Java 维护服务接口，用 SQL 定位查询性能问题，编写测试。", "本科及以上，每周三天。熟悉 Linux。"),
    ("ops", "产品运营实习生", "一棵树社区", "深圳·南山", "梳理用户反馈和产品需求，用 Excel 分析报名转化，复盘活动。", "本科及以上，每周至少三天。了解活动策划和用户研究。"),
    ("research", "计算机视觉研究实习生", "浅湾研究组", "深圳·南山", "用 PyTorch 设计图像分割对照实验，比较目标检测与分割误差。", "硕士及以上，每周至少五天。熟悉 Python。"),
    ("design", "产品设计实习生", "木棉设计组", "深圳·福田", "参与移动端产品设计，整理用户研究问题，改进页面的信息结构。", "本科及以上，每周到岗三天。提交个人作品集。"),
    ("hw", "嵌入式硬件开发实习生", "航迹电子组", "深圳·南山", "用示波器定位电源与通信故障，使用 STM32 进行硬件联调。", "本科及以上，每周至少五天。了解 PCB 设计和数字电路。"),
    ("close", "前端开发实习生", "旧批次示例", "深圳", "用 JavaScript 实现一个交互工具并整理测试。", "每周三天。"),
    ("past", "用户研究实习生", "截止示例", "深圳", "通过用户访谈分析产品使用过程并整理建议。", "本科及以上。"),
]


def batches():
    first = []
    for key, title, co, city, desc, req in CARDS:
        first.append(dict(key=key, revision=1, state="active", scope=SCOPE, title=title, company=co,
                          location=city, description=desc, requirements=req, seen="2026-12-15",
                          end="2026-12-17" if key == "past" else ""))
    edited = dict(first[0], revision=2, seen=AS_OF,
                  requirements="本科及以上，每周至少三天。熟悉 C++，了解 STM32 和串口通信。")
    first[0]["requirements"] = "本科及以上，每周至少四天。熟悉 C++。"
    closed = dict(key="close", revision=2, state="withdrawn", scope=SCOPE)
    return first, [edited, closed, first[2], first[0], first[-3]]


def apply(previous, events):
    # Copy on write: an invalid or contradictory batch leaves the last release intact.
    rows = previous.copy()
    stats = dict(added=0, updated=0, withdrawn=0, replayed=0, stale=0)
    for item in events:
        key = item["key"]
        if (item.get("scope") != SCOPE or not re.fullmatch("[a-z]{2,16}", key)
                or type(item["revision"]) is not int or item["revision"] <= 0
                or item["state"] not in ("active", "withdrawn")):
            raise ValueError("来源范围、岗位编号或版本无效")
        columns = {"scope", "key", "revision", "state"}
        if item["state"] == "active":
            columns.update(["title", "company", "location", "description", "requirements", "seen", "end"])
            if any(not isinstance(item[k], str) or (k != "end" and not item[k].strip())
                   for k in columns - {"revision"}):
                raise ValueError("缺少必要字段")
            date.fromisoformat(item["seen"])
            if item["end"]:
                date.fromisoformat(item["end"])
        if set(item) != columns:
            raise ValueError("含有发布白名单以外的字段")
        prior = rows.get(key)
        if prior and prior["revision"] > item["revision"]:
            stats["stale"] += 1
            continue
        if prior and prior["revision"] == item["revision"]:
            if prior != item:
                raise ValueError("同版本内容冲突，停止更新")
            stats["replayed"] += 1
            continue
        metric = "withdrawn" if item["state"] == "withdrawn" else "updated" if prior else "added"
        stats[metric] += 1
        rows[key] = item.copy()
    return rows, stats


def release(rows, as_of):
    from workbench.conditions import extract
    day = date.fromisoformat(as_of)
    jobs = []
    expired = 0
    for key, row in sorted(rows.items()):
        if row["state"] == "withdrawn":
            continue
        if row["end"] and date.fromisoformat(row["end"]) < day:
            expired += 1
            continue
        core = {k: row[k] for k in ("title", "company", "location", "description", "requirements", "seen", "end")}
        info = extract(core)
        jobs.append(dict(core, id="d_"+key, revision=row["revision"], source="demo", url="",
                         degree=info.degree, days=info.days, years=sorted(info.years), info=info.describe()))
    version = sha256(json.dumps(jobs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
    return dict(scope=SCOPE, as_of=as_of, version=version, jobs=jobs, expired=expired)


def build():
    batch1, batch2 = batches()
    first, a = apply({}, batch1[:-3] + batch1[-2:])
    second, b = apply(first, batch2)
    payload = release(second, AS_OF)
    replay, c = apply(second, batch2)
    if replay != second or payload != release(replay, AS_OF):
        raise ValueError("重复更新不一致")
    return payload, dict(initial=a, delta=b, replay=c, expired=payload["expired"],
                         active=len(payload["jobs"]), version=payload["version"])


if __name__ == "__main__":
    print(build()[1])
