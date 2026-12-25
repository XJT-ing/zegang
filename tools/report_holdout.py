"""从一次性留出存档生成静态汇总。无预测、拟合、选模及外部请求。"""
import argparse
import base64
from io import BytesIO
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd

from . import evaluate_holdout as E, history_data as D, history_metrics as M, model_io as io
from .diagnose_history import read
from .report_history import points
from .report_shap import table


SEALED = "bdbfc75c72fbef9d1b9dba9c2f140d17c72ee205653b4993709e311491a055c2"
OUT = E.DEST / "report"
TEMPLATE = Path(__file__).with_name("holdout_report.html")
PAGE = "历史投递_独立测试最终评价.html"
LABEL = dict(zip(M.METRICS, ["全局 AUC", "AP", "NDCG@10", "Recall@10", "用户等权 AUC"], strict=True))
NAMES = ["TREE","RF02", *[k for k in E.NAMES if k not in E.MAIN]]
COLOR = ["#A84C26", "#067568", "#4464A3", "#876498", "#A17A14"]
INK, DIM, LINE = "#112E42", "#486475", "#D6E2E6"
PAIRS = "RF02_vs_TREE"


def decomposition(metrics):
    """描述性拆分。按正负组合数加权的同人 AUC 与用户等权 AUC 分开报告。"""
    rows = pd.read_parquet(E.DEST/"audit.parquet", columns=D.KEYS+["delivered"])
    scores = pd.read_parquet(E.DEST/"scores.parquet", columns=D.KEYS+E.MAIN)
    D.require(rows[D.KEYS].equals(scores[D.KEYS]), "存档顺序不一致")
    ev = M.Evaluation(rows.user_id, rows.delivered)
    total = ev.counts["positives"] * ev.counts["negatives"]
    parts = [ix for ix, ok in zip(ev.parts, ev.both) if ok]
    weights = np.array([int(ev.y[ix].sum()) * int((1-ev.y[ix]).sum()) for ix in parts])
    same = int(weights.sum())
    result = {"同一用户内": {"n":same}, "不同用户之间": {"n":total-same}, "全部组合": {"n":total}}
    for k in E.MAIN:
        s = scores[k].to_numpy()
        per = np.array([M.local_auc(ev.y[ix], s[ix]) for ix in parts])
        np.testing.assert_allclose(per.mean(), metrics[k]["user_auc"], atol=1e-12, rtol=0)
        won = round(2*float(per @ weights))/2
        all_won = round(2*M.local_auc(ev.y, s)*total)/2
        result["同一用户内"][k] = won / same
        result["不同用户之间"][k] = (all_won-won) / (total-same)
        result["全部组合"][k] = all_won/total
        np.testing.assert_allclose(all_won/total, metrics[k]["auc"], atol=1e-12, rtol=0)
    return result


def setup():
    mpl.rcParams.update({"font.family":"Microsoft YaHei", "font.size":11, "text.color":INK,
        "axes.labelcolor":DIM, "axes.edgecolor":LINE, "axes.spines.top":False, "axes.spines.right":False,
        "xtick.color":DIM, "ytick.color":DIM, "axes.unicode_minus":False,
        "svg.hashsalt":"holdout-20261225", "svg.fonttype":"path", "path.simplify":False})


