import {amount,fmt,sign,names,contributions} from './views.js';
import {contextLine} from './features.js';

const metricNames={auc:'ROC-AUC',ap:'AP',ndcg10:'NDCG@10',recall10:'Recall@10',user_auc:'用户 AUC'};
const families={LR:'逻辑回归',DT:'决策树',RF:'随机森林',GB:'LightGBM'};
const splitNames={train:'训练集',validation:'验证集',test:'独立测试'};
const marks=(options,key,current)=>`<div class="filters">${Object.entries(options).map(([id,label])=>
  `<button data-${key}="${id}" aria-pressed="${id===current}">${label}</button>`).join('')}</div>`;
const pageTitle=(title,hint)=>`<div class="line sectionTitle"><h2>${title}</h2><small>${hint}</small></div>`;

export function overview(data) {
  const {raw,unique,removed,total,parts}=data;
  const flow=[
    [raw,'原始行为','同一人可能多次操作同一岗位'],
    [unique,'按人岗聚合',`合并 ${amount(raw-unique)} 条重复人岗行为`],
    [total,'保留人岗对',`剔除 ${amount(removed)} 对无法关联岗位的记录`]
  ];
  const detail=Object.entries(parts).map(([k,[users,n,p,b,u]])=>{
    const share=(n/total*100).toFixed(1);
    return `<tr><th>${splitNames[k]}</th><td>${amount(users)}</td><td><b>${amount(n)}</b></td>
      <td><div class="portion"><svg viewBox="0 0 100 8" preserveAspectRatio="none"><rect width="100" height="8" rx="2" fill="#e6eeef"/>
      <rect width="${share}" height="8" rx="2" fill="currentColor"/></svg>${share}%</div></td>
      <td>${amount(p)}</td><td>${amount(b)}</td><td>${amount(u)}</td></tr>`;
  }).join('');
  return pageTitle('清洗后，哪些记录进入投递预测？','目标变量 · 同一名求职者是否向这个岗位投递过')+
    `<div class="flow">${flow.map(([n,label,note],i)=>`<div class="panel stage">
      <div class="line"><strong>${label}</strong><small>0${i+1}</small></div><b>${amount(n)}</b>
      <span>${note}</span></div>`).join('')}</div>
    <section class="panel sheet">
      <div class="line"><h2>按用户划分 · ${amount(Object.values(parts).reduce((sum,r)=>sum+r[0],0))} 人</h2>
        <small>同一用户不跨区，同一岗位可以跨区。</small></div>
      <div class="scroll"><table class="research totals"><thead><tr><th>数据分区</th><th>用户</th><th>人岗对</th>
        <th>记录占比</th><th>P · 已投递</th><th>B · 浏览未投</th><th>U · 无浏览未投</th>
      </tr></thead><tbody>${detail}</tbody></table></div>
      <p class="method">训练集拟合词表和模型。验证集选参数、定阈值、做案例回放。独立测试只引用发布的 11 个冻结模型汇总。</p>
    </section>
    <section class="panel definitions"><h2>没有投递，意味着什么？</h2>
      <div><p><b>P　正例</b>至少有一次投递记录，即记为 1。</p>
      <p><b>B　负例</b>有浏览记录但未投递，不能据此确定求职者拒绝了岗位。</p>
      <p><b>U　负例</b>没有浏览记录也未投递，无法确定求职者是否看到过岗位。</p></div>
      <div class="line"><small>浏览标志只区分负例，不进入 35 维预测特征。</small><button class="link" data-open="models" data-target="weights">查看负例权重对照 →</button></div>
    </section>`;
}

