// Formatting stays separate from the Python predictions. All comparisons use unrounded values.
const icons = {
  switch: 'M3 7h17l-4-4M21 17H4l4 4',
  history: 'M3 12a9 9 0 1 0 2-5.7L3 9m0-6v6h6m3-2v5l3 2',
  reset: 'M4 10a8 8 0 1 1 1 7M4 4v6h6',
  adjust: 'M3 6h3m4 0h11M3 18h11m4 0h3M3 12h8m4 0h6M6 4v4h4V4ZM11 10v4h4v-4ZM14 16v4h4v-4Z',
  person: 'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1',
  briefcase: 'M3 7h18v13H3zM9 7V4h6v3M3 11q9 5 18 0M12 12v3',
  plot: 'M11 3v18m-8-5h8v3H3zM11 5h10v3H11zM11 10.5h6v3h-6z',
  path: 'M9 3h6v5H9zM2 16h6v5H2zm14 0h6v5h-6ZM12 8v4M5 16v-4h14v4',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  trees: 'M2 17 8 5l6 12Zm10-9 3-6 7 14h-5M8 17v4m8-5v5',
  file: 'M5 3h10l4 4v14H5zM15 3v5h4M9 11h6M9 15h4',
  lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3',
  LR01: 'M3 3v18h18M6 17 20 5M7 11h.4m5 4h.4M17 10h.5',
  GB10: 'M4 20v-5h3v5ZM10 20V9h3v11Zm6 0V4h3v16Z',
  right: 'm9 5 7 7-7 7', arrow:'M4 12h16m-6-6 6 6-6 6',
  play: 'M7 4v16l13-8Z', eye: 'M2 12q10-15 20 0-10 15-20 0Zm13 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z'
};
export function icon(name) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icons[name]}"/></svg>`;
}

export const names = {
  intent_title:'意向与标题相似度', exp_title:'经历与标题相似度',
  intent_body96:'意向与职责相似度', exp_body96:'经历与职责相似度',
  city_match:'命中意向城市', live_match:'与居住地同城', first_city:'命中首选城市',
  role_match:'命中意向方向', current_role_match:'与当前方向相符', role_unknown:'岗位方向未知',
  degree_gap:'学历差', degree_low:'学历不足', degree_unknown:'学历未知',
  years_gap:'工龄差', years_low:'工龄不足', years_unknown:'年限未知',
  pay_overlap:'薪资区间重叠', pay_low:'岗位薪资偏低', pay_shortfall:'相对薪资缺口', pay_unknown:'薪资未知',
  n_cities:'意向城市数', n_roles:'意向方向数', exp_chars_log:'经历长度对数', exp_missing:'缺少经历',
  career_years:'工龄', career_unknown:'工龄未知', body_chars_log:'职责长度对数', body_missing:'缺少职责',
  title_chars:'标题长度', positions_log:'招聘人数对数', positions_unknown:'招聘人数未知',
  salary_min_log:'岗位薪资下限对数', salary_spread:'岗位薪资跨度对数', min_degree:'最低学历编码',
  required_years:'最低年限'
};
export const families = {LR01:'逻辑回归',DT02:'决策树',RF02:'随机森林',GB10:'LightGBM'};
const codes = Object.keys(families);
export const fmt = x => x.toFixed(6);
const plain = x => Number(fmt(x)).toString();
export const sign = x => (x > 0 ? '+' : '') + fmt(x);
const tone = x => x > 0 ? 'up' : x < 0 ? 'down' : 'same';
export const amount = x => x.toLocaleString('en-US');
export const letter = index => index === 0 ? 'A' : 'B';
const badge = i => `<b class="badge ${letter(i)}">${letter(i)}</b>`;
export function jobCard(j,i) {
  return `<details class="job ${letter(i)}">
    <summary>${badge(i)}<strong>${j.title}</strong>${icon('right')}
    <small>${j.degree} · ${amount(j.low)}–${amount(j.high)} 元</small></summary><p>${j.text}</p></details>`;
}

