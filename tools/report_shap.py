"""离线 HTML 和可插入演示文稿的 SVG。页面只含统计量及固定案例的数值特征。"""
import argparse
from html import escape
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd

from . import explain_tree as T, history_data as D, model_io as io, shap_checks as C
from .diagnose_history import original_files, read


TITLE = dict(zip(D.FULL, [
    "意向与标题相似度", "经历与标题相似度", "意向与正文相似度", "经历与正文相似度",
    "意向城市匹配", "居住城市匹配", "首选城市匹配", "意向职位匹配", "当前职位匹配", "职位类别未知",
    "学历等级差", "学历不足", "学历信息未知", "工作年限差", "工作年限不足", "工作年限要求未知",
    "薪资区间重叠", "岗位薪资偏低", "薪资缺口比例", "薪资信息未知",
    "意向城市数", "意向职位数", "经历长度（对数）", "经历缺失", "估算工龄", "工龄未知",
    "正文长度（对数）", "正文缺失", "标题长度", "招聘人数（对数）", "人数未知",
    "薪资下限（对数）", "薪资区间宽度", "岗位最低学历", "岗位要求年限"
], strict=True))
TITLE.update(text="文本相似度", preference="城市与职位偏好", education="学历匹配",
             experience="经验匹配", salary="薪资匹配", profile="求职者属性",
             posting="岗位属性", rest="其余 30 项合计", title="标题相似度", body96="正文相似度")
CASES = {"TP": "投递 · 命中", "FP": "未投递 · 误报", "TN": "未投递 · 判对", "FN": "投递 · 漏判"}
MODES = {"pair": "按人岗对平均", "user": "按用户等权平均", "within": "同一用户内的贡献波动"}
TEAL, RUST, INK, DIM, GRID = "#08786e", "#bc502a", "#122f42", "#516b78", "#d8e2e6"
PALETTE = ("#256299", "#9a91ab", "#c25626")
TEMPLATE = Path(__file__).with_name("shap_report.html")


def number(x):
    return f"{x:+.5f}" if x else "0.00000"


def val(x):
    return f"{x:.5f}".rstrip("0").rstrip(".")


def table(headings, rows):
    head = "".join(f"<th>{k}</th>" for k in headings)
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def text(x, y, label, size=15, color=INK, anchor="start", weight=400):
    return (f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" text-anchor="{anchor}" '
            f'fill="{color}" font-weight="{weight}">{escape(str(label))}</text>')


def block(x, y, w, h, color, radius=0):
    return (f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{radius}" '
            f'fill="{color}"/>')


def line(x1, y1, x2, y2, color=GRID, dash="none"):
    return (f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{color}" stroke-dasharray="{dash}"/>')


def svg(title, height, elements):
    markup = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 {height}" '
              f'width="1080" height="{height}" role="img" aria-label="{escape(title)}" '
              'font-family="Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif">'
              f'<title>{escape(title)}</title>' + block(0, 0, 1080, height, "#ffffff") +
              text(26, 37, title, 22, INK, weight=700) + "".join(elements) + '</svg>')
    ET.fromstring(markup)
    return markup


