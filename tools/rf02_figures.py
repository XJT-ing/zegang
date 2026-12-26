"""Reproducible Chinese figures, drawn from the unrounded validation statistics."""
from io import BytesIO

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np

from .report_shap import TITLE

INK = "#142f41"
MUTED = "#496575"
TEAL = "#00796f"
RUST = "#bc4928"
BLUE = "#325f9f"
LINE = "#dae5e9"
GREY = "#879398"
font_manager.findfont("Microsoft YaHei", fallback_to_default=False)
mpl.rcParams.update({"font.family": "Microsoft YaHei", "font.size": 11, "axes.unicode_minus": False,
                     "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": INK,
                     "xtick.major.size": 0, "ytick.major.size": 0, "axes.linewidth": 0,
                     "axes.grid": False, "savefig.facecolor": "white", "figure.facecolor": "white"})


def canvas(no, title, note, height=7.3, width=12):
    fig = plt.figure(figsize=(width, height))
    fig.text(.043, 1-.36/height, no, color=TEAL, weight="bold", size=12, va="center")
    fig.text(.099, 1-.35/height, title, size=19, weight="bold", va="center")
    fig.text(.043, 1-.79/height, note, color=MUTED, size=10.5, va="center")
    return fig


def render(fig, footer):
    h = fig.get_figheight()
    fig.text(.043, .26/h, footer, color=MUTED, size=10, va="center")
    buffer = BytesIO()
    fig.savefig(buffer, format="png", dpi=165, metadata={"Software": "Zegang RF02 / Matplotlib"})
    plt.close(fig)
    return buffer.getvalue()


def grid(ax, zero=False):
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=LINE, linewidth=.8)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]))
    ax.tick_params(pad=8)
    if zero:
        ax.axvline(0, color=MUTED, lw=1, zorder=1)


def importance(rows, groups):
    title = "七组特征对 RF02 分数的影响幅度" if groups else "RF02 影响幅度最大的十项特征"
    fig = canvas("02" if groups else "01", title,
                 "验证集 72,894 条人岗记录，674 名用户。横条为每条记录的平均绝对贡献，单位为 RF02 正类分数。")
    ax = fig.add_axes([.22, .158, .49, .64])
    grid(ax)
    y = np.arange(len(rows))
    values = [r["pair"] for r in rows]
    ax.barh(y, values, height=.49, color=[TEAL if i < 2 else "#598697" for i in y], zorder=2)
    ax.set_yticks(y, [r["label"] for r in rows], fontsize=11.5)
    ax.set_xlim(0, max(values)*1.05)
    ax.set_ylim(len(rows)-.5, -.5)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.3f}"))
    cols = [(.785, "按记录", "pair"), (.874, "用户等权", "user"),
            (.961, "组内抵消后占比" if groups else "同人波动", "share" if groups else "within")]
    for loc, label, field in cols:
        fig.text(loc, .819, label, ha="right", fontsize=9.3, color=MUTED)
        for i, r in enumerate(rows):
            value = f"{r[field]:.1%}" if field == "share" else f"{r[field]:.5f}"
            fig.text(loc, .798-(i+.5)*.64/len(rows), value, fontsize=11,
                     weight="bold" if field == "pair" else "normal", ha="right", va="center")
    for i in y:
        fig.text(.046, .798-(i+.5)*.64/len(rows), f"{i+1:02d}", color=MUTED, va="center", size=10)
    foot = ("每行先把同组贡献带符号相加，再取绝对值。占比以七组平均幅度之和为分母，各组特征数不同。"
            if groups else "同人波动衡量同一人各岗位的贡献偏离个人均值的幅度，再按用户等权平均。绝对贡献不区分加分和减分。")
    return render(fig, foot)