def interval_plot(val, test):
    fig, ax = plt.subplots(figsize=(11.8,5.6))
    fig.subplots_adjust(left=.165, bottom=.16, right=.70, top=.81)
    fig.text(.028,.915,"RF02 相对原 LightGBM 的差值",size=18,weight="bold")
    fig.text(.029,.854,"正值表示 RF02 较高。横线为按用户配对重抽 2,000 次得到的 95% 区间。",color=DIM,size=10.5)
    ax.set(yticks=np.arange(5), yticklabels=LABEL.values(), ylim=(4.52,-.52), xlim=(-.014,.026))
    ax.set_xticks(np.arange(-.01,.026,.005),[f"{v/1000:+.3f}" if v else "0" for v in range(-10,26,5)])
    ax.tick_params(axis="both",length=0,pad=9, labelsize=10)
    ax.spines[:].set_visible(False)
    ax.grid(axis="x",color=LINE,linewidth=.7,zorder=0)
    ax.axvline(0,color="#4D6271",linewidth=1.4,linestyle="--")
    for j in range(4):
        ax.axhline(j+.5, xmin=0,xmax=1.48,clip_on=False,color=LINE,linewidth=.6)
    for s, (split, data, col, marker) in enumerate([
            ("验证集", val, "#657C9B", "o"), ("独立测试集", test, COLOR[1], "D")]):
        for i,key in enumerate(LABEL):
            d = data[key]
            y = i-.155+s*.31
            delta = d["delta"]
            ax.errorbar(delta, y, xerr=[[delta-d["low"]],[d["high"]-delta]],color=col,marker=marker,
                        ms=6,elinewidth=2,capsize=3,label=split if not i else None)
            ax.text(1.035,y,f'{delta:+.5f}   [{d["low"]:+.5f}, {d["high"]:+.5f}]',
                    transform=ax.get_yaxis_transform(),color=col,va="center",size=10.5)
    ax.legend(ncol=2,frameon=False,loc="lower right",bbox_to_anchor=(1.53,1.06),fontsize=11)
    fig.text(.03,.028,"全局 AUC 和 AP 按人岗记录统计。前十指标与用户 AUC 各自对符合条件的用户等权平均。",color=DIM,size=10)
    return fig


def curve_plot(title, names, metrics, rate):
    fig, axes = plt.subplots(1,2,figsize=(11.8,5.5))
    fig.subplots_adjust(left=.083,right=.968,bottom=.22,top=.745,wspace=.26)
    fig.text(.029,.914,title,size=17,weight="bold")
    for a, xlab, ylab, top in zip(axes, ["假阳性率", "召回率"], ["真正率", "精确率"], [1,.35]):
        a.set(xlim=(0,1), ylim=(0,top), xlabel=xlab, ylabel=ylab)
        a.xaxis.set_major_formatter(PercentFormatter(1,0))
        a.yaxis.set_major_formatter(PercentFormatter(1,0))
        a.tick_params(length=0,pad=7,labelsize=10)
        a.grid(color=LINE,lw=.6)
    axes[0].plot([0,1],[0,1],ls="--",lw=1,color=DIM)
    axes[1].axhline(rate,ls="--",lw=1,color=DIM)
    for i,k in enumerate(names):
        m = metrics[k]
        col=COLOR[i]
        with np.load(E.DEST/"curves"/(k+".npz"), allow_pickle=False) as c:
            for a,x,y in [(axes[0],"fpr","tpr"), (axes[1],"recall","precision")]:
                xy = np.array(points(c[x], c[y]))
                a.plot(*xy.T,color=col,lw=1.5,alpha=.92)
        fig.text(.03+i*.19,.83,f'{k}   {m["auc"]:.4f} / {m["ap"]:.4f}',color=col,size=10,weight="bold")
    fig.text(.03,.048,"图例为 AUC / AP。虚线为随机参考。PR 图放大至精确率 35%，曲线分段保留极值，指标按所有原始分数计算。",size=10,color=DIM)
    return fig


def figure(fig, stem, files, preview):
    buf = BytesIO()
    fig.savefig(buf, format="svg", metadata={"Date":None})
    if preview:
        fig.savefig(preview/(stem+".png"),dpi=110)
    plt.close(fig)
    data = buf.getvalue()
    files[stem+".svg"] = data
    return f'<img alt="{stem}" src="data:image/svg+xml;base64,{base64.b64encode(data).decode()}">'


