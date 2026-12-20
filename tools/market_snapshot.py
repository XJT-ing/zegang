"""Local snapshot of employer-posted internship facts, using a conservative time window."""
from __future__ import annotations
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
import argparse
import json
from pathlib import Path
import re

from tools.market_collect import CHINA, SOURCES, BOARDS, market_key, private_folder, public_url
from tools.market_rules import limits_for, skill_sections
from workbench.matcher import skill_terms, _skills, _norm

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "Dataset" / "market"
CURRENT = FOLDER / "current.json"
TTL = 14
CATEGORIES = [
    ("机器人与感知", "机器人|具身|运控|遥操作|感知|slam|自动驾驶|运动控制|路径规划|智驾|无人机"),
    ("视觉与影像", "视觉|多模态|图像|影像|计算摄影|三维|相机|渲染|视频算法|光学|画质|影调|3d.?算法|重建|特效算法|点云"),
    ("硬件与嵌入式", "嵌入式|硬件|固件|电子|电源|电路|芯片|电机|射频|单片机|驱动开发|声学|通信|传感器|fpga|pcb"),
    ("数据分析", "数据分析|商业分析|数据科学|数据开发|数据工程|数仓|数据挖掘|策略分析|经营分析|数据运营|商业化分析"),
    ("算法与机器学习", "算法|大模型|ai.?研|机器学习|深度学习|强化学习|推理|模型训练|人工智能|自然语言|nlp|智能体|agent|智能算法"),
    ("软件与测试", "软件|前端|后端|服务端|开发|客户端|研发|测试|质量保障|运维|安卓|安全|架构|平台工程|系统工程|ios|java|android|c\\+\\+"),
    ("产品与运营", "产品|运营|电商|用户研究|策略|社群|客服|客户体验|商业化|解决方案"),
    ("市场与内容", "推广|营销|品牌|销售|市场|广告|传播|内容|视频|剪辑|kol|策划|公关|增长|商务|海外|设计|美术|创意|翻译"),
    ("制造与工程", "机械|结构|工艺|生产|制造|材料|供应链|品质|质量|工程师|装配"),
]
EXTRA = ["OpenGL","Vulkan","Unity","Unreal","CAD","Photoshop","Figma","Premiere","剪辑","拍摄","文案",
         "广告投放","用户调研","英语","日语","活动策划","社交媒体","电商","用户反馈","市场调研",
         "原型设计","需求分析","竞品分析","交互设计","内容运营","视频制作","测试用例","自动化测试","软件测试",
         "功能测试","性能测试","硬件测试","可靠性测试","测试方案","系统集成","嵌入式开发","串口通信","电路调试",
         "示波器","原理图","电源管理","元器件","焊接","模具","机械设计","结构设计","3D打印","建模","仿真",
         "标定","手眼标定","坐标变换","点云","定位","导航","三维重建","光学","成像","相机","画质","调色","图形学",
         "渲染","3DGS","高斯泼溅","计算摄影","数据处理","数据标注","数据清洗","数据采集","数据质量","实验分析",
         "特征工程","回归分析","模型评估","模型评测","模型部署","模型优化","端侧部署","推理加速","CUDA","TensorRT",
         "Transformer","LLM","Agent","RAG","NLP","推荐系统","模型微调","对比实验","消融实验","A/B测试","可视化",
         "Excel","PPT","PowerPoint","Axure","运营分析","指标体系","用户增长","用户体验","报告撰写","留存","转化率",
         "调研","项目管理","招聘","人力资源","融资","财务核算","财务分析","税务","会计","结算","账务","审计","订单","物流","采购","库存","成本分析","人才寻访","候选人","简历筛选","社媒","用户分析","KOL","社区运营","海外推广","3D建模","平面设计","工业设计","广告素材","图文编辑","脚本","音视频","创意策划","舆情","数据整理","商家","支付","风险管理","风控","金融","市场分析","产品调研","用户访谈","投放","销售","渠道","产品需求","需求文档","业务分析","数据监控","产品设计","策略分析","任务规划","物理仿真","模型量化","三维定位","特征提取","样本","效果评估","样本分析","观测","机械臂","强化学习","运动规划","运动学","传动","动力学","力控","加工","装配","结构件","测试报告","电气","电控","单片机","电机控制","通信协议","模组","手眼协同","传感器标定","AI应用","问答系统","模型训练","多模态模型","文本生成","大语言模型","推理","模型推理","跨部门协作","样机","供应链","算法优化","数据结构","单元测试","调试","接口开发",
         "分布式","网络协议","算法实现","图像采集","移动端","故障分析","音频","性能优化","标注","知识库","评测体系"]