def comparison(rows, checks):
    fig = canvas("10", "RF02 与原 LightGBM 的特征排名和组占比",
                 "相同的 72,894 条验证记录。依据各自路径贡献的绝对值均值排序。RF02 用正类分数，原 TREE 用对数几率。", 8.2, 14)
    union = [r for r in rows if r["kind"] == "feature" and min(r["RF02_rank"], r["TREE_rank"]) <= 10]
    groups = [r for r in rows if r["kind"] == "group"]
    fig.text(.043, .815, f"前十特征中有 {len(checks['overlap'])} 项重合", size=13, weight="bold")
    fig.text(.497, .815, "各组平均贡献幅度占七组总和的比例", size=13, weight="bold")
    for x, text, color in [(.043, "至少一方排前十", MUTED), (.281, "RF02", TEAL), (.352, "TREE", BLUE),
                           (.427, "RF 名次变化", MUTED), (.895, "RF02", TEAL), (.96, "TREE", BLUE)]:
        fig.text(x, .754, text, color=color, size=10, ha="left" if x < .1 else "right", weight="bold")
    for j, row in enumerate(union):
        y = .71-.565*j/(len(union)-1)
        gain = row["RF02_rank_gain"]
        fig.text(.043, y, row["label"], size=11, va="center")
        for x, model, color in [(.281, "RF02", TEAL), (.352, "TREE", BLUE)]:
            rank = row[model+"_rank"]
            fig.text(x, y, str(rank), size=11, weight="bold" if rank <= 10 else "normal",
                     color=color if rank <= 10 else MUTED, ha="right", va="center")
        fig.text(.427, y, f"{gain:+d}" if gain else "0", size=11, va="center", ha="right",
                 color=TEAL if gain > 0 else RUST if gain < 0 else MUTED)
    ax = fig.add_axes([.615, .125, .215, .612])
    grid(ax)
    ax.set_xlim(0, .31)
    ax.set_ylim(6.5, -.5)
    ax.set_yticks(np.arange(7), [r["label"] for r in groups], size=10.5)
    ax.set_xticks([0, .1, .2, .3], ["0", "10%", "20%", "30%"])
    for j, row in enumerate(groups):
        for x, model, dy, color in [(.895, "RF02", -.15, TEAL), (.96, "TREE", .15, BLUE)]:
            share = row[model+"_share"]
            ax.barh(j+dy, share, height=.235, color=color)
            fig.text(x, .737-(j+.5)*.612/7, f"{share:.1%}", ha="right", va="center", size=11, color=color)
    return render(fig, "名次变化为 TREE 名次减 RF02 名次，正数表示在 RF02 中更靠前。组内先按行带符号相加，再取绝对值求均值。")


def swarm_positions(values, rng):
    # Horizontal coordinates are the original contributions. Spread each narrow bin
    # vertically using a symmetric stack, with square-root compression for dense bins.
    bins = np.floor(values/.00021).astype(int)
    order = np.lexsort((rng.random(len(bins)), bins))
    _, starts, counts = np.unique(bins[order], return_index=True, return_counts=True)
    per_row = np.repeat(counts, counts)
    within = np.arange(len(order))-np.repeat(starts, counts)
    offset = ((within+.5)/per_row-.5)*.83*np.sqrt(per_row/counts.max())
    result = np.empty(len(order))
    result[order] = offset
    return result