def render(f, done, r, preview=None):
    v, t, ci = f["validation"], r["metrics"], r["comparisons"]
    val_ci = read(E.FROZEN/"validation_pairs.json")
    dev = read(E.ROOT/"completed.json")
    D.require(dev["counts"]["pairs"] == 72894 and all(dev["metrics"][k] == v[k] for k in E.NAMES),
              "验证基准变化")
    split = decomposition(t)
    files, tags = {}, {}
    setup()
    tags["intervals"] = figure(interval_plot(val_ci[PAIRS],ci[PAIRS]),"01_主比较配对区间",files,preview)
    groups = [
        ("主比较", ["TREE","RF02"]),
        ("特征与负例权重", ["TREE","B2","R","ALL","N3"]),
        ("固定配置", ["TREE","ALL","DT00","RF00"]),
        ("各分类器在验证集选定的配置", ["TREE","RF02","LR01","DT02","GB10"])]
    for i,(title, names) in enumerate(groups):
        rate = r["counts"]["positives"]/r["counts"]["pairs"]
        fig = curve_plot("独立测试集   /   "+title+"的 ROC 与 PR 曲线",names,t,rate)
        tags[f"curves{i}"] = figure(fig, f"0{i+2}_{title}", files, preview)

    tags["main"] = table(["指标","验证 TREE","验证 RF02","验证差值","测试 TREE","测试 RF02","测试差值"],
        [[title, *[item for data in (v,t) for item in (f'{data["TREE"][key]:.6f}',
           f'{data["RF02"][key]:.6f}',f'{data["RF02"][key]-data["TREE"][key]:+.6f}')]]
         for key,title in LABEL.items()])
    tags["split"] = table(["正负组合","组合数量","权重","TREE","RF02","差值"],
        [[k,f'{d["n"]:,}',f'{d["n"]/split["全部组合"]["n"]:.3%}',f'{d["TREE"]:.6f}',f'{d["RF02"]:.6f}',
          f'{d["RF02"]-d["TREE"]:+.6f}'] for k,d in split.items()])
    tags["models"] = table(["模型",*LABEL.values(),"F1"],
        [[k,*[f'{t[k][h]:.6f}<small>{t[k][h]-v[k][h]:+.6f}</small>' for h in LABEL],
          f'{t[k]["classification"]["f1"]:.6f}<small>{t[k]["classification"]["f1"]-v[k]["classification"]["f1"]:+.6f}</small>']
         for k in NAMES])
    tags["valid"] = table(["模型",*LABEL.values(),"F1"],
        [[k,*[f'{v[k][h]:.6f}' for h in LABEL],f'{v[k]["classification"]["f1"]:.6f}'] for k in NAMES])
    scores, comparisons = [], []
    for split_name,data in [("validation",v), ("test",t)]:
        rows = []
        for k in NAMES:
            c = data[k]["classification"]
            D.require(c["threshold"]==f["models"][k]["threshold"], "分类阈值变化")
            rows.append([k, f'{c["threshold"]:.8f}', *[f'{c[h]:,}' for h in ("tp","fp","tn","fn")],
                         *[f'{c[h]:.6f}' for h in ("precision","recall","f1")]])
            scores.append(dict(split=split_name,model=k,**{h:data[k][h] for h in LABEL},**c))
        tags["class_"+split_name] = table(["模型","固定阈值","命中 TP","误报 FP","判负正确 TN","漏判 FN",
                                          "精确率","分类召回率","F1"],rows)
    for old, new in zip(scores[:len(NAMES)], scores[len(NAMES):], strict=True):
        D.require(old["model"] == new["model"], "模型顺序变化")
        scores.append(dict(split="test_minus_validation", model=new["model"],
                           **{h:new[h]-old[h] for h in old if h not in ("split","model")}))
    for a,b in f["evaluation"]["comparisons"]:
        for metric in LABEL:
            item = dict(left=a, right=b, metric=metric)
            for part,stats in [("validation",val_ci), ("test",ci)]:
                d = stats[a+"_vs_"+b][metric]
                item.update({part+"_"+h:d[h] for h in ("delta","low","high","valid")})
            comparisons.append(item)
    for name, data in [("模型指标与变化",scores),("预定配对区间",comparisons)]:
        files[name+".csv"] = pd.DataFrame(data).to_csv(index=False,lineterminator="\n").encode("utf-8-sig")
    def interval(d):
        return f'{d["delta"]:+.6f}<small>[{d["low"]:+.6f}, {d["high"]:+.6f}]</small>'
    tags["comparisons"] = table(["左减右",*LABEL.values()],
        [[a+" − "+b,*[interval(ci[a+"_vs_"+b][h]) for h in LABEL]] for a,b in f["evaluation"]["comparisons"]])
    names = {"P_B":"投递与浏览未投递", "P_U":"投递与无浏览未投递",
             "not_repeated":"单次记录", "repeated":"重复记录",
             "conflicting_flags":"行为标志变化", "not_conflicting_flags":"行为标志一致",
             "seen_job":"训练见过岗位编号", "not_seen_job":"训练未见岗位编号",
             "body_missing":"正文缺失", "not_body_missing":"有正文"}
    parts = r["diagnostics"]["slices"]
    tags["slices"] = table(["子组","记录","投递","TREE AUC","RF02 AUC","误报率<br>TREE / RF02","漏判率<br>TREE / RF02"],
        [[title,f'{d["pairs"]:,}', f'{d["positives"]:,}',f'{d["TREE"]["auc"]:.5f}',f'{d["RF02"]["auc"]:.5f}',
          *[f'{d["TREE"][h]:.2%} / {d["RF02"][h]:.2%}' for h in ("fpr","fnr")]]
         for name,title in names.items() for d in [parts[name]]])
    train = read(E.ROOT.parent / "negatives-20261225" / "training.json")
    history = read(E.H.ROOT / "results/transfer/history.json")["fit_seconds_including_tree_prediction"]
    timing = done["timing"]
    costs = []
    for k in NAMES:
        if k in ("B2","R"):
            seconds = history[k]
        elif k == "N3":
            seconds = train[k]["fit_seconds"]
        else:
            path = E.ROOT/"trials"/(k+".json")
            E.F.verify_hash(path, dev["trials"][path.name])
            seconds = read(path)["timing"]["fit_seconds"]
        costs.append([k,len(f["models"][k]["columns"]),f"{seconds:.3f}",f'{timing["prediction_seconds"][k]:.4f}'])
    tags["costs"] = table(["模型","特征列","原训练用时（秒）","本次模型回放（秒）"],costs)
    html = TEMPLATE.read_text(encoding="utf8")
    for k,value in tags.items():
        D.require(html.count("@@"+k+"@@") == 1, "模板占位符缺失 "+k)
        html = html.replace("@@"+k+"@@", value)
    D.require("@@" not in html and "<script" not in html and "user_id" not in html and "jd_no" not in html,
              "静态报告异常")
    files[PAGE] = html.encode("utf8")
    return files,split


def build(verify, preview=None):
    E.F.verify_hash(E.DEST/"completed.json", SEALED)
    f, done, r = E.archive()
    files, split = render(f, done, r, preview)
    if preview:
        return
    meta = dict(archive=SEALED, source=io.digest(__file__), template=io.digest(TEMPLATE),
                matplotlib=mpl.__version__, decomposition=split, primary="RF02_vs_TREE",
                conclusion="全局 AUC 与 AP 的点估计仍略高，前十排序优势未保持，五项测试区间均覆盖零。")
    if verify:
        for name, data in files.items():
            D.require((OUT/name).read_bytes()==data, "报告复核不符 "+name)
        meta["files"] = {name:io.digest(OUT/name) for name in files}
        D.require(read(OUT/"report.json") == meta, "报告清单不符")
    else:
        OUT.mkdir(exist_ok=False)
        for name, data in files.items():
            (OUT/name).write_bytes(data)
        meta["files"] = {name:io.digest(OUT/name) for name in files}
        io.write_report(OUT/"report.json", meta)
    print("静态汇总复核通过" if verify else "静态汇总已生成", OUT/PAGE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    build(parser.parse_args().verify)
