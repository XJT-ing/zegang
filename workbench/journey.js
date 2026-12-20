'use strict';
// All persistent records pass through this allow-list. Never store a résumé, a raw URL or an answer.
const states=['待准备','准备中','已投递','面试中','已获录用','已结束'];
const shelfKind=globalThis.DEMO_FEED?.exampleOnly?'practice':'market';
const shelfKey='zegang.bookmarks.v1.'+shelfKind;
const maxSaved=600;
let tracked=new Map(), disk=true;
const dayCN=()=>new Date(Date.now()+28800000).toISOString().slice(0,10);
function checkStr(v,n){
  if(typeof v!=='string'||v.length>n||/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(v))throw Error('文件中的文字无效。');
  return v;
}
function checkID(id){
  if(typeof id!=='string'||!/^m\d{12,24}$/.test(id))throw Error('岗位编号无效。');
  return id;
}
function cleanRecord(r){
  const day=/^20\d\d-\d\d-\d\d$/;
  if(!states.includes(r.stage)||typeof r.star!=='boolean'||!day.test(r.updated)||r.next&&!day.test(r.next))
    throw Error('岗位状态或日期无效。');
  return {id:checkID(r.id),title:checkStr(r.title,180),company:checkStr(r.company,90),
    star:r.star,stage:r.stage,updated:checkStr(r.updated,10),next:checkStr(r.next||'',10)};
}
function recordsOf(arr){
  if(!Array.isArray(arr)||arr.length>maxSaved)throw Error('岗位记录超过 600 条。');
  const list=arr.map(cleanRecord);
  return new Map(list.map(r=>[r.id,r]));
}
function loadShelf(){
  try{tracked=recordsOf(JSON.parse(localStorage.getItem(shelfKey)||'[]'));}
  catch{disk=false;}
}
function commitShelf(next){
  if(next.size>maxSaved)throw Error('最多保存 600 条，请先整理旧记录。');
  const data=[...next.values()].map(cleanRecord);
  tracked=recordsOf(data);
  try{
    if(data.length)localStorage.setItem(shelfKey,JSON.stringify(data));
    else localStorage.removeItem(shelfKey);
    disk=true;
  }catch{disk=false;}
}
function trackJob(j,patch){
  const old=tracked.get(j.id);
  const row=cleanRecord({...{id:j.id,title:j.title,company:j.company,star:false,stage:states[0],next:''},...old,...patch,updated:dayCN()});
  const next=new Map(tracked);
  if(!row.star&&row.stage===states[0]&&!row.next)next.delete(j.id);
  else next.set(j.id,row);
  commitShelf(next);
}
function saveControl(j){
  if(j.source!=='market')return '';
  const row=tracked.get(j.id);
  return `<div class="recordActions"><button class="mark" data-star="${j.id}" aria-pressed="${!!row?.star}">${row?.star?'★ 已收藏':'☆ 收藏'}</button>
    <button class="link" data-stage="${j.id}">${esc(row?.stage||'记投递')} ›</button></div>`;
}
function connectRecords(){
  bind('[data-star]',el=>{
    const j=s.rank.jobs.find(t=>t.id===el.dataset.star);
    try{trackJob(j,{star:!tracked.get(j.id)?.star});}catch(e){return note(e.message);}
    const saved=!!tracked.get(j.id)?.star;
    el.textContent=saved?'★ 已收藏':'☆ 收藏';el.setAttribute('aria-pressed',String(saved));
    note(!disk?'浏览器未允许保存，记录暂存本页。':saved?'已收藏到本浏览器，在“我的”中查看。':'已取消收藏，已有投递记录单独保留。');
  });
  bind('[data-stage]',el=>progressEdit(s.rank.jobs.find(t=>t.id===el.dataset.stage)));
}
function progressEdit(j,filter=null){
  const old=tracked.get(j.id);
  dialog('投递进度',`<small>${esc(j.company)}</small><h3>${esc(j.title)}</h3>
    <label>当前进度<select id="stage">${options(states.map(x=>[x,x]),old?.stage||states[1])}</select></label>
    <label>下次跟进日期（可选）<input id="followDate" type="date" min="2000-01-01" max="2099-12-31" value="${esc(old?.next||'')}"></label>
    <label class="tick"><input type="checkbox" id="alsoStar" ${old?.star?'checked':''}>同时收藏</label>
    <p>仅记录你自己完成的操作。系统不会代投或向企业发送任何信息。跟进提醒仅在本页内显示。</p>
    <div class="bar">${old?'<button id="forgetRow">移除记录</button>':'<small>保存在当前浏览器</small>'}<button class="primary" id="applyStage">保存进度</button></div>`);
  function finish(){
    if(s.step===1)results();
    if(s.step===3)review();
    if(s.step===0)profile();
    if(filter!==null)showShelf(filter);else modal.close();
    note(disk?'已更新本浏览器的求职记录。':'浏览器未允许保存，记录暂存本页。');
  }
  act('applyStage',()=>{
    if(!$('followDate').reportValidity())return;
    const patch={star:$('alsoStar').checked,stage:$('stage').value,next:$('followDate').value};
    if(!patch.star&&!patch.next&&patch.stage===states[0])patch.star=true;
    try{trackJob(j,patch);finish();}catch(e){note(e.message);}
  });
  act('forgetRow',()=>{
    if(!confirm('移除此岗位的收藏和投递进度？'))return;
    const next=new Map(tracked);next.delete(j.id);commitShelf(next);finish();
  });
}
function due(r){return r.next&&r.next<=dayCN()&&r.stage!=='已结束';}
function showShelf(filter='全部'){
  highlight('mine');
  const current=new Map(datedPool(catalog.market).map(x=>[x.job.id,x.job]));
  const list=[...tracked.values()].sort((a,b)=>Number(!!due(b))-Number(!!due(a))||b.updated.localeCompare(a.updated));
  const picks=list.filter(r=>filter==='全部'||filter==='收藏'&&r.star||filter==='待跟进'&&due(r)||filter===r.stage);
  dialog('收藏与投递',`<div class="impactGrid counts"><div><b>${list.filter(t=>t.star).length}</b><small>已收藏</small></div>
    <div><b>${list.filter(t=>['已投递','面试中','已获录用'].includes(t.stage)).length}</b><small>投递及后续</small></div>
    <div><b>${list.filter(due).length}</b><small>待跟进</small></div></div>
    <label>查看<select id="shelfFilter">${options(['全部','收藏','待跟进',...states].map(x=>[x,x]),filter)}</select></label>
    ${picks.map(r=>`<div class="shelfRow"><small>${esc(r.company)} · ${r.updated} 更新</small><h3>${r.star?'★ ':''}${esc(r.title)}</h3>
      ${r.next?`<p class="${due(r)?'warn':''}">${due(r)?'待跟进':'跟进日期'}　${r.next}</p>`:''}
      <div class="row"><button class="mark" data-log="${r.id}">${r.stage} ›</button>${current.has(r.id)?`<button class="link" data-reopen="${r.id}">查看岗位</button>`:'<small>本期未核实，保留记录</small>'}</div></div>`).join('')||'<p>暂时没有记录。浏览岗位时点“收藏”或“记投递”，就可以在这里继续。</p>'}
    <small>${disk?'仅此浏览器保存。清空本次不会删除收藏。':'当前不允许持久保存，请导出接续文件。'}</small>
    <div class="bar"><button id="clearShelf" class="link" ${!list.length?'disabled':''}>清除全部记录</button><button id="backMine">返回我的</button></div>`);
  $('shelfFilter').onchange=e=>showShelf(e.target.value);
  bind('[data-log]',el=>progressEdit(tracked.get(el.dataset.log),filter));
  bind('[data-reopen]',el=>openJob(el.dataset.reopen));
  act('backMine',mine);
  act('clearShelf',()=>{if(confirm('清除这个浏览器中所有收藏和投递记录？')){
    commitShelf(new Map());if(s.step===1)results();if(s.step===0)profile();showShelf();
  }});
}
async function openJob(id){
  if(!datedPool(catalog.market).some(x=>x.job.id===id))return note('本期未核实。');
  let index=s.rank?.jobs.findIndex(j=>j.id===id)??-1;
  if(index<0){
    if(!discard())return;
    modal.close();
    await search({source:'market',mode:'smart',area:'',strategy:'default',experience_lines:null},null,true);
    index=s.rank?.jobs.findIndex(j=>j.id===id)??-1;
  }
  if(index<0)return note('当前岗位不可用，记录仍在。');
  modal.close();s.page=Math.floor(index/5);goto(1,false);
  const el=main.querySelector(`[data-card="${id}"]`);
  el?.classList.add('fromShelf');el?.scrollIntoView({block:'center'});
}

