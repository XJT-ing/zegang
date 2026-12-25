"""阶段四离线对照页，只导出汇总、固定脱敏案例和曲线，无训练或选模。"""
import argparse
from html import escape
from pathlib import Path

import numpy as np

from . import freeze_classifiers as F, history_data as D, history_metrics as M, model_io as io
from . import tuning_models as T, tuning_diagnostics as diagnostics
from .diagnose_history import read
from .report_history import points
from .report_shap import INK, DIM, RUST, TEAL, TITLE, block, line, svg, table, text


LABEL = {"LR":"逻辑回归","DT":"决策树","RF":"随机森林","GB":"LightGBM"}
TEMPLATE = Path(__file__).with_name("tuning_report.html")
REPORT = "四种分类器_验证对照与调参.html"


def short_params(t):
    k, p = t["family"], t["params"]
    if k == "LR":
        return f'C = {p["C"]:g}'
    if k in ("DT","RF"):
        param = f'深度 {p["max_depth"]}，叶最少 {p["min_samples_leaf"]}'
        if k == "RF":
            param = f'{p["n_estimators"]} 棵，{param}，采样 {p["max_features"]}'
        return param
    return (f'{p["n_estimators"]} 棵，学习率 {p["learning_rate"]:g}，'
            f'{p["num_leaves"]} 叶，叶最少 {p["min_child_samples"]}')


def dot(x,y,color,r=5):
    return f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{color}"/>'


def search_plot(stats, trials, best):
    def pos(z):
        return 192+(z-.53)*11200
    def at(k):
        return pos(stats[k]["auc"])
    marks = [block(640,25,11,11,RUST),text(658,36,"固定",14),dot(743,30,"#89a6b5"),
             text(755,36,"搜索",14),dot(845,30,TEAL,6),text(858,36,"本类最高 AUC",14)]
    for i in range(7):
        score = .53+i*.01
        x = pos(score)
        marks += [line(x,80,x,346,"#dae5e9"),text(x,70,f"{score:.2f}",14,DIM,"middle")]
    marks.append(text(1045,70,"最高值",14,DIM,"end"))
    for i,k in enumerate(LABEL):
        row = 115+i*65
        fixed, picked = T.FIXED[k], best[k]
        names = [name for name,t in trials.items() if t["job"]["family"]==k and t["job"]["kind"]=="search"]
        D.require(len(names)==T.BUDGET[k],"展示配置遗漏")
        marks += [text(26,row+1,LABEL[k],18,weight=600),text(26,row+23,f"新增 {len(names)} 组",13,DIM),
                  line(192,row,864,row,"#cadce0"),block(at(fixed)-6,row-21,12,12,RUST,1)]
        for j,name in enumerate(names):
            if name != picked:
                marks.append(dot(at(name),row+3+(j%3-1)*7,"#89a6b5",4))
        marks += [dot(at(picked),row+12,TEAL,6),text(1045,row+6,f'{stats[picked]["auc"]:.6f}',18,TEAL,"end",600),
                  text(1045,row+26,picked,14,DIM,"end")]
    marks.append(text(26,386,"横轴为验证 ROC-AUC。每个点代表一个 N0 配置，纵向错开便于观察。相同或非常接近的成绩会重叠。",15,DIM))
    return svg("同一批候选上的四类模型",405,marks)


def confidence_plot(primary, intervals):
    def at(x):
        return 402+x*13500
    marks=[]
    for tick in (-.01,0,.01,.02,.03):
        marks += [line(at(tick),88,at(tick),326,"#7c9099" if tick==0 else "#e1eaec"),
                  text(at(tick),76,f"{tick:g}",14,DIM,"middle")]
    marks.append(text(1050,76,"差值与 95% 区间",14,DIM,"end"))
    for i,(key,name) in enumerate(zip(("auc","ap","ndcg10","recall10","user_auc"),
                                      ("AUC","AP","NDCG@10","Recall@10","用户等权 AUC"))):
        z=intervals[key]
        y=112+i*48
        color=TEAL if z["low"]>0 or z["high"]<0 else "#637f94"
        lo,hi=at(z["low"]),at(z["high"])
        D.require(235<lo<hi<830,"差值超过展示坐标，请调整绘图比例")
        marks += [text(26,y+5,name,16,weight=600),block(lo,y-2,hi-lo,4,color,2),
                  line(lo,y-6,lo,y+6,color),line(hi,y-6,hi,y+6,color),dot(at(z["delta"]),y,color,6),
                  text(1049,y+5,f'{z["delta"]:+.5f}  [{z["low"]:+.5f}, {z["high"]:+.5f}]',15,INK,"end")]
    marks += [text(26,360,"按验证用户配对重抽 2,000 次。圆点表示实际差值，横线表示百分位区间。灰蓝色表示区间覆盖零。",15,DIM)]
    return svg(f"{primary} 减原 TREE  /  验证集配对差值",380,marks)