function params(p) {
  if ('C' in p) return 'C = '+p.C;
  if ('num_leaves' in p) return `${p.n_estimators} 棵 · 学习率 ${p.learning_rate} · ${p.num_leaves} 叶 · 叶最少 ${p.min_child_samples}`;
  const tree=`深度 ${p.max_depth} · 叶最少 ${p.min_samples_leaf}`;
  return p.n_estimators?`${p.n_estimators} 棵 · ${tree} · 候选 ${p.max_features}`:tree;
}
function metrics(rows,source,description) {
  const labels=Object.keys(metricNames);
  return `<div class="scroll"><table class="research metricTable"><thead><tr><th>模型</th><th>${description}</th>
    ${Object.values(metricNames).map(m=>`<th>${m}</th>`).join('')}</tr></thead><tbody>
    ${rows.map(([code,desc,accent])=>`<tr data-model="${code}" class="${accent?'highlight':''}"><th>${code}</th><td>${desc}</td>
      ${labels.map(k=>`<td>${fmt(source[code][k])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function intervals(m) {
  const rows=[];
  const maximum=Math.max(...Object.values(m.pairs).flatMap(pair=>Object.values(pair)
    .flatMap(r=>[Math.abs(r.low),Math.abs(r.high),Math.abs(r.delta)])));
  const x=value=>100+94*value/maximum;
  for(const [key,metric] of Object.entries(metricNames)){
    for(const name of ['validation','test']){
      const r=m.pairs[key][name];
      const source=m[name];
      rows.push(`<tr data-metric="${key}" data-split="${name}">
        <th>${metric}</th><td>${splitNames[name]}</td>
        <td>${fmt(source.TREE[key])}</td><td>${fmt(source.RF02[key])}</td>
        <td class="${r.delta>0?'up':'down'}">${sign(r.delta)}</td>
        <td>[${sign(r.low)}, ${sign(r.high)}]</td><td>
          <svg class="interval" viewBox="0 0 200 18" preserveAspectRatio="none" aria-hidden="true">
            <path d="M100 0v18" stroke="#8396a3" stroke-dasharray="2 3"/>
            <path d="M${x(r.low)} 9H${x(r.high)}M${x(r.low)} 5v8M${x(r.high)} 5v8" stroke="currentColor"/>
            <circle cx="${x(r.delta)}" cy="9" r="4" fill="currentColor"/></svg>
        </td></tr>`);
    }
  }
  const descriptions={B2:'4 项文本相似度',R:'20 项人岗关系',ALL:'35 项逻辑回归',TREE:'原始 LightGBM',
    DT00:'固定决策树',RF00:'固定随机森林',LR01:'逻辑回归 · 选参',DT02:'决策树 · 选参',
    RF02:'随机森林 · 主模型',GB10:'LightGBM · 选参',N3:'原始 LightGBM · 负例重加权'};
  const ordered=Object.keys(m.test).map(k=>[k,descriptions[k],k==='RF02']);
  return `<p class="method"><strong>RF02 相对 TREE</strong>　独立测试 AUC 略高，NDCG@10 转为略低。五个测试差值的区间都包含 0，现有证据不足以认定 RF02 稳定占优。</p>
    <div class="scroll"><table class="research paired"><thead><tr><th>指标</th><th>分区</th><th>TREE</th><th>RF02</th>
      <th>差值</th><th>配对 95% 区间</th><th>虚线为零</th></tr></thead><tbody>${rows.join('')}</tbody></table></div>
    <p class="note">同一批用户有放回抽样 2,000 次，保留每人的全部候选，按未舍入值计算 RF02 − TREE。验证集已用于选模。独立测试有 675 人，前十指标按有投递的 667 人等权平均。</p>
    <details><summary>展开独立测试的 11 个冻结模型</summary>${metrics(ordered,m.test,'方案')}</details>`;
}
export function modelPage(s,m){
  const v=m.validation;
  let content;
  if(s.experiment==='fixed'){
    const rows=m.trials.slice(0,4).map(j=>[j.code,families[j.family]+' · '+params(j.params)]);
    content=`<p class="method">4 组固定参数，同一批训练样本、35 列特征与 N0 等权方案。在 72,894 条验证记录上评估。</p>
      ${metrics(rows,v,'分类器与参数')}
      <p class="insight">从原始 LightGBM 换成固定随机森林，验证 AUC 增加 ${fmt(v.RF00.auc-v.TREE.auc)}。这是更换分类器的比较。</p>`;
  } else if(s.experiment==='tune'){
    const list=m.trials.slice(4);
    const rows=list.filter(j=>Object.values(m.choices).includes(j.code))
      .map(j=>[j.code,families[j.family]+' · '+params(j.params),j.code==='RF02']);
    content=`<p class="method">固定种子 42，另抽取 27 组参数。按验证 AUC 选出各分类器代表，同分看 AP、NDCG@10 和预定顺序。正类阈值取验证 F1 最大时的最小切点。</p>
      ${metrics(rows,v,'各类验证优选参数')}
      <p class="insight">随机森林从 RF00 调到 RF02，AUC 再增 ${fmt(v.RF02.auc-v.RF00.auc)}。RF02 的 AUC 高于 TREE，AP 和 NDCG@10 也不低于它，按预定规则选为主模型。</p>
      <details><summary>展开全部 27 组搜索参数和验证结果</summary>
      ${metrics(list.map(j=>[j.code,params(j.params),m.choices[j.family]===j.code]),v,'绿色为各类优选')}</details>`;
  } else if(s.experiment==='weights'){
    const rows=[['TREE','N0 · 样本等权'],['N1','N1 · 排除 U'],['N2','N2 · 正负总权重相等'],['N3','N3 · B 权重为 U 的 4 倍']];
    rows.forEach((r,i)=>r[1]+='<code>P / B / U　'+m.weights['N'+i].map(n=>n===null?'排除':Number(n.toFixed(4))).join(' / ')+'</code>');
    content=`<p class="method">沿用原始 LightGBM 参数，只改变训练负例。P 为已投递，B 为浏览未投，U 为无浏览记录且未投。下表显示单条权重，验证候选保持不变。</p>
      ${metrics(rows,v,'权重策略')}
      <div class="topic"><strong>额外对照 · 固定 GB10 参数后只改变权重</strong></div>
      ${metrics([['GB10','N0 等权'],['GB_N3','N3 重加权']],v,'方案')}
      <p class="note">N2 的全局 AUC 略升，但 NDCG@10 略降。GB10 换用 N3 后也没有同时改善两项指标。</p>`;
  } else content=intervals(m);
  return pageTitle('换算法、调参数，还是改变负例权重？','TREE 是原始 LightGBM · DT02 是单棵决策树')+
    `<section class="panel sheet">
      ${marks({fixed:'固定基线',tune:'验证集选参',weights:'负例权重对照',test:'独立测试汇总'},'experiment',s.experiment)}
      ${content}
    </section>
    <div class="panel methodLine"><p><b>ROC-AUC</b> 衡量所有正负例的区分度。<b>NDCG@10</b> 看同一用户实际投过的岗位能否排进前十并靠前。</p>
    <button class="link" data-open="errors">查看分类与排序案例 →</button></div>`;
}

export function shapPage(s,c,study){
  const options=marks({global:'RF02 全局重要性',live:'GB10 虚构双岗',case:'RF02 历史个案'},'shap',s.shap);
  let body;
  if(s.shap==='global'){
    const sorted=Object.entries(study.importance).sort((a,b)=>b[1]-a[1]);
    const bars=sorted.slice(0,s.globalAll?35:10).map(([key,v],i)=>
      `<div class="importance" data-name="${key}"><small>${i+1}</small><span>${names[key]}</span>
       <svg viewBox="0 0 100 10" preserveAspectRatio="none"><rect width="${100*v/sorted[0][1]}" height="10" rx=".6" fill="currentColor"/></svg>
       <b>${fmt(v)}</b></div>`).join('');
    body=`<div class="globalStudy"><div>
      <div class="line topic"><strong>平均绝对 SHAP 值</strong><small>单位 · RF02 正类分数</small></div>
      ${bars}<button class="link" data-more>${s.globalAll?'收起为前 10 项':'查看全部 35 项'}</button></div>
      <aside><h2>平常什么影响最大？</h2>
      <p>对验证集 72,894 条记录逐项取贡献绝对值，再按人岗对求平均。经历与职责相似度、薪资区间重叠排在前两位。</p>
      <p>绝对值只衡量影响幅度。具体某条记录的贡献可能为正，也可能为负。</p>
      <p>要回答同一个人为什么先看到某个岗位，需要对两个岗位的贡献逐项相减。</p>
      <button class="link" data-open="errors">用案例比较两岗 →</button></aside></div>`;
  } else if(s.shap==='live') {
    body=`<div class="line topic"><strong>${contextLine(s,c)}</strong><button class="link" data-open="predict">修改条件 →</button></div>
      ${marks({'0':'A 岗 · 数据分析师','1':'B 岗 · 运营分析师'},'slot',String(s.job))}
      ${contributions(c.columns,s.data.current.jobs[s.job].gb,{prior:s.data.original.jobs[s.job].gb,delta:s.delta,all:s.all})}
      <p class="note">实时计算 GB10 的 35 项贡献。基准加贡献和得到对数几率，经过 sigmoid 转为正类分数。贡献变化以默认本科档案为参照。</p>`;
  } else {
    body=s.last?`<div class="line topic"><strong>上次揭示的样本 ${s.last.code}</strong><button class="link" data-open="history">再回放一条 →</button></div>
        ${contributions(c.columns,s.last.rf,{all:s.all})}
        <p class="note">RF02 按正类分数分解。基准值与 35 项贡献可直接相加，无须再做 sigmoid 转换。</p>`
      :`<div class="empty">先在历史回放中运行四个模型并揭示真实记录，再查看这条样本的 RF02 归档贡献。
        <button class="primary" data-open="history">开始历史回放</button></div>`;
  }
  return pageTitle('从全局重要性到单条预测','两种模型的原始贡献单位不同，请分别阅读')+
    `<section class="panel sheet">${options}${body}</section>`;
}