// The random recovery code is displayed separately and never put into the file or persistent storage.
async function sealSession(doc){
  const key=crypto.getRandomValues(new Uint8Array(16)),iv=crypto.getRandomValues(new Uint8Array(12));
  const k=await crypto.subtle.importKey('raw',key,'AES-GCM',false,['encrypt']);
  const raw=new TextEncoder().encode(JSON.stringify(doc));
  if(raw.length>3500000)throw Error('文件过大，请减少携带内容。');
  const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv},k,raw);
  return {code:Array.from(key,b=>b.toString(16).padStart(2,'0')).join('').match(/.{4}/g).join('-'),
    file:new Blob(['ZG01',iv,cipher],{type:'application/octet-stream'})};
}
async function unsealSession(buf,code){
  const key=code.trim().replace(/[-\s]/g,'');
  if(!/^[0-9a-f]{32}$/i.test(key)||buf.byteLength>3500032||buf.byteLength<32||
     new TextDecoder().decode(buf.slice(0,4))!=='ZG01')throw Error('请核对接续文件和接续码。');
  const k=await crypto.subtle.importKey('raw',Uint8Array.from(key.match(/../g),b=>parseInt(b,16)),'AES-GCM',false,['decrypt']);
  const raw=await crypto.subtle.decrypt({name:'AES-GCM',iv:buf.slice(4,16)},k,buf.slice(16));
  return JSON.parse(new TextDecoder().decode(raw));
}
function portableState(withCV){
  const out={format:1,kind:shelfKind,history:[...tracked.values()].map(cleanRecord)};
  if(!withCV)return out;
  if(s.selected.some(j=>j.source!=='market'))throw Error('只支持近期岗位的求职草稿，请先导出外部岗位或研究快照的简历。');
  const {city,direction,degree,days,year,months,mode,area,withHistory}=s.prefs;
  if(s.versions.length&&!s.versions.every(v=>s.selected.some(j=>j.id===v.job.id)))throw Error('请先核对已选岗位。');
  out.draft={resume:s.resume,prefs:{city,direction,degree,days,year,months,mode,area,withHistory},selected:s.selected.map(j=>j.id),
    questions:s.questions.map(q=>({label:q.label,term:q.term,question:q.question,hint:q.hint,ids:q.scope.map(j=>j.id)})),
    answers:s.answers,pending:s.pending,index:s.index,tab:s.tab,
    versions:s.versions.map(v=>({id:v.job.id,text:v.text,facts:v.facts}))};
  return out;
}
function checkedDraft(d,jobs){
  const fail=()=>{throw Error('接续内容或岗位范围有误，请重新导出。');};
  if(!Array.isArray(d.selected)||d.selected.length>3||new Set(d.selected).size!==d.selected.length)fail();
  const selected=d.selected.map(id=>jobs.find(j=>j.id===checkID(id)));
  if(selected.some(j=>!j))throw Error('所选岗位已不在当前候选，原草稿未改。可只合并收藏与进度。');
  const checkedIds=(ids,scope)=>{
    if(!Array.isArray(ids)||ids.length>3||new Set(ids).size!==ids.length||ids.some(id=>!scope.includes(checkID(id))))fail();
    return ids;
  };
  if(![d.questions,d.answers,d.pending,d.versions].every(a=>Array.isArray(a)&&a.length<=4))fail();
  const questions=d.questions.map(q=>{
    const ids=checkedIds(q.ids,d.selected);
    if(!ids.length)fail();
    return {scope:ids.map(id=>selected.find(j=>j.id===id)),term:checkStr(q.term,150),label:checkStr(q.label,200),
      question:checkStr(q.question,650),hint:checkStr(q.hint,450)};
  });
  const answersOf=(arr,pending)=>arr.map((a,i)=>{
    if(!a)return null;
    if(!questions[i])fail();
    const ids=checkedIds(a.ids,questions[i].scope.map(j=>j.id)),action=checkStr(a.action,580),result=checkStr(a.result,380);
    if(!pending&&(!action.trim()||!ids.length))fail();
    return {ids,action,result,text:joinFact(action,result)};
  });
  const answers=answersOf(d.answers,false),pending=answersOf(d.pending,true);
  if(d.versions.length&&d.versions.length!==selected.length)fail();
  const versions=d.versions.map((v,i)=>{
    const job=selected[i];
    if(v.id!==job.id||!Array.isArray(v.facts)||v.facts.length>4)fail();
    const facts=v.facts.map(f=>{
      if(!Number.isInteger(f.source)||!answers[f.source]?.ids.includes(job.id)||typeof f.enabled!=='boolean')fail();
      return {source:f.source,enabled:f.enabled,text:checkStr(f.text,1000),anchor:checkStr(f.anchor||'',40000),after:f.after===true};
    });
    return {job,organized:organizeDraft(d.resume,job),text:checkStr(v.text,40000),confirmed:false,facts};
  });
  const position=(k,n)=>Number.isInteger(k)&&k>=0&&k<n?k:0;
  return {selected,questions,answers,pending,versions,tab:position(d.tab,versions.length),index:position(d.index,questions.length)};
}
function cleanPrefs(p){
  const num=(n,max)=>Number.isInteger(n)&&n>=0&&n<=max?n:0;
  return {withHistory:p.withHistory===true,city:checkStr(p.city,80),direction:checkStr(p.direction,120),area:checkStr(p.area||'',40),
    days:num(p.days,7),months:num(p.months,12),year:p.year>=2000?num(p.year,2099):0,
    degree:['大专','本科','硕士','博士'].includes(p.degree)?p.degree:'',mode:p.mode==='strict'?'strict':'smart',source:'market'};
}
async function recoverSession(doc,withCV){
  if(doc.format!==1||doc.kind!==shelfKind)throw Error('文件与此版岗位库不匹配。');
  const next=new Map(tracked);
  for(const [id,r] of recordsOf(doc.history))if(!next.has(id)||r.updated>=next.get(id).updated)next.set(id,r);
  let candidate;
  if(doc.draft&&withCV){
    const d=doc.draft,resume=checkStr(d.resume,40000),prefs=cleanPrefs(d.prefs);
    const rank=await searchJobs({resume,preferences:prefs,imported:[]});
    if(prefs.area){rank.jobs=rank.jobs.filter(j=>j.category===prefs.area);rank.total=rank.jobs.length;rank.conflicts=rank.jobs.filter(j=>j.conflict||j.conditions.status==='条件冲突').length;}
    const parts=checkedDraft(d,rank.jobs);
    candidate={...initial(),resume,prefs,rank,...parts,lastResume:resume,label:'跨设备接续',filters:JSON.stringify(prefs)};
  }
  if(!confirm(`将合并 ${doc.history.length} 条求职记录。同日冲突采用导入记录。${candidate?'当前简历与草稿将被替换，各岗需要重新确认。':'保留当前简历与草稿。'}继续吗？`))return;
  commitShelf(next);
  if(candidate){epoch++;s=candidate;modal.close();goto(s.versions.length?3:s.questions.length?2:s.selected.length?1:0);}
  else {if(s.step===1)results();if(s.step===0)profile();showShelf();}
  note(disk?'已接续。草稿仅保留在本页，请核实最新岗位要求。':'当前浏览器未允许持久保存。');
}
function handoff(){
  if(!globalThis.crypto?.subtle)return note('接续需要浏览器支持 Web Crypto，请使用 HTTPS 或电脑本机版。');
  dialog('换设备继续',`<p>生成加密文件，再到另一台设备的“我的 → 换设备继续”打开。文件和接续码请分开保管。仅自己使用，丢失接续码无法恢复。</p>
   <section><h3>从这台设备带走</h3><p>包含 ${tracked.size} 条收藏与投递记录。</p>
    <label class="tick"><input id="includeCV" type="checkbox">另带通用简历、筛选条件、近期岗位问答和分岗草稿</label>
    <button class="primary" id="saveSession">下载加密文件</button><div id="keyBox" hidden><label>接续码 · 请单独保存<input id="sessionKey" readonly></label><button id="copyKey">复制接续码</button></div></section>
   <h3>在这台设备继续</h3><input id="openSession" type="file" accept=".zegang,application/octet-stream" aria-label="选择接续文件">
   <label>接续码<input id="enterKey" autocomplete="off" spellcheck="false" maxlength="65" type="password"></label>
   <label class="tick"><input id="importCV" type="checkbox">同时恢复文件中的简历与草稿，替换本次内容</label>
   <button id="resumeSession" class="primary">核验并接续</button><p class="error" id="sessionError" role="alert"></p>`);
  const err=$('sessionError');
  act('saveSession',async()=>{
    const button=$('saveSession');button.disabled=true;
    try{
      const {code,file}=await sealSession(portableState($('includeCV').checked));
      if(!button.isConnected)return;
      const a=document.createElement('a');a.href=URL.createObjectURL(file);a.download='择岗接续-'+dayCN()+'.zegang';
      document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),10000);
      $('keyBox').hidden=false;$('sessionKey').value=code;
      button.hidden=true;$('includeCV').disabled=true;
    }catch(e){err.textContent=e.message;}finally{button.disabled=false;}
  });
  act('copyKey',async()=>{const f=$('sessionKey');f.select();try{await navigator.clipboard.writeText(f.value);$('copyKey').textContent='已复制，请勿与文件一起转发';}catch{err.textContent='请手动复制上方接续码。';}});
  act('resumeSession',async()=>{
    const file=$('openSession').files[0],button=$('resumeSession');
    if(!file||file.size>3500032){err.textContent='请选择有效的 .zegang 文件。';return;}
    button.disabled=true;
    const withCV=$('importCV').checked,code=$('enterKey').value;
    try{
      const doc=await unsealSession(await file.arrayBuffer(),code);
      if(!button.isConnected)return;
      if(doc.draft&&!withCV&&!doc.history?.length){err.textContent='文件只含求职草稿，请勾选恢复简历与草稿。';return;}
      await recoverSession(doc,withCV);
    }catch(e){err.textContent=/所选岗位|岗位库不匹配/.test(e.message)?e.message:'文件或接续码无效，请检查是否对应。';}
    finally{button.disabled=false;}
  });
}
