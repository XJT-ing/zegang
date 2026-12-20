"""从清洗审计 JSON 生成两张辅助图。不训练模型，不读取个人原文。"""
import json
from pathlib import Path
from check_env import configure_cache

ROOT = Path(__file__).resolve().parents[1]


def main():
    configure_cache()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties

    data = json.loads((ROOT / "Dataset/processed/audit.json").read_text(encoding="utf-8"))["history"]
    out = ROOT / "results" / "data"
    out.mkdir(parents=True, exist_ok=True)
    base = Path("C:/Windows/Fonts/msyh.ttc")
    normal = FontProperties(fname=str(base)) if base.exists() else FontProperties(family="sans-serif")
    bold = FontProperties(fname=str(base.with_name("msyhbd.ttc"))) if base.exists() else normal
    navy, teal, cyan, muted = "#172F48", "#007969", "#2868A1", "#52687A"

    def canvas(title, desc):
        fig = plt.figure(figsize=(12, 6.75), facecolor="white")
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, 120)
        ax.set_ylim(0, 67.5)
        ax.axis("off")

        def label(x, y, text, size=13, color=navy, strong=False, align="left"):
            ax.text(x, y, text, fontsize=size, va="center", ha=align, color=color,
                    fontproperties=bold if strong else normal)

        label(5, 61, title, 23, strong=True)
        label(5, 55.5, desc, 13, muted)
        ax.plot([5, 115], [9.2, 9.2], color="#D0DFE4", lw=1)
        return fig, ax, label

    f = data["filters"]
    stages = [
        ("原始行为记录", data["table3_action"]["rows"], "行"),
        ("归并重复人岗对", data["unique_before_join"], "对"),
        ("能关联双方资料", f["all_pairs"], "对"),
        ("记录过投递", f["all_deliveries"], "对"),
        ("投递且记录认可", f["all_joint"], "对"),
    ]
    fig, ax, label = canvas("从行为记录到双向反馈样本",
                            "按用户和岗位归并重复记录，再关联双方资料。最后两行是可用样本中的正例。")
    for i, (title, count, unit) in enumerate(stages):
        y = 48 - 8.4 * i
        label(5, y, title, 14)
        ax.barh(y, 66 * count / stages[0][1], height=4.7, left=29,
                color=["#BDCFDC", "#91B2CA", cyan, "#39A798", teal][i])
        label(114, y, f"{count:,} {unit}", 15, strong=True, align="right")
    label(5, 5.3, f"可用配对中 {f['all_deliveries']/f['all_pairs']:.2%} 记录过投递，已投递配对中 "
                    f"{f['all_joint']/f['all_deliveries']:.2%} 记录过招聘方认可。认可不代表录用。", 12, muted)
    fig.savefig(out / "01_sample_flow.png", dpi=150)
    plt.close(fig)

    fig, ax, label = canvas(f"城市与职类同时精确匹配，只保留 {f['both_deliveries']/f['all_deliveries']:.2%} 的历史投递",
                            "分母固定为筛选前的全部正例。用户可填多个意向城市和职类，任一原值相等即视为匹配。")
    for x, color, name in [(28, cyan, "投递保留率"), (56, teal, "投递且认可保留率")]:
        ax.barh(49, 3.6, height=1.7, left=x, color=color)
        label(x+4.8, 49, name, 12)
    for i, (key, title) in enumerate([("all", "不筛选"), ("city", "仅城市匹配"),
                                       ("role", "仅职类匹配"), ("both", "两项同时匹配")]):
        y = 42 - 9*i
        label(5, y, title, 14, strong=i == 3)
        for off, metric, color in [(1.55, "deliveries", cyan), (-1.55, "joint", teal)]:
            fraction = f[key + "_" + metric] / f["all_" + metric]
            ax.barh(y+off, 70*fraction, height=2.45, left=28, color=color)
            label(29.4+70*fraction, y+off, f"{fraction:.2%}", 12, color, True)
    label(5, 5.3, f"历史候选 {f['all_pairs']:,} 对，投递 {f['all_deliveries']:,} 对，投递且认可 {f['all_joint']:,} 对。"
          "这里比较筛选规则，尚未评估预测模型。", 12, muted)
    fig.savefig(out / "02_filter_retention.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