def beeswarm(x, matrix, top):
    from .history_data import FULL
    fig = canvas("03", "RF02 前十项特征的贡献分布",
                 "每行包含验证集全部 72,894 条记录。点在零线右侧表示该项加分，在左侧表示减分。", 8.6, 13)
    ax = fig.add_axes([.194, .136, .765, .677])
    cmap = mpl.colors.LinearSegmentedColormap.from_list("rf02", ["#24559f", "#4389b6", "#9686a8", "#e47c51", "#bc342e"])
    missing = dict(exp_body96=(x.exp_missing+x.body_missing)>0, pay_overlap=x.pay_unknown,
                   exp_title=x.exp_missing, intent_title=x.n_roles==0, salary_min_log=x.salary_min_log==0,
                   pay_shortfall=x.pay_unknown, exp_chars_log=x.exp_missing, salary_spread=x.salary_min_log==0,
                   degree_low=x.degree_unknown, career_years=x.career_unknown)
    rng = np.random.default_rng(42)
    grid(ax, True)
    for i, k in enumerate(top):
        valid = ~missing[k].to_numpy(bool)
        _, inv, counts = np.unique(x[k].to_numpy()[valid], return_counts=True, return_inverse=True)
        ranks = np.cumsum(counts)-counts*.5
        levels = (ranks-ranks[0])/max(np.ptp(ranks), 1)
        rgba = np.tile(mpl.colors.to_rgba("#717b7d"), (len(x), 1))
        rgba[valid] = cmap(levels[inv])
        phi = matrix[:, FULL.index(k)]
        y = i+swarm_positions(phi, rng)
        order = rng.permutation(len(x))
        ax.axhline(i, lw=.55, color=LINE, zorder=0)
        ax.scatter(phi[order], y[order], c=rgba[order], s=2.8, alpha=.6, linewidths=0, zorder=2)
    ax.set_xlim(-.045, .08)
    ax.set_xticks(np.arange(-.04, .081, .01))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:+.2f}" if abs(v) > 1e-10 else "0"))
    ax.set_yticks(np.arange(len(top)), [TITLE[k] for k in top], size=11)
    ax.set_ylim(len(top)-.5, -.5)
    ax.set_xlabel("单项贡献（RF02 正类分数）", labelpad=7)
    cb = fig.add_axes([.232, .851, .19, .014])
    cb.imshow(np.linspace(0, 1, 256)[None, :], aspect="auto", cmap=cmap)
    cb.axis("off")
    fig.text(.22, .858, "低取值", ha="right", va="center", size=10)
    fig.text(.433, .858, "高取值", va="center", size=10)
    fig.text(.52, .858, "灰色表示未知或缺失", va="center", size=10, color="#657073")
    fig.text(.957, .858, "横轴保留全部极值", color=MUTED, ha="right", va="center", size=10)
    return render(fig, "颜色按每项有效取值的相对次序确定，同值同色。点群越厚表示附近样本越多，厚度按各行密度分别缩放。")


def directions(rows):
    fig = canvas("04", "五项特征在不同取值下的平均贡献",
                 "RF02 验证集。每项覆盖 72,894 条记录。绿色为加分，橙色为减分，所有横条共用一个分数刻度。", 12.6)
    labels = dict(exp_body96="经历与岗位正文相似度（规范化后前 96 字符）", pay_overlap="薪资区间重叠",
                  exp_chars_log="经历长度（按原字符数分组，模型使用对数）",
                  degree_gap="学历等级差", years_gap="工作年限差")
    slots, titles = [], []
    pos, last = -.1, None
    for row in rows:
        if row["feature"] != last:
            last = row["feature"]
            titles.append((pos, labels[last]))
            pos += 1
        slots.append(pos)
        pos += 1
    ax = fig.add_axes([.355, .077, .477, .817])
    ax.set_ylim(pos-.25, -.75)
    ax.set_yticks([])
    grid(ax, True)
    mx = max(abs(r["mean_signed"]) for r in rows)
    ax.set_xlim(-mx*1.11, mx*1.11)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:+.3f}" if v else "0"))
    def label(loc, y, text, **style):
        fig.text(loc, .077+.817*(pos-.25-y)/(pos+.5), text, va="center", **style)
    for xx, name in [(.043, "特征与取值"), (.316, "记录数"), (.956, "平均带符号贡献")]:
        fig.text(xx, .911, name, color=MUTED, ha="left" if xx < .1 else "right", size=10)
    for y, title in titles:
        label(.043, y, title, size=11, weight="bold",
              bbox=dict(facecolor="white", edgecolor="none", pad=1))
    for y, row in zip(slots, rows):
        val = row["mean_signed"]
        color = TEAL if val >= 0 else RUST
        label(.061, y, row["bucket"], size=10.5, color=MUTED if row["missing"] else INK)
        label(.316, y, f"{row['n']:,}", ha="right", size=10)
        ax.barh(y, val, height=.52, color=color)
        label(.956, y, f"{val:+.6f}", ha="right", size=10.5, color=color, weight="bold")
    return render(fig, "各档只汇总该项本身的贡献。未知值单列，组均值不代表每条记录的方向，也不能推断修改简历后的得分变化。")


