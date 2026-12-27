import {families,fmt,sign,names,contributions} from './views.js';

function comparePair(s, columns) {
  const {answers,comparison:p}=s.answer;
  const [left,right]=p.codes;
  const a=answers[left].rf,b=answers[right].rf;
  const tags=p.codes.map((code,i)=>{
    const answer=answers[code],r=s.prediction.models[code].RF02;
    return `<div class="caseScore"><div><small>样本 ${code} · ${answer.delivered?'已投递':'未投递'}</small>
      <strong>第 ${p.ranks[i]} 名</strong></div>
      <div><small>${r.positive?'预测投递':'预测未投递'}</small><b>${fmt(r.score)}</b></div></div>`;
  }).join('');
  const sorted=columns.map((name,i)=>({name,i,d:p.terms[i]})).sort((x,y)=>Math.abs(y.d)-Math.abs(x.d));
  const gap=sorted.reduce((total,item)=>total+item.d,0);
  const education=['degree_gap','degree_low'].reduce((sum,k)=>sum+p.terms[columns.indexOf(k)],0);
  const rows=sorted.slice(0,s.all?35:5).map(({name,i,d})=>`<tr>
    <th>${names[name]}</th><td>${sign(a.terms[i])}</td><td>${sign(b.terms[i])}</td>
    <td class="${d>=0?'up':'down'}">${sign(d)}</td>
    <td><svg class="gap" viewBox="0 0 200 12" preserveAspectRatio="none">
      <path d="M100 0v12" stroke="#8194a0" stroke-width="1"/>
      <rect x="${100+Math.min(0,d*95/Math.abs(sorted[0].d))}" y="1" height="10"
        width="${Math.abs(d*95/sorted[0].d)}" fill="${d>=0?'#109d88':'#e77f5f'}" rx="2"/>
    </svg></td></tr>`).join('');
  return `<div class="line topic"><strong>RF02 · 同一人全部 ${p.count} 个候选中的名次</strong>
      <span>样本 ${left} − 样本 ${right}</span></div>
    <div class="caseScores">${tags}<div class="caseScore total"><div><small>分数差</small>
      <strong>${sign(p.gap)}</strong></div><div><small>35 项贡献差之和</small><b>${sign(gap)}</b></div></div></div>
    <p class="method">两岗都达到 RF02 的阈值 ${fmt(s.prediction.models[left].RF02.cut)}，但未投递的岗位排得更靠前。学历差与学历不足两项合计贡献 ${sign(education)}，其余特征抵消部分差距。两岗基准相同，相减后抵消。</p>
    <div class="scroll"><table class="research gapTable"><thead><tr><th>按绝对差值排列</th><th>样本 ${left} 贡献</th>
      <th>样本 ${right} 贡献</th><th>贡献差</th><th>向右推高前者</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="line footline"><small>单位为 RF02 正类分数。排名按完整候选池计算，不能用两条记录重排名次。</small>
      <button class="link" data-expand>${s.all?'收起为前 5 项':'查看全部 35 项'}</button></div>`;
}

function classify(s,columns) {
  const code=s.review;
  const record=s.answer.answers[code];
  const detail=Object.entries(s.prediction.models[code]).map(([key,point])=>
    `<div><b>${key}</b>　${point.positive===record.delivered?'正确':point.positive?'误报':'漏判'}</div>`).join('');
  const large=record.rf.terms.map((v,i)=>({v,i})).sort((x,y)=>Math.abs(y.v)-Math.abs(x.v))[0];
  return `<div class="line topic"><strong>样本 ${code} · ${record.delivered?'已投递':'未投递'}</strong><small>按各自阈值判断是否投递</small></div>
    <div class="classDetail">${detail}</div>
    ${contributions(columns,record.rf,{all:s.all})}
    <p class="note">这条记录中，${names[columns[large.i]]}的绝对贡献最大，数值为 ${sign(large.v)}。局部贡献说明模型怎么打分，不能说明当事人的动机。</p>`;
}

export function reviewPage(s,c) {
  const {prediction,answer,samples}=s;
  const entries=Object.keys(families);
  const head=entries.map(k=>`<th>${families[k]} · ${k}${prediction?`<small>阈值 ${fmt(prediction.models[samples[0].code][k].cut)}</small>`:''}</th>`).join('');
  const rows=samples.map(({code})=>{
    const record=answer?.answers[code];
    const cells=entries.map(k=>{
      if(!prediction) return '<td>—</td>';
      const point=prediction.models[code][k];
      const match=record && record.delivered===point.positive;
      const judgment=record?(match?'正确':point.positive?'误报':'漏判'):'';
      return `<td><b>${fmt(point.score)}</b><span>${point.positive?'投递':'未投递'}</span>
        ${record?`<em class="${match?'up':'down'}">${judgment}</em>`:''}</td>`;
    }).join('');
    return `<tr data-sample="${code}"><th>样本 ${code}</th>${cells}
      ${record?`<td>${record.delivered?'已投递':'未投递'}</td>`:''}</tr>`;
  }).join('');
  const action=answer?`<button class="link" data-batch="reset">重新打乱并回放</button>`:
    prediction?`<button class="primary" data-batch="reveal">揭示六条真实记录</button>`:
    `<button class="primary" data-batch="predict">批量预测六例</button>`;
  let detail='';
  if(answer) {
    const options=['pair',...samples.map(r=>r.code)].map(k=>
      `<button data-review="${k}" aria-pressed="${k===s.review}">${k==='pair'?'同人错排':'样本 '+k}</button>`).join('');
    detail=`<section class="panel sheet">
      <div class="filters">${options}</div>
      ${s.review==='pair'?comparePair(s,c.columns):classify(s,c.columns)}
    </section>`;
  }
  return `<div class="line sectionTitle"><h2>分类正确，排序就一定好吗？</h2>${action}</div>
    <section class="panel sheet">
      <div class="line"><strong>六例联合回放</strong>
        <small>${answer?'误报指没投却判为投递，漏判指投过却判为未投递。':'本轮编号已随机打乱。先比较预测，再揭示实际记录。'}</small></div>
      <div class="scroll"><table class="research six"><thead><tr><th>验证样本</th>${head}${answer?'<th>真实记录</th>':''}</tr></thead>
        <tbody>${rows}</tbody></table></div>
      <p class="note">${answer?'四个分类案例由原始 TREE 选取，另外两条来自同一用户。样本经过挑选，不能用这六条的命中率估计模型性能。':'分数达到模型阈值时预测为投递。也可以到交互预测逐条查看条件。'}</p>
    </section>${detail}`;
}