def global_chart(s, mode, phi, x):
    attrs = s["features"]
    names = sorted(D.FULL, key=lambda k: -attrs[k][mode])[:10]
    maxval = attrs[names[0]][mode]
    marks = [text(26, 73, "特征", 14, DIM), text(247, 73, "贡献强度", 14, DIM),
             text(550, 73, "降低分数", 14, DIM), text(1040, 73, "提高分数", 14, DIM, "end")]
    for i, color in enumerate(PALETTE):
        marks += [block(704+111*i, 25, 12, 12, color, 2),
                  text(722+111*i, 37, ("低取值", "中取值", "高取值")[i], 14, DIM)]
    for tick in [-.3, -.15, 0., .15, .3]:
        px = 795+760*tick
        marks += [line(px, 85, px, 568, "#a2b6bf" if not tick else "#ebeff0"),
                  text(px, 589, f"{tick:g}", 13, DIM, "middle")]
    for i, k in enumerate(names):
        row = 110 + i*48
        f = attrs[k]
        marks += [text(26, row+5, f"{i+1:02d}", 13, DIM), text(57, row+5, TITLE[k], 16, INK, weight=600),
                  block(247, row-7, 175*f[mode]/maxval, 14, TEAL, 3),
                  text(503, row+5, f"{f[mode]:.5f}", 15, INK, "end")]
        # 以 0 为中心的等宽箱，两端合并尾部。按列中秩分三档，同值不拆开。
        _, inv, counts = np.unique(x[k].to_numpy(), return_inverse=True, return_counts=True)
        band = np.floor(3*(np.cumsum(counts)-counts*.5)/len(x)).astype(int)[inv]
        col = np.clip(np.rint(phi[:, D.FULL.index(k)] * 100), -30, 30).astype(int)
        hist = np.bincount(band*61 + col+30, minlength=183).reshape(3, 61)
        D.require(hist.sum() == s["n"], "分布缺少样本")
        for tier, histrow in enumerate(hist):
            for j in np.flatnonzero(histrow):
                height = 1.2 + 9 * np.sqrt(histrow[j]/hist.max())
                marks.append(block(795+(j-30)*7.6-3.45, row+(tier-1)*11-height/2,
                                   6.9, height, PALETTE[tier], 1))
    marks += [text(26, 620, "右图始终为全部人岗对的有符号 SHAP 值分布。每格宽 0.01，尾部并入两端，色带厚度随箱内样本数增加。", 14, DIM)]
    return svg(f"前十项特征  /  {MODES[mode]}", 641, marks)


def group_chart(groups):
    marks = [block(670, 24, 13, 13, TEAL, 2), text(690, 36, "按人岗对", 14),
             block(823, 24, 13, 13, "#7195b0", 2), text(844, 36, "按用户等权", 14)]
    for i, (key, g) in enumerate(sorted(groups.items(), key=lambda item: -item[1]["pair"])):
        y = 79+i*49
        marks += [text(27, y+5, TITLE[key], 17, INK, weight=600)]
        for j, stat in enumerate(("pair", "user")):
            offset = -13+j*16
            w = g[stat]*5500
            marks += [block(213, y+offset, w, 11, (TEAL, "#7195b0")[j], 2),
                      text(225+w, y+offset+11, f'{g[stat]:.5f}', 14)]
    marks.append(text(26, 427, "按行合计组内带符号的贡献，取绝对值后求均值。组内正负作用可以抵消。", 14, DIM))
    return svg("七组特征的平均贡献强度", 450, marks)


def waterfall(title, steps, base, end, threshold=None):
    points = np.r_[base, base+np.cumsum([r["delta"] for r in steps])]
    np.testing.assert_allclose(points[-1], end, atol=1e-10, rtol=0)
    lo, hi = min(points), max(points)
    if threshold is not None:
        lo, hi = min(lo, threshold), max(hi, threshold)

    def axis(q):
        return 295+520*(q-lo)/max(hi-lo, .001)

    marks = [text(26, 81, "带符号贡献", 14, DIM), text(934, 81, "变化量", 14, DIM, "end"),
             text(1052, 81, "累计值", 14, DIM, "end"), line(25, 94, 1055, 94)]
    if threshold is not None:
        th = axis(threshold)
        marks += [line(th, 98, th, 423, "#90612a", "5 4"),
                  text(th, 80, f"原始阈值 {threshold:.4f}", 14, "#805224", "middle")]
    marks += [text(26, 124, "起点 · 基准值" if threshold is not None else "起点 · 同模型基准相抵", 16),
              text(1052, 124, f"{base:.5f}", 16, INK, "end"), block(axis(base)-4, 115, 8, 8, INK, 4)]
    for i, (a, b, item) in enumerate(zip(points, points[1:], steps)):
        row = 161+i*43
        color = TEAL if b >= a else RUST
        marks += [text(26, row+6, TITLE[item["name"]], 17), line(axis(a), row-41, axis(a), row-10, "#9daeb5","3 2"),
                  block(min(axis(a), axis(b)), row-10, max(abs(axis(a)-axis(b)), 1), 20, color, 2),
                  block(axis(b)-2, row-12, 4, 24, color), text(934, row+6, number(item["delta"]), 16, color, "end", 600),
                  text(1052, row+6, f"{b:.5f}", 16, INK, "end")]
    marks += [line(25, 404, 1055, 404), text(26, 435, "原始输出" if threshold is not None else "原始输出差 A − B",17, INK,weight=700),
              line(axis(end), 388, axis(end), 431, INK, "3 2"), block(axis(end)-5, 425, 10, 10, INK, 5),
              text(1052, 435, f"{end:.5f}", 17, INK, "end", 700),
              text(26, 472, "绿色向右增加原始分，橙色向左降低原始分。取绝对值最大的五项，其余 30 项按符号加总。", 14, DIM)]
    return svg(title, 495, marks)