function family(code) {
  const glyph = ({DT02:'path', RF02:'trees'})[code] || code;
  return `<div class="family ${code}"><span>${icon(glyph)}</span><div>${families[code]}<small>${code}</small></div></div>`;
}
function meter(now, base, i) {
  const d = now.score - base.score;
  const change = d === 0 ? '' : `<span class="delta ${tone(d)}">${sign(d)}</span>`;
  return `<td class="metric ${letter(i)}" data-positive="${now.positive}" title="基准 ${fmt(base.score)} · 当前预测${now.positive?'投递':'未投递'}">
    <div><i role="img" aria-label="${now.positive?'预测投递':'预测未投递'}" class="dot ${now.positive?'':'hollow'}"></i><b class="num">${fmt(now.score)}</b>${change}</div>
    <svg class="meter" viewBox="0 0 1000 10" preserveAspectRatio="none" aria-hidden="true">
      <rect width="1000" height="6" y="2" rx="3" class="track"/>
      <rect width="${now.score*1000}" height="6" y="2" rx="3" fill="currentColor"/>
      <rect x="${now.cut*1000}" y="0" width="7" height="10" rx="2" fill="#405364"/>
    </svg></td>`;
}
function rank(r) {
  return ({tie:'并列', A:'A 优先', B:'B 优先'})[r];
}
export function scoreTable({original, current}, jobs) {
  return `<table class="models"><thead><tr><th>分类器</th><th>阈值</th>
    ${jobs.map((j,i)=>`<th>${badge(i)} ${j.title}</th>`).join('')}<th>两岗次序</th></tr></thead>
    <tbody>${codes.map(k=>{
      const last = original.order[k], next = current.order[k];
      const before = last === next ? '' : `<small>${last==='tie'?'并列':last} → </small>`;
      return `<tr data-code="${k}"><th>${family(k)}</th>
        <td class="cut">${fmt(current.jobs[0].models[k].cut)}</td>
        ${current.jobs.map((j,i)=>meter(j.models[k],original.jobs[i].models[k],i)).join('')}
        <td><span class="rank ${next}">${before}${rank(next)}</span></td></tr>`;
    }).join('')}</tbody></table>`;
}

function pairSwitch(id, a, b, second) {
  return `<div class="pair">
    <button data-toggle="${id}" data-value="0" aria-pressed="${!second}">${a}</button>
    <button data-toggle="${id}" data-value="1" aria-pressed="${second}">${b}</button></div>`;
}
function featureList(columns, old, now, diff, only) {
  const header = `<div class="line sub"><strong>变化 ${diff.changed.length} / 35 项</strong>
    ${pairSwitch('only','全部特征','只看变化',only)}</div>`;
  const indices = columns.map((name,i)=>i).filter(i=>!only || diff.changed.includes(columns[i]));
  indices.sort((a,b)=>Number(diff.changed.includes(columns[b]))-Number(diff.changed.includes(columns[a])));
  if (!indices.length) return header + '<p class="empty">当前岗位的 35 项特征与基准一致。</p>';
  return header+`<div class="scroll featureScroll"><table class="features"><thead><tr>
    <th>特征</th><th>基准</th><th>当前</th><th>差值</th></tr></thead><tbody>
    ${indices.map(i=>{
      const a = old.features[i], b = now.features[i], key = columns[i];
      return `<tr data-feature="${key}" class="${a===b?'':'changed'}"><th>${names[key]} <small>${key}</small></th>
        <td>${plain(a)}</td><td>${plain(b)}</td><td class="${tone(b-a)}">${a===b?'—':sign(b-a)}</td></tr>`;
    }).join('')}</tbody></table></div>`;
}
function decision(old, now) {
  const sameLeaf = old.path.length===now.path.length && old.path.every((p,i)=>{
    const q=now.path[i];
    return p.feature===q.feature && p.op===q.op && p.cut===q.cut;
  });
  const track = (title,job) => `<div class="route"><span>${title}</span>${job.path.map(item=>
      `<div class="node"><strong>${names[item.feature]}</strong><small>${plain(item.value)} ${item.op==='>'?'&gt;':'≤'} ${plain(item.cut)}</small></div>${icon('right')}`
    ).join('')}<div class="leaf">叶节点<b>${fmt(job.models.DT02.score)}</b></div></div>`;
  return `<div class="line sub"><strong>DT02 · 从根节点到叶节点</strong><span>${sameLeaf?'两次进入相同叶节点':'决策路径已改变'}</span></div>
    <div class="scroll">${track('基准',old)}${track('当前',now)}</div>
    <p class="note">节点下方依次是特征值、判断方向和切分阈值。${sameLeaf?'两次判断方向相同，因此这棵树的分数不变。':''}</p>`;
}
function forest(old, now, diff) {
  const mean = now.models.RF02.score;
  return `<div class="line sub"><strong>RF02 · 160 棵树</strong><span>每个方格代表一棵树，按模型中的顺序排列</span></div>
    <div class="forest">
      <div class="grove">${diff.direction.map((d,i)=>
        `<span class="${tone(d)}" title="第 ${i+1} 棵 · ${fmt(old.trees[i])} → ${fmt(now.trees[i])}"></span>`).join('')}
      </div>
      <div><div class="counts">${[['up','上升'],['same','不变'],['down','下降']].map(([key,title])=>
        `<div class="${key}">${title}<b>${diff[key]}</b></div>`).join('')}</div>
      <div class="mean">平均分 <b>${fmt(old.models.RF02.score)} → ${fmt(mean)}</b></div>
      <small>平均分变化 ${sign(mean-old.models.RF02.score)}</small></div>
    </div>`;
}