def curves(out, names, metrics, title):
    colors=["#ba512d","#6c659e","#517b9a","#08796c","#ba8a21"]
    series={}
    marks=[]
    for i,k in enumerate(names):
        with np.load(out/"scores"/(k+".npz"),allow_pickle=False) as z:
            series[k] = (points(z["fpr"],z["tpr"]),points(z["recall"][:-1],z["precision"][:-1]))
        marks.extend([block(28+205*i,64,14,5,colors[i]),text(48+205*i,72,k,15,INK,weight=600),
                      text(28+205*i,95,f'{metrics[k]["auc"]:.5f} / {metrics[k]["ap"]:.5f}',14,DIM)])
    for chart in range(2):
        x0=76+535*chart
        top=1 if not chart else .40
        def xy(a,b):
            return x0+a*411, 449-b/top*285
        marks += [text(x0,137,("ROC 曲线","PR 曲线 · 局部放大")[chart],17,weight=600)]
        for j in range(6):
            q=j/5
            x,y=xy(q,q*top)
            marks += [line(x,164,x,449,"#e2e9eb"),line(x0,y,x0+411,y,"#e2e9eb"),
                      text(x,471,f"{q:.1f}",13,DIM,"middle"),text(x0-10,y+5,f"{q*top:.2f}",13,DIM,"end")]
        if chart:
            yy=xy(0,9802/72894)[1]
            marks.append(line(x0,yy,x0+411,yy,"#8195a2","5 4"))
        else:
            marks.append(line(x0,449,x0+411,164,"#8195a2","5 4"))
        marks.append(text(x0+205,497,("假阳性率","召回率")[chart],15,INK,"middle"))
        marks.append(text(x0+411,137,("纵轴  真正率","纵轴  精确率")[chart],14,DIM,"end"))
        for j,k in enumerate(names):
            parts=[]
            prev=False
            for a,b in series[k][chart]:
                if b>top:
                    prev=False
                    continue
                x,y=xy(a,b)
                parts.append(("L" if prev else "M")+f"{x:.2f} {y:.2f}")
                prev=True
            marks.append(f'<path d="{" ".join(parts)}" fill="none" stroke="{colors[j]}" '
                         'stroke-width="1.7" stroke-linejoin="round" opacity=".83"/>')
    marks += [text(26,532,"图例下方依次为 AUC / AP。曲线按区段抽点保留极值，PR 仅展示精确率 0 至 0.40。虚线为随机参考。",14,DIM)]
    return svg(title,555,marks)