def tabs(key, panels, active):
    # 原生单选按钮和 CSS，无脚本即可切换；打印时显示全部。
    fields, labels, sections = [], [], []
    for name, (label, body) in panels.items():
        target = f"{key}-{name}"
        checked = " checked" if name == active else ""
        fields.append(f'<input class="switch" type="radio" name="{key}" id="{target}"{checked}>')
        labels.append(f'<label for="{target}">{escape(label)}</label>')
        sections.append(f'<div class="panel {target}">{body}</div>')
    return ('<div class="choose">'+"".join(fields)+'<div class="labels">'+"".join(labels)+
            '</div>'+"".join(sections)+'</div>')


def local_detail(a):
    terms = a["linear"]["terms"]
    lines = sorted(range(len(D.FULL)), key=lambda i: -abs(a["phi"][i]))
    t = table(["特征", "模型输入", "TREE 贡献", "ALL 线性贡献"],
              [(TITLE[D.FULL[i]], val(a["x"][i]), number(a["phi"][i]), number(terms[i])) for i in lines])
    return (f'<details><summary>核对 35 项输入与两种模型的贡献</summary><p>ALL 逻辑回归的截距为 '
            f'{a["linear"]["intercept"]:.5f}，用标准化输入乘系数后加和，转换得分 {a["linear"]["score"]:.5f}。'
            '最后一列单独解释 ALL，不能与 TREE 的 SHAP 值相加。</p>'+t+'</details>')


def model_panels(s, figures):
    panels = {}
    for k, item in s["examples"].items():
        a = item["example"]
        label = k+" "+CASES[k]
        if a is None:
            panels[k] = (label, "<p>本组没有样本。</p>")
            continue
        figures[k] = waterfall(label+"  /  从基准值到原始输出", a["waterfall"], a["base"], a["raw"], s["threshold_raw"])
        panels[k] = (label, f'<p class="readout">组内共 {item["count"]:,} 对　·　原始输出 {a["raw"]:.5f}　·　'
                     f'转换得分 <b>{a["score"]:.5f}</b>　·　阈值 {s["threshold"]:.5f}</p>'+
                     figures[k]+local_detail(a))
    return tabs("case", panels, "FN")


def pair_details(r, figures):
    if r is None:
        return "<p>未找到符合条件的同人案例。</p>"
    a, b = r["higher"], r["delivered"]
    figures["gap"] = waterfall("为何岗位 A 排在 B 前面？  /  贡献差 A − B", r["waterfall"], 0, r["raw_gap"])
    rows = sorted(range(len(D.FULL)), key=lambda i: -abs(r["difference"][i]))
    t = table(["特征", "A 输入", "B 输入", "A 贡献", "B 贡献", "贡献差 A − B"],
              [(TITLE[D.FULL[i]], val(a["x"][i]), val(b["x"][i]), number(a["phi"][i]),
                number(b["phi"][i]), number(r["difference"][i])) for i in rows])
    return (f'<p>在前十名均未投递、且第十名得分严格高于最高分投递岗的 {r["eligible"]} 人中，'
            f'按两个岗位得分差的中位数取样。这位求职者有 {r["candidates"]} 个候选，投递过 {r["positives"]} 个。</p>'
            + table(["岗位", "实际行为", "排名", "模型得分", "原始输出"],
                    [("A", "未投递", 1, f'{a["score"]:.5f}', f'{a["raw"]:.5f}'),
                     ("B", "已投递", r["rank_start"], f'{b["score"]:.5f}', f'{b["raw"]:.5f}')])
            + figures["gap"]+'<details><summary>逐列比较这两个岗位</summary>'+t+'</details>')