PATTERNS = {word: re.compile((r"(?<![a-z0-9_])" if word[0].isascii() else "") + re.escape(_norm(word)) +
                             (r"(?![a-z0-9_])" if word[-1].isascii() else "")) for word in EXTRA}


def dictionary():
    d = skill_terms()
    for name in EXTRA:
        d.setdefault(name, [_norm(name)])
    for name, other in {"ROS": ["ros2", "ros 2"], "三维重建": ["3d重建"], "3DGS": ["gaussian splatting"],
                        "串口通信": ["uart", "串口"], "目标检测": ["object detection"],
                        "手眼标定": ["hand-eye"], "模型评估": ["模型评测"]}.items():
        d[name] = list(dict.fromkeys(d.get(name, [_norm(name)])+other))
    return d


def facts(text):
    t = _norm(text)
    return list(dict.fromkeys([*_skills(t), *(name for name, rx in PATTERNS.items() if rx.search(t))]))


def category(title):
    if re.search(r"招聘|人力资源|hrbp|财务|行政|法务|HR(?:实习|$)", title, re.I):
        return "综合支持"
    if re.search("视觉设计|视觉创意|品牌设计|aigc视觉|平面设计|visual design|marketing|design intern|海外销售|短视频出镜|主播|广告投放|brand |^imc|美术|剪辑师", title, re.I):
        return "市场与内容"
    if re.search("产品经理|产品运营|产品实习|运营实习|用户体验|产品策划", title):
        return "产品与运营"
    if re.search("数据工程|数据分析|数据开发|数据科学|数据管道|数仓|经营分析",title):
        return "数据分析"
    if re.search("结构设计|机械设计|机械结构", title):
        return "制造与工程"
    if re.search("硬件|嵌入式|电机|电路|固件|无线连接",title):
        return "硬件与嵌入式"
    if re.search("视频生成|计算机视觉|影像|视觉算法|视觉感知|眼动追踪|三维重建|深度估计|图形算法|画质|3D场景",title,re.I):
        return "视觉与影像"
    return next((key for key, expr in CATEGORIES if re.search(expr, title, re.I)), "综合支持")


def record(row, day):
    title, company, url = row["title"].strip(), row["company"], row["url"]
    if not public_url(company, url) or "深圳" not in row["label"] or "实习" not in row["label"]+title:
        raise ValueError("无效岗位来源、城市或性质")
    if re.search(r"[\x00-\x1f<>]|1[3-9]\d{9}|@", title):
        raise ValueError("不适合离线展示的标题")
    body = row["body"]
    # Remove common company introductions before indexing task vocabulary.
    body = re.sub(r"(?s)^团队介绍[：:].*?(?=\n(?:1[.、．]|岗位职责|职位描述))","",body)
    task, required, bonus = skill_sections(body, facts)
    tags = list(dict.fromkeys([*required, *task, *bonus]))[:24]
    typ = category(title)
    desc = ("详情提到　" if row.get("detail") else "列表提到　") + "、".join(tags) if tags else "方向线索　"+typ+"。具体职责请查看原站"
    info, months, req, description = limits_for(title,body,bool(row.get("detail")))
    return dict(id=market_key(company,url), company=company, title=title, location="深圳",
                url=url, source="market", category=typ, detail=bool(row.get("detail")), seen=day, end="", description=desc, requirements=req,
                months=months, published=row.get("published",""),
                required=[t for t in required if t in tags], bonus=[t for t in bonus if t in tags],
                skills=tags, degree=info.degree, days=info.days, years=sorted(info.years), info=description)