def build(run_id, verify=False):
    out,_,_,_,plan,done,trials,_=F.catalog(run_id)
    frozen=F.read_frozen(run_id)
    d=done["decisions"]
    D.require(d==frozen["decisions"],"冻结选模变化")
    best=d["winners"]
    metrics=done["metrics"]
    ci=read(out/"frozen/validation_pairs.json")
    explanations=read(out/"explanation/diagnostics.json")
    D.require(explanations["frozen_sha256"]==io.digest(out/"frozen/manifest.json")
              and explanations["source"]==io.digest(diagnostics.__file__),"解释版本不一致")
    main=d["primary"]
    # The narrative and selected cases describe this specific experiment.
    D.require(best=={"LR":"LR01","DT":"DT02","RF":"RF02","GB":"GB10"} and main=="RF02"
              and metrics[main]["classification"]["tp"]==6165
              and metrics[main]["classification"]["fp"]==32254
              and round(metrics[main]["auc"],5)==.58260 and metrics["DT02"]==metrics["DT06"],
              "本轮与原案例不一致，请重新核对图文解读")
    figures={
        "search":search_plot(metrics,trials,best),
        "intervals":confidence_plot(main,ci[main+"_vs_TREE"]),
        "fixed":curves(out,["TREE","ALL","DT00","RF00"],metrics,"固定配置  /  同一训练集与 35 列输入"),
        "winners":curves(out,["TREE",*dict.fromkeys(k for k in best.values() if k!="TREE")],
                         metrics,"各算法验证 AUC 最高配置与原 TREE")
    }
    def main_table(by_family):
        return table(["分类器","编号","AUC","AP","NDCG@10","Recall@10","用户 AUC","拟合秒数"],
                     [(LABEL[g],k,*[f"{metrics[k][v]:.6f}" for v in M.METRICS],
                       f'{trials[k]["timing"]["fit_seconds"]:.2f}') for g,k in by_family.items()])
    def interval(item):
        return f'{item["delta"]:+.6f} [{item["low"]:+.6f}, {item["high"]:+.6f}]'
    def annotate(k):
        if k==main:
            return "主方案"
        if k=="TREE":
            return "原始基线"
        below=[name for key,name in [("ap","AP"),("ndcg10","NDCG")] if metrics[k][key]<metrics["TREE"][key]]
        return "、".join(below)+" 低于基线" if below else "未胜出"
    selected=table(["候选","AUC","AP","NDCG@10","按预定规则"],
                   [(k,*[f"{metrics[k][v]:.6f}" for v in M.METRICS[:3]],annotate(k)) for k in d["pool"]])
    pair_table=table(["左减右","AUC 差及区间","AP 差及区间","NDCG@10 差及区间"],
                     [(k.replace("_vs_"," − "),*[interval(v[q]) for q in M.METRICS[:3]]) for k,v in ci.items()])
    all_jobs=table(["配置","权重","参数","AUC","AP","NDCG@10","拟合秒数"],
                   [(n,t["job"]["weight"],short_params(t["job"]),*[f"{metrics[n][k]:.7f}" for k in M.METRICS[:3]],
                     f'{t["timing"]["fit_seconds"]:.2f}') for n,t in trials.items()])
    def classify(names):
        rows=[]
        for k in names:
            m=metrics[k]["classification"]
            rows.append((k,f'{m["threshold"]:.7f}',*[f"{m[a]:,}" for a in ("tp","fp","tn","fn")],
                         *[f"{m[a]:.5f}" for a in ("precision","recall","f1")]))
        return table(["模型","分类阈值","命中","误报","真阴","漏判","精确率","召回率","F1"],rows)
    case_labels=dict(TP="命中",FP="误报",TN="正确排除",FN="漏判",higher="岗位 A",delivered="岗位 B")
    compare=table(["原 TREE 案例","投递标签","原 TREE",*best.values()],
                  [(case_labels[k],r["label"],*[f'{r["scores"][j]:.5f}' for j in ["TREE",*best.values()]])
                   for k,r in explanations["cases"].items()])
    attrs=table(["特征","原 TREE 排名","原 TREE 强度","调参后排名","调参后强度"],
                [(TITLE[k],f["old_rank"],f'{f["old_pair"]:.5f}',f["pair_rank"],f'{f["pair"]:.5f}')
                 for k,f in sorted(explanations["features"].items(),key=lambda pair:pair[1]["pair_rank"])])
    changes=explanations["ndcg_change"]
    parts=dict(SEARCH=figures["search"],FIXED=main_table(T.FIXED),BEST=main_table(best),
               FIXCURVE=figures["fixed"],BESTCURVE=figures["winners"],ALL=all_jobs,SELECT=selected,
               INTERVALS=figures["intervals"],PAIRS=pair_table,CLASS=classify(["TREE",main]),
               THRESHOLDS=classify(metrics),CASES=compare,ATTRS=attrs,
               HOLDOUT="、".join(d["holdout"]),PRIMARY=main,CHANGE=
               f'有投递记录的 {changes["denominator"]} 人中，{changes["better"]} 人的 NDCG@10 提高，'
               f'{changes["worse"]} 人下降，{changes["same"]} 人持平。',
               TIME=f'{done["elapsed_seconds"]:.2f}',MEMORY=f'{done["process_peak_mib"]:.1f}',
               PARAMS=escape(short_params(trials[main]["job"])))
    doc=TEMPLATE.read_text(encoding="utf8")
    for key, value in parts.items():
        doc=doc.replace("{{"+key+"}}",value)
    D.require("{{" not in doc and all(p not in doc for p in ("user_id","jd_no","<script","job_description")),
              "报告含无效数据")
    folder=out/"report"
    files={REPORT:doc,**{name+".svg":v for name,v in figures.items()}}
    if not verify:
        folder.mkdir(exist_ok=False)
    for file,contents in files.items():
        if verify:
            D.require((folder/file).read_text(encoding="utf8")==contents,"报告内容变化")
        else:
            (folder/file).write_text(contents,encoding="utf8")
    print("报告完成",folder)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-id",required=True)
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    build(args.run_id,args.verify)
