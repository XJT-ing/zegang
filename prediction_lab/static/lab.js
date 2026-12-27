import {amount, explain, icon, jobCard, profile, replay, scoreTable} from './views.js';
import {dictionary} from './features.js';
import {overview,modelPage,shapPage} from './study.js';
import {reviewPage} from './review.js';

const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const state = {mode:'compare', job:0, view:'shap', only:false, delta:false, all:false,
               data:null, prediction:null, answer:null, page:'predict',
               group:0, experiment:'fixed',shap:'global', globalAll:false,last:null};
let config, study, serial=0;

async function api(endpoint,body={}) {
  const response = await fetch('/api/'+endpoint,{
    method:'POST', cache:'no-store', headers:{'Content-Type':'application/json','X-Lab':'local'},
    body:JSON.stringify(body)
  });
  const data = await response.json();
  if(!response.ok) throw new Error(data.error);
  return data;
}

function busy(isBusy) {
  for (const id of ['comparison','history','study']) $(id).setAttribute('aria-busy',String(isBusy));
  for (const b of all('#action button, [data-batch]')) b.disabled=isBusy;
}
async function run(endpoint,body,render) {
  // A slow reply to an earlier edit must never replace a later comparison or replay.
  const version=++serial;
  $('notice').hidden=true;
  busy(true);
  if(endpoint==='compare') all('[data-page],[data-mode]').forEach(b=>b.disabled=true);
  try {
    const result=await api(endpoint,body);
    if(version===serial) render(result);
    else if(result.ticket) discard(result.ticket);
  } catch(error) {
    if(version!==serial) return;
    clearReplay();
    $('study').replaceChildren();
    if(endpoint==='compare') for(const id of ['scores','live','explainer']) $(id).replaceChildren();
    $('loading').hidden=true;
    $('notice').hidden=false;
    $('notice').textContent=(error.message==='Failed to fetch'?'无法连接本机服务。':error.message)
      +' 请检查启动窗口并刷新页面。';
  } finally {
    if(version===serial) {
      busy(false);
      all('[data-page],[data-mode]').forEach(b=>b.disabled=false);
    }
  }
}
function selected(attribute,value) {
  all(`[data-${attribute}]`).forEach(b=>b.setAttribute('aria-pressed',String(b.dataset[attribute]===String(value))));
}
function discard(ticket) {
  if(ticket) api('discard',{ticket}).catch(()=>{ /* pending tickets also expire on the server */ });
}
function clearReplay() {
  if(!state.answer) discard(state.prediction?.ticket);
  state.prediction=state.answer=null;
  state.all=false;
  for(const id of ['steps','predictions','action','reason','facts','picker'])
    $(id).replaceChildren();
  $('reason').hidden=true;
}
function updateExplanation() {
  selected('view',state.view);
  selected('job',state.job);
  if(state.data) $('explainer').innerHTML=explain(state,config.columns);
}
function compare() {
  state.pay=$('pay').value;
  const input={degree:state.degree,pay:state.pay};
  selected('degree',state.degree);
  $('live').textContent='计算中…';
  run('compare',input,data=>{
    state.data=data;
    $('scores').innerHTML=scoreTable(data,config.jobs);
    const n=Object.keys(data.current.order).filter(k=>data.current.order[k]!==data.original.order[k]).length;
    const a=data.changes[0].changed.length,b=data.changes[1].changed.length;
    $('live').textContent=a+b===0?'基准输入 · 35 维特征':`A 岗变化 ${a} 项　B 岗变化 ${b} 项　${n} 个模型次序改变`;
    updateExplanation();
  });
}
function reset() {
  state.last=null;
  Object.assign(state,{degree:config.defaults.degree,job:0,view:'shap',only:false,delta:false,all:false});
  $('pay').value=config.defaults.pay;
  all('.job').forEach(el=>el.open=false);
  compare();
}
function renderHistory() {
  $('picker').innerHTML=state.samples.map(({code})=>
    `<button data-sample-code="${code}" aria-pressed="${code===state.code}">${code}</button>`).join('');
  $('facts').innerHTML=profile(state.samples.find(row=>row.code===state.code).facts);
  const {steps,table,action,reason}=replay(state,config.columns);
  $('steps').innerHTML=steps;
  $('predictions').innerHTML=table;
  $('action').innerHTML=action;
  $('reason').hidden=!reason;
  $('reason').innerHTML=reason;
}
function renderStudy() {
  const renderers={
    overview:()=>overview(study.overview),
    features:()=>dictionary(state,config),
    models:()=>modelPage(state,study.models),
    shap:()=>shapPage(state,config,study),
    errors:()=>reviewPage(state,config)
  };
  $('study').innerHTML=renderers[state.page]();
}
function refresh() {
  if(state.page!=='predict') renderStudy();
  else if(state.mode==='history') renderHistory();
  else updateExplanation();
}
function startRound() {
  clearReplay();
  state.last=null;
  state.review='pair';
  $('study').replaceChildren();
  run('preview',{},data=>{
    state.samples=data.samples;
    state.deck=data.deck;
    state.code=state.samples[0].code;
    refresh();
  });
}
function go(page,mode='compare') {
  ++serial;
  clearReplay();
  busy(false);
  state.page=page;
  state.mode=mode;
  $('notice').hidden=true;
  $('study').replaceChildren();
  const predict=page==='predict';
  $('study').hidden=predict;
  $('modebar').hidden=!predict;
  $('comparison').hidden=!predict || mode!=='compare';
  $('history').hidden=!predict || mode!=='history';
  $('tip').textContent=mode==='compare'?'修改学历或月薪，自动重算两个岗位。':'随机编号仅在本轮有效。先运行模型，再揭示记录。';
  selected('page',page);
  selected('mode',mode);
  $('viewport').scrollTop=0;
  window.scrollTo(0,0);
  if(page==='errors' || mode==='history') startRound();
  else if(!state.data) reset();
  else refresh();
}
function chooseSample(code) {
  if(code===state.code) return;
  ++serial;
  clearReplay();
  busy(false);
  state.code=code;
  state.last=null;
  renderHistory();
}
function requestPrediction(batch) {
  const data={deck:state.deck};
  if(!batch) data.code=state.code;
  run(batch?'predict-all':'predict',data,result=>{
    state.prediction=result;
    refresh();
  });
}
function reveal() {
  if(!state.prediction || state.answer) return;
  run('reveal',{ticket:state.prediction.ticket},result=>{
    state.answer=result;
    if(state.mode==='history') state.last={code:state.code,rf:result.rf};
    refresh();
  });
}
function dispatch(e) {
  const b=e.target.closest('button');
  if(!b || b.disabled) return;
  const d=b.dataset;
  if(d.page && d.page!==state.page) go(d.page);
  else if(d.mode && d.mode!==state.mode) {
    go('predict',d.mode);
    if(d.mode==='compare') reset();
  } else if(d.open) {
    if(d.open==='models' && d.target) state.experiment=d.target;
    if(d.open==='shap' && d.target) state.shap=d.target;
    if(d.open==='history') go('predict','history');
    else go(d.open);
  } else if(d.sampleCode) chooseSample(d.sampleCode);
  else if(b.id==='predict' || d.batch==='predict') requestPrediction(!!d.batch);
  else if(b.id==='reveal' || d.batch==='reveal') reveal();
  else if(d.batch==='reset' || b.id==='restart') startRound();
  else if('expand' in d || d.toggle) {
    if(d.toggle) state[d.toggle]=d.value==='1';
    else state.all=!state.all;
    refresh();
  } else if(d.group || d.experiment || d.shap || d.slot || d.review || 'more' in d) {
    if(d.group) state.group=Number(d.group);
    if(d.experiment) state.experiment=d.experiment;
    if(d.shap) state.shap=d.shap;
    if(d.slot) state.job=Number(d.slot);
    if(d.review) state.review=d.review;
    if('more' in d) state.globalAll=!state.globalAll;
    state.all=false;
    renderStudy();
  }
}
function bindFraming() {
  const toggle=$('pointer');
  toggle.onclick=()=>{
    const hidden=$('screen').classList.toggle('hidePointer');
    toggle.setAttribute('aria-pressed',String(hidden));
    toggle.querySelector('span').textContent=hidden?'显示网页指针':'隐藏网页指针';
  };
  document.addEventListener('keydown',e=>{
    if(e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.isComposing ||
       e.target.matches('input,textarea,[contenteditable]') || !toggle.offsetWidth) return;
    if(e.key.toLowerCase()==='h' && !e.repeat) {
      e.preventDefault();
      toggle.focus({preventScroll:true});
      toggle.click();
    }
    // Revealing the cases replaces the focused button, so target the inner scroll area explicitly.
    if((e.key==='Home'||e.key==='End') && !e.target.matches('select,.bars,.featureScroll')) {
      e.preventDefault();
      const viewport=$('viewport');
      viewport.scrollTop=e.key==='Home'?0:viewport.scrollHeight;
    }
  });
}
function bind() {
  all('[data-icon]').forEach(span=>{span.innerHTML=icon(span.dataset.icon);});
  $('jobs').innerHTML=config.jobs.map(jobCard).join('');
  $('experience').textContent=config.experience;
  $('degrees').innerHTML=config.degrees.map(d=>`<button data-degree="${d}">${d}</button>`).join('');
  for(const item of config.salaries) {
    const label=item.range ? item.range.map(amount).join(' – ') : '未知';
    $('pay').add(new Option(label,item.code));
  }
  $('pay').onchange=compare;
  $('reset').onclick=reset;
  all('[data-degree]').forEach(b=>b.onclick=()=>{
    state.degree=b.dataset.degree;
    compare();
  });
  all('[data-view]').forEach(b=>b.onclick=()=>{
    state.view=b.dataset.view;
    state.all=false;
    updateExplanation();
  });
  all('[data-job]').forEach(b=>b.onclick=()=>{
    state.job=Number(b.dataset.job);
    updateExplanation();
  });
  document.addEventListener('click',dispatch);
}
bindFraming();
run('setup',{},result=>{
  config=result;
  run('study',{},data=>{
    study=data;
    bind();
    $('loading').hidden=true;
    go('predict');
  });
});