export function contributions(columns, current, {prior=null, delta=false, all=false}={}) {
  const history = prior === null;
  const diff = delta && !history;
  const terms = current.terms.map((v,i) => diff ? v-prior.terms[i] : v);
  const sorted = terms.map((value,i)=>({name:names[columns[i]],value,code:columns[i]}))
                      .sort((a,b)=>Math.abs(b.value)-Math.abs(a.value));
  const displayed = all ? sorted : sorted.slice(0,5);
  if (!all) displayed.push({name:'其余 30 项合计',value:sorted.slice(5).reduce((s,r)=>s+r.value,0)});
  const max = Math.max(...displayed.map(r=>Math.abs(r.value))) || 1;
  const total = terms.reduce((s,v)=>s+v,0);
  const title = history ? 'RF02 · 归档贡献' : 'GB10 · 实时贡献';
  const group = history ? '<small>单位为正类分数</small>' : pairSwitch('delta','当前贡献','贡献变化',diff);
  const base = diff ? prior.raw : current.base;
  const lost = diff && !terms.some(v=>v!==0);
  const rawTitle = history?'还原分数':'当前对数几率';
  return `<div class="line sub"><strong>${title}</strong>${group}</div>
    <div class="explanation">
      <div>
        <div class="bars">${displayed.map(r=>{
          const width=Math.abs(r.value)/max*98;
          return `<div class="barRow ${tone(r.value)}" title="${r.code||r.name}">
            <span>${r.name}</span>
            <svg viewBox="0 0 200 12" preserveAspectRatio="none" aria-hidden="true">
              <rect x="${r.value<0?100-width:100}" y="1" width="${width}" height="10" rx="2" fill="currentColor"/>
              <path d="M100 0v12" stroke="#9cabb6" stroke-width="1"/>
            </svg><b>${sign(r.value)}</b></div>`;
        }).join('')}</div>
        <div class="line caption"><span><i class="down">− 拉低</i> &nbsp; <i class="up">+ 推高</i></span>
        <button class="link" data-expand>${all?'收起为前 5 项':'查看全部 35 项'}</button></div>
      </div>
      <div class="audit">
        <div>${diff?'基准输入的对数几率':'模型基准值'} <b>${fmt(base)}</b></div>
        <div>35 项${diff?'贡献变化':'贡献'}之和 <b>${sign(total)}</b></div>
        <div class="sum">${rawTitle} <b>${fmt(current.raw)}</b></div>
        ${history?'':`<div>Sigmoid 转换后 <b>${fmt(current.restored)}</b></div>`}
        <small>还原误差 ${current.error.toExponential(2)}</small>
      </div>
    </div>${lost?'<p class="note">贡献与基准一致。试试切换学历或期望月薪。</p>':''}`;
}