def waterfall(key, obj):
    gap = key == "gap"
    row = obj["A_minus_B"] if gap else obj["cases"][key]
    steps = row["waterfall"]
    values = [r["delta"] for r in steps]
    base = 0. if gap else row["base"]
    score = row["score_gap"] if gap else row["score"]
    path = np.r_[base, base+np.cumsum(values)]
    subtitles = dict(TP="实际投递，判为投递", FP="未见投递，判为投递", TN="未见投递，判为未投递",
                     FN="实际投递，判为未投递")
    numbers = dict(TP="05", FP="06", TN="07", FN="08", gap="09")
    if gap:
        a, b = [obj["cases"][k]["score"] for k in ("higher", "delivered")]
        title = "同人错排中的贡献差 A 减 B"
        note = f"固定验证案例。A 未投递，得分 {a:.6f}，B 已投递，得分 {b:.6f}。两岗共用 RF02 基准分，作差后抵消。"
    else:
        title = key+"    "+subtitles[key]
        note = f"固定验证案例。RF02 分数 {score:.6f}，冻结阈值 {row['threshold']:.6f}，分数减阈值为 {row['margin']:+.6f}。"
    fig = canvas(numbers[key], title, note, 7.25, 12.6)
    ax = fig.add_axes([.25, .155, .475, .655])
    low, high = min(path), max(path)
    if not gap:
        low, high = min(low, row["threshold"]), max(high, row["threshold"])
        ax.axvline(row["threshold"], color="#856820", linestyle=(0, (4, 3)), linewidth=1.5)
        ax.text(row["threshold"], -.54, "冻结阈值", ha="center", va="bottom", size=10, color="#856820")
    else:
        ax.axvline(0, color=MUTED, linestyle="--")
    pad = (high-low)*.09
    ax.set_xlim(low-pad, high+pad)
    ax.set_ylim(7.53, -.69)
    ax.set_yticks(np.arange(8), [("起点" if gap else "基准分")]+[TITLE[s["name"]] for s in steps]+
                  [("最终分差" if gap else "最终分数")], fontsize=11.5)
    ax.get_yticklabels()[-1].set_weight("bold")
    grid(ax)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.3f}"))
    for loc, name in [(.043, "贡献差来源" if gap else "特征"), (.844, "本项差值" if gap else "本项贡献"),
                      (.957, "累计分差" if gap else "累计分数")]:
        fig.text(loc, .836, name, ha="left" if loc < .1 else "right", color=MUTED, size=10)
    def number(y, value, x=.957, color=INK, delta=False):
        fig.text(x, .155+.655*(7.53-y)/8.22, f"{value:+.6f}" if delta else f"{value:.6f}",
                 color=color, ha="right", va="center", weight="bold" if delta or y == 7 else "normal", size=11.2)
    for y, loc in [(0, base), (7, score)]:
        ax.scatter([loc], [y], s=77, c=INK, zorder=5)
        number(y, loc)
    for i, (left, right, val) in enumerate(zip(path, path[1:], values), 1):
        color = TEAL if val > 0 else RUST
        ax.plot([left, left], [i-1, i], ls=":", lw=1.25, c=MUTED, zorder=1)
        ax.barh(i, val, left=left, height=.46, color=color, zorder=3)
        ax.plot([right]*2, [i-.26, i+.26], color=color, lw=2.4, zorder=4)
        number(i, val, .844, color, True)
        number(i, right)
    ax.plot([score, score], [6.2, 7], ls=":", lw=1.25, c=MUTED)
    ax.axhline(6.55, color=LINE)
    foot = ("向右表示该项让 A 相对占优，向左表示让 B 相对占优。按差值绝对值列出前五项，其余 30 项按符号相加。"
            if gap else "从上往下累加，向右加分，向左减分。列出绝对贡献最大的五项，其余 30 项按符号相加。分类使用未舍入分数。")
    return render(fig, foot)