def feature_table(s):
    rows = []
    for k, a in sorted(s["features"].items(), key=lambda item: -item[1]["pair"]):
        rows.append((TITLE[k]+'<small>'+k+'</small>', a["splits"],
                     *[f'{a[key]:.5f} <small>第 {a[key+"_rank"]} 名</small>' for key in MODES],
                     f'{100*a["positive"]/s["n"]:.1f}%', f'{100*a["negative"]/s["n"]:.1f}%'))
    return table(["特征", "分裂数", "人岗对平均", "用户等权", "同人波动", "正贡献", "负贡献"], rows)


def fill(s, check):
    figures, panels = {}, {}
    phi, x = check
    for mode, title in MODES.items():
        figures[mode] = global_chart(s, mode, phi, x)
        panels[mode] = (title, figures[mode])
    figures["groups"] = group_chart(s["groups"])
    refs = table(["移除的特征组", "完整模型减移除组的 NDCG@10", "95% 区间", "AP 差值"],
                 [(TITLE[k], number(z["delta"]), f'[{z["low"]:.5f}, {z["high"]:.5f}]', number(z["ap_delta"]))
                  for k,z in s["linear_ablation"].items()])
    fragments = {"GLOBAL": tabs("view", panels, "pair"), "COLUMNS":feature_table(s),
                 "GROUPS":figures["groups"], "ABLATION": refs, "LOCAL":model_panels(s, figures),
                 "RANK":pair_details(s["ranking"], figures)}
    return figures, fragments


def render(run_id, version, verify=False):
    source, dest = T.locations(run_id, version)
    original_files(source)
    s, meta = C.read_validated(dest)
    audit = read(dest / "sensitivity.json")
    D.require(audit["summary_sha256"] == meta["files"]["summary.json"] and
              audit["script_sha256"] == io.digest(C.__file__), "请先复核置空实验")
    D.require(D.FULL == s["columns"] and s["model"] == "history-v1/TREE", "要求原 TREE")
    # 手写案例解读仅适用于这组基线数据和固定选择规则。
    D.require(meta["files"]["summary.json"] == "0650ab1e0e79c8431ea5ba65ea417c40220c7b4effe7ce43aa394ac03f82defd",
              "结果与基线不同，请先更新案例文字")
    x = pd.read_parquet(D.F.OUT/"validation.parquet", columns=D.FULL)
    with np.load(dest/"contributions.npz", allow_pickle=False) as z:
        figures, fragments = fill(s, (z["contributions"][:, :-1], x))
    html = TEMPLATE.read_text(encoding="utf8")
    for key, markup in fragments.items():
        html = html.replace("{{"+key+"}}", markup)
    D.require("{{" not in html and all(z not in html for z in ("user_id","jd_no","job_description","<script")),
              "页面残留占位符、键或脚本")
    files = {**{f"figures/{k}.svg": content for k,content in figures.items()},
             "原始LightGBM_SHAP解释.html":html}
    if not verify:
        D.require(not (dest/"figures").exists() and not any((dest/k).exists() for k in files), "页面已存在")
        (dest/"figures").mkdir()
    for name, contents in files.items():
        if verify:
            D.require((dest/name).read_text(encoding="utf8") == contents, f"页面或图形不符 {name}")
        else:
            (dest/name).write_text(contents, encoding="utf8")
    print("已核对离线报告及", len(figures), "幅矢量图")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-id", required=True)
    p.add_argument("--version", default="tree-v1")
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    render(args.run_id, args.version, args.verify)