def compose(batches, previous, as_of, withdrawn=()):
    """Observations are not withdrawals. Retain unseen records with their own original observation time."""
    old = {x["id"]: x for x in previous.get("jobs", [])}
    incoming, report, duplicate = {}, {}, 0
    if previous.get("as_of","") > as_of.isoformat():
        raise ValueError("拒绝回退快照日期")
    for batch in batches:
        co = batch["company"]
        day = datetime.fromisoformat(batch["observed"]).astimezone(CHINA).date()
        if day != as_of or (co not in SOURCES and co not in BOARDS):
            raise ValueError("只接受本次核验日的公开来源")
        report[co] = dict(pages=batch["pages"], observed=len(batch["rows"]), incomplete=bool(batch["errors"]))
        for row in batch["rows"]:
            if row["company"] != co:
                raise ValueError("来源与单位不符")
            item = record(row, day.isoformat())
            key = item["id"]
            prior = incoming.get(key) or old.get(key)
            if prior and prior["url"] != item["url"]:
                raise ValueError("来源 ID 冲突")
            if (prior and prior["detail"] and not item["detail"] and prior["title"]==item["title"]
                and prior["seen"]==item["seen"]):
                # Never downgrade a same-day detail on a partial refresh.
                item = prior
            if key in incoming:
                duplicate += 1
            incoming[key] = item
    if not incoming:
        raise ValueError("未核验到任何岗位，保留上次成功版本")
    blocked = set(previous.get("withdrawn", [])) | set(withdrawn) | {key for b in batches for key in b.get("closed", [])}
    if any(not re.fullmatch(r"m\d{12,24}", k) for k in blocked):
        raise ValueError("不正确的撤回编号")
    source = {**old, **incoming}
    removed = blocked & source.keys()
    jobs, expired, merged = [], 0, set()
    for key, j in sorted(source.items(), key=lambda kv: (kv[1]["seen"], kv[0]), reverse=True):
        if key in removed:
            continue
        if (as_of-date.fromisoformat(j["seen"])).days >= TTL or (j["end"] and j["end"] < as_of.isoformat()):
            expired += 1
            continue
        signature = (j["company"], _norm(j["title"]), j["description"], j["requirements"])
        if signature in merged:
            duplicate += 1
            continue
        merged.add(signature)
        jobs.append(j)
    digest = sha256(json.dumps(jobs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    active = {j["id"] for j in jobs}
    counts = dict(current=len(jobs), employers=len({j["company"] for j in jobs}), received=len(incoming), duplicate=duplicate,
                  added=len(active-old.keys()), refreshed=len(active & incoming.keys() & old.keys()),
                  kept=len(active-incoming.keys()), expired=expired, withdrawn=len(removed))
    return dict(scope="public-listings-v1", as_of=as_of.isoformat(), version=digest, ttl=TTL,
                stats=counts, sources=report, withdrawn=sorted(blocked), jobs=jobs)


def read_snapshot(path=CURRENT):
    doc = json.loads(path.read_text("utf8"))
    if (doc["scope"] != "public-listings-v1" or
        any(j["source"] != "market" or not public_url(j["company"], j["url"]) or
            j["id"] != market_key(j["company"],j["url"]) for j in doc["jobs"])):
        raise ValueError("岗位快照校验失败")
    return doc


def save(doc):
    FOLDER.mkdir(exist_ok=True)
    content = json.dumps(doc, ensure_ascii=False, indent=2)+"\n"
    target = FOLDER / (doc["as_of"]+"-"+doc["version"]+".json")
    if not target.exists():
        target.write_text(content, encoding="utf8")
    if read_snapshot(target)["jobs"] != doc["jobs"]:
        raise ValueError("快照摘要冲突")
    # Publish the index only after an immutable version is complete.
    from os import replace
    temp = private_folder()/("current-"+doc["version"]+".json")
    temp.write_text(content,encoding="utf8")
    read_snapshot(temp)
    replace(temp, CURRENT)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--batch", required=True, nargs="+")
    p.add_argument("--withdraw", nargs="*", default=[])
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    data = []
    for batch in a.batch:
        if not re.fullmatch("[a-zA-Z0-9_-]+",batch):
            p.error("批次名称无效")
        path = private_folder()/batch
        if path.resolve() != path:
            p.error("不允许使用链接")
        for file in sorted(path.glob("*.json")):
            data.append(json.loads(file.read_text("utf8")))
    doc = compose(data, read_snapshot() if CURRENT.exists() else {}, datetime.now(CHINA).date(), a.withdraw)
    print(doc["stats"], Counter(j["category"] for j in doc["jobs"]), doc["version"])
    if a.write:
        save(doc)


if __name__ == "__main__":
    main()