export function explain(state,columns) {
  const {data,job,view,only,delta,all} = state;
  const old = data.original.jobs[job], now = data.current.jobs[job], diff = data.changes[job];
  if(view==='features') return featureList(columns,old,now,diff,only);
  if(view==='path') return decision(old,now);
  if(view==='forest') return forest(old,now,diff);
  return contributions(columns,now.gb,{prior:old.gb,delta,all});
}

export function profile(facts) {
  const rows = [
    ['意向城市', facts.city?'符合':'不符'], ['意向方向',facts.role===null?'方向未知':facts.role?'符合':'不符'],
    ['学历要求', facts.degreeOk===null?'未知':facts.degreeOk?'达到':'未达到'], ['年限要求',facts.yearsOk===null?'未知':facts.yearsOk?'达到':'未达到'],
    ['薪资关系',facts.payBelow===null?'未知':facts.payBelow?'岗位上限低于期望下限':'未发现缺口'],
    ['个人经历',facts.experience?'有记录':'无记录']
  ];
  return rows.map(([key,val])=>`<div><dt>${key}</dt><dd>${val}</dd></div>`).join('');
}
export function replay(state,columns) {
  const {prediction,answer,all} = state;
  const stage = answer ? 2 : prediction ? 1 : 0;
  const steps=['看条件','看预测','看记录'].map((v,i)=>
    `<span class="${i===stage?'active':''}">${i+1} ${v}</span>`).join('');
  const rows=codes.map(code=>{
    const m=prediction?.models[code];
    const match=answer && m.positive===answer.delivered;
    return `<tr data-code="${code}"><th>${family(code)}</th>
      <td>${m?fmt(m.score):'—'}</td><td>${m?fmt(m.cut):'—'}</td>
      <td>${m?(m.positive?'预测投递':'预测未投递'):'尚未运行'}</td>
      ${answer?`<td class="${match?'up':'down'}">${match?'正确':m.positive?'误报':'漏判'}</td>`:''}</tr>`;
  }).join('');
  const table = `<table class="historyTable"><thead><tr><th>分类器</th><th>模型分数</th><th>阈值</th>
    <th>模型判断</th>${answer?'<th>对照结果</th>':''}</tr></thead><tbody>${rows}</tbody></table>`;
  let action = `<p>先看匹配条件，猜一猜这位求职者会投递吗？</p>
    <button class="primary" id="predict">${icon('play')}运行四个模型</button>`;
  let reason = '';
  if (prediction && !answer) action = `<p>四个模型按各自的阈值做出判断。你更相信哪一个？</p>
    <button class="primary" id="reveal">${icon('eye')}揭示真实投递记录</button>`;
  if (answer) {
    const hits=codes.filter(k=>prediction.models[k].positive===answer.delivered).length;
    action=`<p class="outcome">真实记录　<strong>${answer.delivered?'已投递':'未投递'}</strong></p><p>${hits} / 4 个模型判断正确</p>`;
    const negative=columns.map((key,i)=>({key,value:answer.rf.terms[i]})).filter(t=>t.value<0)
      .sort((a,b)=>a.value-b.value).slice(0,2).map(t=>names[t.key]);
    reason=`<div class="line"><h2>随机森林为什么给出这个分数？</h2>
      <button class="link" data-open="shap" data-target="case">对照全局重要性 →</button></div>${contributions(columns,answer.rf,{all})}
      <p class="note">${negative.length?'拉低分数最多的特征是'+negative.join('和')+'。':''}贡献解释模型如何打分，无法说明求职者的真实动机。</p>`;
  }
  return {steps,table,action,reason};
}
