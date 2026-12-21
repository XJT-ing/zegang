'use strict';
const $=id=>document.getElementById(id);
const app=$('app'), modal=$('modal'), data=JSON.parse($('queue').textContent);
const {tasks,profiles,guide,rubric}=data;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const bind=(q,fn)=>document.querySelectorAll(q).forEach(el=>el.onclick=()=>fn(el));
function on(id,fn){if($(id))$(id).onclick=fn;}
const connected=location.protocol==='http:'&&location.hostname==='127.0.0.1';
const titles={match:'人岗相关性',dev:'岗位类型 · 开发',types:'岗位类型 · 正式'};
const intro={
 match:'从学生的经历和意向出发，判断哪些岗位值得优先申请。每份档案 10 条。',
 dev:'熟悉用工性质和实习类别的判定，记录规则需要改进的地方。单独分析。',
 types:'独立核对岗位原文。抽样类别已隐藏，使用固定口径，建议先做开发批。'
};
const trialProfile={direction:'传感器测试',degree:'本科',city:'深圳',days:3,resume:'电子工程，2027 届。在课程项目中用单片机读取温湿度传感器数据，校对读数并记录测量误差。'};
const trialSets={
 match:[
  ['传感器测试实习生','记录传感器读数，校对误差并整理测试表。','本科及以上，每周至少 3 天，硕士优先。',2,false,false,'任务与课程项目直接对应，本科和每周 3 天均满足要求。“硕士优先”不排除本科。'],
  ['传感器可靠性实习生','完成测量误差分析和设备测试。','本科及以上，每周必须到岗 5 天。',0,true,false,'任务相关，但每周最多 3 天无法满足明确的 5 天要求。硬冲突优先。'],
  ['测量系统实习生','采集传感器数据，使用 LabVIEW 编写自动测试程序。','本科及以上，每周 3 天，须有 LabVIEW 编程经验。',1,false,true,'数据采集有依据，LabVIEW 经验未写明，需要追问。没有写不等于明确不会。'],
  ['门店经营实习生','记录每日销售数据，负责会员招募和陈列调整。','本科及以上，每周 3 天。',0,false,false,'都涉及记录数据，但门店运营与传感器测试的核心任务无关。没有发现硬条件冲突。']
 ].map(([title,description,requirements,grade,conflict,unknown,why],i)=>({key:'练习 A'+(i+1),location:'深圳',title,description,requirements,answer:{grade,conflict,unknown,why}})),
 type:[
  ['全职设备工程师','维护自动化设备，正式员工入职后参加培训。','有相关实习经历者优先。','全职','不适用','标题明确招聘全职。“实习经历”说的是求职者过去的经历。'],
  ['运营实习生','协助社群活动。','每周 4 天，至少连续三个月。','实习','未注明','标题确认实习。每周天数和持续时间不能推断是日常还是暑期。'],
  ['产品助理 · 校园招聘','调研用户需求，整理问题清单。','面向应届毕业生，欢迎有实习经验的同学。','待核实','不适用','校招和应届身份都不能单独说明岗位性质。此时可选取上下文，也可注明缺乏明确原句并作简短解释。'],
  ['电路测试实习生','日常实习和暑期实习均开放，可选择其中一种。','每周至少 3 天，能连续到岗者优先。','实习','两者均明示','同一岗位明确开放两种机会，必须同时出现明确依据。']
 ].map(([title,description,requirements,employment_type,internship_type,why],i)=>({key:'练习 B'+(i+1),location:'深圳',title,description,requirements,answer:{employment_type,internship_type,why}}))
};
const today=()=>{const d=new Date();return new Date(d-d.getTimezoneOffset()*60000).toISOString().slice(0,10);};
function blank(key,match){
 const fields=match?{grade:null,conflict:null,unknown:null,date:''}:
  {employment_type:null,internship_type:null,reviewed_at:'',no_evidence:false,degree:'',degree_kind:'',days:'',days_kind:''};
 return {key,flagged:false,evidence_text:'',reason:'',...fields};
}
function initial(name){
 const t=tasks[name];
 return {schema:t.schema,token:t.token,rubric,status:'draft',cursor:t.items[0].key,labels:t.items.map(i=>blank(i.key,name==='match'))};
}
const states={}, revisions={}, dirty=new Set(), snapshots={};
for(const name in tasks){states[name]=initial(name);revisions[name]='';}
let current='', practice='', idx=0, trials=[], hintTimer, saveTimer, saving=false, error='', ready=false;
const isMatch=()=>practice?practice==='match':current==='match';
const items=()=>practice?trialSets[practice]:tasks[current].items;
const rows=()=>practice?trials:states[current].labels;
const validDate=s=>/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const dates=r=>r.date??r.reviewed_at;
const hasWork=r=>!!dates(r)||r.flagged;
const requiresKind=v=>!!v&&!['不限','不明确'].includes(v);
function issue(r,training=false){
 if('grade' in r){
  if(r.grade===null)return '请选择相关性分数。';
  if(r.conflict===null||r.unknown===null)return '请分别确认硬冲突和未知条件。';
  if(r.conflict&&r.grade!==0)return '明确硬冲突应给 0 分，请核对。';
  if(!training&&!r.reason.trim())return '请写一句你判断的理由。';
 }else{
  if(!r.employment_type)return '请选择用工性质。';
  if(!r.internship_type)return '请选择实习类别。';
  if(!training&&!r.evidence_text&&!(r.employment_type==='待核实'&&r.no_evidence&&r.reason.trim()))
   return r.no_evidence?'请写明为什么缺少判断依据。':'请点选标题或原文作为证据。';
  for(const k of ['degree','days'])if(requiresKind(r[k])!==!!r[k+'_kind'])return '请补齐附加条件的性质，或清空该条件。';
 }
 if(!training&&!validDate(dates(r)))return '请核对标注日期。';
 return '';
}
const complete=r=>!r.flagged&&!issue(r);
function counts(name){
 const all=states[name].labels;
 return {n:all.length,done:all.filter(complete).length,flagged:all.filter(a=>a.flagged).length};
}
function notice(s){
 $('notice').textContent=s;$('notice').hidden=false;
 clearTimeout(hintTimer);hintTimer=setTimeout(()=>$('notice').hidden=true,3500);
}
function dialog(title,body){
 modal.innerHTML='<div class="row"><h2 id="modalTitle">'+esc(title)+'</h2><button class="close plain" aria-label="关闭">×</button></div>'+body;
 modal.querySelector('.close').onclick=()=>modal.close();
 if(!modal.open)modal.showModal();
}
function status(){
 $('sync').textContent=!ready?'载入中':error?'保存异常':practice?'练习不计入进度':!connected?(dirty.size?'尚未下载进度':'离线副本'):saving||dirty.size?'保存中…':'已保存到本机';
 $('warning').hidden=!error&&(connected||!!practice);
 $('warning').innerHTML=error?esc(error)+' <button id="retry">重试保存</button>':
  '这是离线副本，关闭前请下载进度。双击 results 目录里的“打开人工评价.cmd”可自动保存到项目。';
 on('retry',()=>{if(!ready)return location.reload();error='';flush();});
}
async function api(body){
 const res=await fetch('/state',{method:body?'POST':'GET',headers:{'X-Review':'local','Content-Type':'application/json'},
  ...(body?{body:JSON.stringify(body)}:{})}).catch(()=>{throw Error('本机服务连接中断。先下载备份，重启后可载入。');});
 const obj=await res.json();
 if(!res.ok)throw Error(obj.error||'保存失败，请下载备份。');
 return obj;
}
async function flush(){
 if(!connected||saving||!ready||error)return;
 clearTimeout(saveTimer);
 saving=true;status();
 try{
  while(dirty.size){
   const name=dirty.values().next().value, response=structuredClone(states[name]);
   const ack=await api({task:name,revision:revisions[name],response});
   revisions[name]=ack.revision;
   if(ack.saved)snapshots[name]=ack.saved;
   if(JSON.stringify(response)===JSON.stringify(states[name]))dirty.delete(name);
  }
 }catch(e){error=e.message;}
 finally{saving=false;status();}
}
function changed(name,immediate=false){
 dirty.add(name);status();clearTimeout(saveTimer);
 if(immediate)flush();else saveTimer=setTimeout(flush,320);
}
window.addEventListener('beforeunload',e=>{if(dirty.size){e.preventDefault();e.returnValue='';}});
document.addEventListener('visibilitychange',()=>{if(document.hidden)flush();});
function exportFile(name){
 const state=states[name], final=state.status==='final';
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([JSON.stringify(state,null,2)],{type:'application/json'}));
 a.download=(name==='match'?'campus':'employment-'+name)+(final?'-labels.json':'-progress.json');
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
 if(!connected)dirty.delete(name);
 status();
}
function backups(){
 dialog('备份与恢复','<p>每项任务分开备份。文件包含编号、原文摘录和你的判断，请仅保存在本机。</p>'+
 Object.keys(tasks).map(name=>{
  const c=counts(name);
  return '<div class="row"><span>'+titles[name]+'　'+c.done+' / '+c.n+'</span><button data-export="'+name+'">下载'+(states[name].status==='final'?'答案':'进度')+'</button></div>';
 }).join('')+'<div class="actions"><button id="load" class="primary">载入进度或答案</button></div><p>支持以前导出的人岗评价 JSON。导入前会检查任务编号和冻结版本，载入后可继续核对。</p>');
 bind('[data-export]',b=>exportFile(b.dataset.export));
 on('load',()=>$('restoreFile').click());
}
function normalizeState(obj,name){
 const t=tasks[name], state=initial(name);
 const legacy=name==='match'&&obj.rubric===undefined&&obj.status===undefined;
 if(obj.schema!==t.schema||obj.token!==t.token||!Array.isArray(obj.labels)||obj.labels.length!==t.items.length||
    (!legacy&&(obj.rubric!==rubric||!['draft','final'].includes(obj.status))))throw Error('任务、条数或版本不一致。');
 state.labels=obj.labels.map((a,i)=>{
  const item=t.items[i], defaults=state.labels[i], r={...defaults};
  if(!a||a.key!==item.key)throw Error('编号缺失或与原始顺序不一致。');
  for(const key of Object.keys(defaults))if(Object.hasOwn(a,key))r[key]=a[key];
  const fail=()=>{throw Error('请检查 '+item.key+' 的编号、作答内容和日期。');};
  const sources=name==='match'?['title','description','requirements','location','end']:['title','description','requirements'];
  if(item.key!==r.key||typeof r.flagged!=='boolean'||typeof r.reason!=='string'||r.reason.length>1200||
     typeof r.evidence_text!=='string'||(r.evidence_text&&(!r.evidence_text.trim()||!sources.some(k=>item[k]?.includes(r.evidence_text))))||
     typeof dates(r)!=='string'||(dates(r)&&!validDate(dates(r))))fail();
  if(name==='match'){
   if(![0,1,2,null].includes(r.grade)||![r.conflict,r.unknown].every(v=>[true,false,null].includes(v)))fail();
  }else{
   if(![null,'实习','全职','待核实'].includes(r.employment_type)||typeof r.no_evidence!=='boolean'||(r.no_evidence&&r.evidence_text)||
      !(r.employment_type==='实习'?[null,'日常','暑期','两者均明示','未注明']:[null,'不适用']).includes(r.internship_type))fail();
   for(const k of ['degree','days'])if(!['',...limits[k]].includes(r[k])||!['',...qualifiers].includes(r[k+'_kind']))fail();
  }
  return r;
 });
 state.cursor=state.labels.some(r=>r.key===obj.cursor)?obj.cursor:(state.labels.find(r=>!complete(r))||state.labels[0]).key;
 if(obj.status==='final'){
  if(!state.labels.every(complete))throw Error('答案尚有未完成项。');
  state.status='final';
 }
 return state;
}
$('restoreFile').onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{
  if(file.size>1000000)throw Error('文件过大。');
  const obj=JSON.parse(await file.text()),name=Object.keys(tasks).find(k=>tasks[k].schema===obj.schema);
  if(!name)throw Error('无法识别此版本。');
  const next=normalizeState(obj,name);
  const c=counts(name), n=next.labels.filter(complete).length;
  if(!confirm(titles[name]+'，文件完成 '+n+' 条，当前完成 '+c.done+' 条。载入将替换此任务的当前进度，已归档的答案保留。继续吗？'))return;
  modal.close();states[name]=next;changed(name,true);home();
 }catch(err){alert('当前内容已保留。'+err.message);}
 finally{e.target.value='';}
};
function help(which=isMatch()?'match':'type'){
 const show=key=>'<dl class="guide">'+guide[key].map(([a,b])=>'<dt>'+esc(a)+'</dt><dd>'+esc(b)+'</dd>').join('')+'</dl>';
 dialog('评分说明','<div class="actions"><button id="hm" aria-pressed="'+(which==='match')+'">人岗相关性</button><button id="ht" aria-pressed="'+(which==='type')+'">岗位类型</button></div>'+
 show(which)+'<p>练习材料为虚构示例，选择后可查看参考解释。正式任务没有建议答案。拿不准时可以标记“稍后复核”。</p><p>快捷键　人岗评分按 0、1、2，Ctrl + Enter 继续。正在输入文字时可用 Ctrl + Enter 保存并继续。</p>');
 on('hm',()=>help('match'));on('ht',()=>help('type'));
}

function home(){
 if(!ready)return;
 current=practice='';trials=[];modal.close();status();
 const total=Object.keys(tasks).reduce((n,k)=>n+counts(k).done,0);
 app.innerHTML=`<section class="hero"><div><small>独立练习　/　每组 4 道虚构题</small>
 <h1>先练习，再按自己的判断评阅</h1>
 <p>练习答完即看解析，不计入实验。正式评阅只展示材料，你可以分几次完成。</p>
 <div class="actions"><button id="tryMatch">练习人岗评分　→</button><button id="tryType" class="ghost">练习岗位类型</button></div></div>
 <svg aria-hidden="true" viewBox="0 0 260 172" fill="none">
 <circle cx="136" cy="85" r="81" fill="#216152"/><circle cx="136" cy="85" r="71" stroke="#559883" stroke-dasharray="2 6"/>
 <g transform="rotate(-13 106 86)"><rect x="55" y="24" width="95" height="122" rx="9" fill="#c6e2d3"/>
 <path d="M69 50h54M69 62h52M69 74h38M69 100h49M69 112h49M69 124h30" stroke="#699e87" stroke-width="4" stroke-linecap="round"/></g>
 <g transform="rotate(8 146 83)"><rect x="99" y="15" width="96" height="127" rx="9" fill="#fffdf5"/>
 <circle cx="124" cy="41" r="10" fill="#eac074"/><path d="M145 37h31M145 45h18M118 82h57M118 100h34M118 118h34" stroke="#8aaf9f" stroke-width="4" stroke-linecap="round"/>
 <path d="M118 64h39" stroke="#226653" stroke-width="6" stroke-linecap="round"/></g>
 <circle cx="191" cy="121" r="26" fill="#f2c47c"/><path d="m179 121 8 8 15-16" stroke="#124c40" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
 </svg></section>
 <div class="row headline"><h2>我的评价任务</h2><span class="headHint">已完成 <b>${total} / 90</b> 条　·　先做一份档案的 10 条即可</span></div>
 <div class="tasks">${Object.keys(tasks).map((name,i)=>{
  const c=counts(name),s=states[name],started=s.labels.some(hasWork),final=s.status==='final';
  const state=final?'查看完成记录':c.done===c.n?'待确认完成':started?'继续评阅':'开始评阅';
  return `<section class="panel task ${name}"><div class="row"><span class="tag">${['01　优先评阅','02　开发批','03　独立评价'][i]}</span>
    <span class="num">${c.done}<small> / ${c.n}</small></span></div>
    <h2>${titles[name]}</h2><p>${intro[name]}</p>
    <div><progress aria-label="${titles[name]}进度" value="${c.done}" max="${c.n}"></progress>
    <span class="mini">${final?'已确认完成':c.flagged?'待复核 '+c.flagged+' 条':c.done===c.n?'确认后保存独立答案':'剩余 '+(c.n-c.done)+' 条'}</span></div>
    <div class="actions"><button data-task="${name}" class="${!i?'primary':''}">${state}　→</button><button class="plain" data-map="${name}">进度表</button></div></section>`;
 }).join('')}</div>
 <p class="mini" style="margin-top:16px">${connected?'作答保存在项目的 Dataset/labels/review-v1 目录。看到“已保存到本机”后即可关闭，下次双击启动器继续。':'下载各任务的进度文件后，可在本机版通过“备份与恢复”继续。'}</p>`;
 on('tryMatch',()=>startTrial('match'));on('tryType',()=>startTrial('type'));
 bind('[data-task]',b=>start(b.dataset.task));bind('[data-map]',b=>showMap(b.dataset.map));
 window.scrollTo(0,0);
}
function startTrial(which){
 current='';practice=which;trials=items().map(j=>blank(j.key,isMatch()));show(0);
}
function start(name,pos){
 modal.close();practice='';current=name;
 if(states[name].status==='final')return finished();
 if(pos===undefined&&rows().every(complete))return summary();
 const saved=rows().findIndex(r=>r.key===states[name].cursor);
 show(pos??(saved>=0&&!complete(rows()[saved])?saved:Math.max(0,rows().findIndex(a=>!complete(a)))));
}
function showMap(name){
 const s=states[name],c=counts(name);
 let html=`<p>已完成 ${c.done} / ${c.n}　·　待复核 ${c.flagged} 条</p>
 <p>✓ 已完成　◐ 未填完　☆ 待复核　空白为未作答</p>`;
 const groups=name==='match'?['A','B','C']:[''];
 for(const g of groups){
  const buttons=tasks[name].items.map((j,i)=>{
   if(g&&g!==j.profile)return '';
   const a=s.labels[i],mark=a.flagged?'☆':complete(a)?'✓':hasWork(a)?'◐':'';
   return `<button data-jump="${i}" title="${j.key}" aria-label="${j.key} ${mark}" class="${a.flagged?'hold':complete(a)?'ok':hasWork(a)?'part':''} ${j.key===s.cursor?'current':''}">${i+1}${mark}</button>`;
  });
  if(g)html+=`<h3>档案 ${g}　${esc(profiles[g].direction)}</h3>`;
  html+='<div class="map">'+buttons.join('')+'</div>';
 }
 html+=`<div class="actions"><button id="firstGap" ${c.done===c.n?'disabled':''}>下一条未完成</button>
 <button id="firstFlag" ${c.flagged?'':'disabled'}>复核标记项</button><button id="finishFromMap" class="primary" ${c.done===c.n?'':'disabled'}>${s.status==='final'?'查看归档':'确认完成'}</button></div>`;
 dialog(titles[name]+' · 进度表',html);
 bind('[data-jump]',el=>start(name,+el.dataset.jump));
 on('firstGap',()=>start(name,s.labels.findIndex(a=>!complete(a))));
 on('firstFlag',()=>start(name,s.labels.findIndex(a=>a.flagged)));
 on('finishFromMap',()=>start(name));
}
const limits={degree:['大专','本科','硕士','博士','不限','不明确'],days:[...Array.from({length:13},(_,i)=>String(1+i/2)),'不明确']};
const qualifiers=['必须','优先','不明确'];
const answers=[[false,'没有'],[true,'有']];
function choices(title,key,options,r,extra=''){
 return `<fieldset id="group-${key}"><legend>${title}</legend><div class="choiceRow ${extra}">${options.map(([value,caption],i)=>
 `<label class="choice"><input type="radio" name="${key}" value="${esc(value)}" ${r[key]===value?'checked':''}>${key==='grade'?'<b>'+value+'</b>':''}${caption}</label>`).join('')}</div></fieldset>`;
}
function select(label,key,values,r){
 return `<label>${label}<select id="${key}"><option value="">未标注</option>${values.map(o=>`<option ${o===r[key]?'selected':''} value="${o}">${o}</option>`).join('')}</select></label>`;
}
function typeFields(r){
 return choices('用工性质','employment_type',['实习','全职','待核实'].map(k=>[k,k]),r)+
 choices('实习类别','internship_type',['日常','暑期','两者均明示','未注明'].map(k=>[k,k]),r,'season');
}
function quoteField(r){
 return `<div class="row"><label class="block">原文依据${practice?'（可试用）':isMatch()?'（可选）':''}</label><button id="removeQuote" class="plain" ${r.evidence_text?'':'hidden'}>清除</button></div>
 <div id="quote" class="evidence"></div>
 ${isMatch()||practice?'':`<label class="check" id="noQuote"><input type="checkbox" id="absent" ${r.no_evidence?'checked':''}>原文未明确说明用工性质</label>`}`;
}
function copyField(j,key){
 const text=j[key]||'';
 if(!text)return '<div class="mini">未提供</div>';
 const chunks=text.match(/[^。！？；\n]+[。！？；]?|[。！？；\n]/g)||[];
 return `<div class="copy" data-text="${key}">${chunks.map(s=>`<span>${esc(s)}</span>`).join('')}</div>`;
}
function show(i){
 idx=i;modal.close();
 const match=isMatch(), list=items(),j=list[i],r=rows()[i],p=practice?trialProfile:profiles[j.profile];
 if(!practice&&states[current].cursor!==j.key){
  states[current].cursor=j.key;
  if(connected)changed(current,true);
 }
 const prior=match?`<div class="profile"><strong>${practice?'练习档案':'档案 '+j.profile}　${esc(p.direction)}</strong>　${p.degree}　·　${p.city}　·　每周最多 ${p.days} 天<p>${esc(p.resume)}</p></div>`:'';
 app.innerHTML=`<div class="deck"><div class="row"><div class="flex"><button class="plain" id="backHome">← 首页</button><h1>${practice?'独立练习 · '+(match?'人岗评分':'岗位类型'):titles[current]}</h1>
 <span class="tag">${i+1} / ${list.length}</span></div>
 <div class="actions"><small id="count"></small>${practice?'<button id="stopTrial">退出练习</button>':'<button id="map">进度表</button><button id="flag" aria-pressed="false">☆ 稍后复核</button>'}</div></div>
 <progress id="progress" aria-label="本任务完成量" max="${list.length}"></progress></div>
 ${prior}
 <div class="reviewGrid"><section class="panel paper">
 <div class="sourceInfo"><div class="row"><span class="code">${j.key}　·　${practice?'虚构岗位，仅供练习':'岗位原文'}</span>
 <button id="capture" title="选择一段原文后点击">摘录选中文字</button></div>
 <h2 data-text="title">${esc(j.title)}</h2>
 <span class="mini" ${match?'data-text="location"':''}>${esc(j.location)}</span>${match?'　·　'+(j.end?'截止 <span class="mini" data-text="end">'+esc(j.end)+'</span>':'<span class="mini">未注明截止日</span>'):''}</div>
 <h3>岗位描述</h3>${copyField(j,'description')}
 <h3>任职要求</h3>${copyField(j,'requirements')}
 <p class="tip">${practice?'试着点选一句作为原文依据，再作答查看解析。练习不保存。':'点选标题或正文中的一句即可摘录。也可在同一段中划选，再点“摘录选中文字”。'}</p></section>
 <section class="panel form">
 <div class="row"><h2>${match?'值得优先申请吗？':'这份工作属于哪一类？'}</h2><button class="plain" id="localGuide">看标准</button></div>
 ${match?choices('相关性','grade',[[0,'不建议'],[1,'待核实'],[2,'优先']],r)+`<div class="two">${choices('明确硬冲突','conflict',answers,r)}${choices('未知条件','unknown',answers,r)}</div>`:typeFields(r)}
 ${quoteField(r)}
 ${practice?'<div class="feedback" id="feedback" hidden></div>':`
 <label class="block" id="reasonLabel" for="reason"></label>
 <textarea id="reason" rows="2" maxlength="1200" placeholder="${match?'结合档案写一句，哪些任务有依据或哪些条件不符？':'记录有歧义的语句或缺少的信息。'}">${esc(r.reason)}</textarea>
 ${match?'':`<details ${r.degree||r.days?'open':''}><summary>补充学历与每周天数（可选）</summary>
 <div class="flex">${select('学历门槛','degree',limits.degree,r)}${select('要求性质','degree_kind',qualifiers,r)}</div>
 <div class="flex">${select('每周天数','days',limits.days,r)}${select('要求性质','days_kind',qualifiers,r)}</div></details>`}`}
 <p id="issue" role="alert"></p>
 <div class="formbar"><button id="prev" ${i===0?'disabled':''}>上一条</button>
 ${practice?'':'<button class="plain" id="skip">先跳过</button>'}
 <button id="next" class="primary"></button></div>
 <small>${practice?'仅展示自拟练习题的参考判断。':'可按 Ctrl + Enter 继续。'+(match?'按 0、1、2 选分。':'未注明和不适用请分开判断。')}</small>
 </section></div>`;
 on('backHome',home);on('stopTrial',home);on('map',()=>showMap(current));on('localGuide',()=>help(match?'match':'type'));
 on('prev',()=>show(idx-1));on('next',advance);
 on('skip',()=>{r.flagged=true;mark(false);if(idx+1<list.length)show(idx+1);else showMap(current);});
 on('flag',()=>{r.flagged=!r.flagged;mark(false);});
 for(const el of app.querySelectorAll('input[type=radio]'))el.onchange=()=>{
  r[el.name]=el.name==='grade'?+el.value:['unknown','conflict'].includes(el.name)?el.value==='true':el.value;
  if(el.name==='employment_type'){
   r.internship_type=r.employment_type==='实习'?null:'不适用';
   for(const b of app.querySelectorAll('[name=internship_type]'))b.checked=false;
   if(r.employment_type!=='待核实')r.no_evidence=false;
  }
  if(practice)r.revealed=false;
  mark();
 };
 if(!practice){
  $('reason').oninput=e=>{r.reason=e.target.value;mark();};
  if(!match){
   $('absent').onchange=e=>{r.no_evidence=e.target.checked;if(r.no_evidence)r.evidence_text='';mark();};
   for(const select of app.querySelectorAll('select'))select.onchange=()=>{
    r[select.id]=select.value;
    if(limits[select.id]&&!requiresKind(select.value)){
     r[select.id+'_kind']='';$(select.id+'_kind').value='';
    }
    mark();
   };
  }
 }
 installQuotes(j,r);
 update();window.scrollTo(0,0);
}

function installQuotes(item,r){
 let picked='';
 const getQuote=()=>{
  const sel=window.getSelection();
  if(!sel?.rangeCount||sel.isCollapsed)return '';
  const node=sel.getRangeAt(0).commonAncestorContainer;
  const el=(node.nodeType===1?node:node.parentElement)?.closest('[data-text]');
  const s=sel.toString().trim();
  return el&&s&&item[el.dataset.text]?.includes(s)?s:'';
 };
 function set(value){
  r.evidence_text=value;
  if('no_evidence' in r)r.no_evidence=false;
  picked='';window.getSelection()?.removeAllRanges();mark();
 }
 for(const el of app.querySelectorAll('[data-text]')){
  el.onclick=e=>{
   const sel=window.getSelection();
   if(!sel.isCollapsed)return;
   const text=e.target.textContent.trim();
   if(text&&item[el.dataset.text].includes(text))set(text);
  };
 }
 $('capture').onpointerdown=()=>{picked=getQuote();};
 on('capture',()=>{const value=picked||getQuote();if(value)set(value);else notice('请先在同一段岗位原文里划选文字。');});
 on('removeQuote',()=>set(''));
}
function mark(date=true){
 if(!practice){
  if(date)rows()[idx][isMatch()?'date':'reviewed_at']=today();
  changed(current);
 }
 $('issue').textContent='';update();
}
function update(){
 const r=rows()[idx],match=isMatch();
 if(!match)$('group-internship_type').hidden=r.employment_type!=='实习';
 const q=r.evidence_text;
 $('quote').textContent=q||'点击岗位原文即可摘录';
 $('quote').classList.toggle('filled',!!q);
 $('removeQuote').hidden=!q;
 for(const el of app.querySelectorAll('.copy span,.sourceInfo [data-text]'))el.classList.toggle('quoted',!!q&&el.textContent.includes(q));
 if(practice){
  $('progress').value=trials.filter(a=>a.revealed).length;
  $('count').textContent='练习不计分';
  $('feedback').hidden=!r.revealed;
  $('next').textContent=!r.revealed?'查看参考解析':idx===items().length-1?'结束练习':'下一道练习　→';
  if(r.revealed){
   const ref=items()[idx].answer;
   const txt=match?ref.grade+' 分 · '+(ref.conflict?'有':'无')+'硬冲突 · '+(ref.unknown?'有':'无')+'未知条件':ref.employment_type+' · '+ref.internship_type;
   $('feedback').innerHTML='<strong>参考判断　'+esc(txt)+'</strong><p>'+esc(ref.why)+'</p>';
  }
 }else{
  const c=counts(current);
  $('progress').value=c.done;
  $('count').textContent='已完成 '+c.done+' / '+c.n+'　待复核 '+c.flagged;
  $('flag').textContent=r.flagged?'★ 取消标记':'☆ 稍后复核';
  $('flag').setAttribute('aria-pressed',String(r.flagged));
  if(!match){
   $('noQuote').hidden=r.employment_type!=='待核实';
   $('absent').checked=r.no_evidence;
   for(const k of ['degree','days'])$(k+'_kind').disabled=!requiresKind(r[k]);
  }
  $('reasonLabel').textContent=match?'判断理由 · 一句话即可':r.no_evidence?'请说明缺少哪些信息':'补充说明（可选）';
  $('next').textContent=r.flagged?'确认复核并继续':c.done===c.n?'确认完成':idx===items().length-1?'查看进度':'下一条　→';
 }
 status();
}
function advance(){
 const r=rows()[idx];
 const error=issue(r,!!practice);
 if(error){$('issue').textContent=error;return;}
 if(practice){
  if(!r.revealed){r.revealed=true;update();$('feedback').scrollIntoView({block:'nearest'});return;}
  if(idx+1<items().length)return show(idx+1);
  const task=isMatch()?'match':'dev';
  dialog('练习完成',`<p>练习答案不会保存，也不会混入正式评价。接下来可做${task==='match'?'第一份学生档案的 10 条':'15 条岗位类型开发样本'}。</p>
  <div class="actions"><button id="endTrial">返回首页</button><button id="begin" class="primary">进入${titles[task]}</button></div>`);
  on('endTrial',home);on('begin',()=>start(task));return;
 }
 if(r.flagged){r.flagged=false;mark();}
 flush();
 if(rows().every(complete))return summary();
 if(idx+1===items().length)return showMap(current);
 if(isMatch()&&(idx+1)%10===0){
  const finished=rows().slice(idx-9,idx+1).filter(complete).length;
  dialog('档案 '+items()[idx].profile+'　·　已完成 '+finished+' / 10 条',`<p>${connected?'等页面显示已保存后，可随时休息。':'离开前请先下载进度。'}下一份档案有不同的经历与出勤上限。</p>
  <div class="actions"><button id="rest">回首页</button><button id="checkpoint">下载进度</button><button class="primary" id="resume">继续下一份</button></div>`);
  on('rest',home);on('checkpoint',()=>exportFile(current));on('resume',()=>show(idx+1));return;
 }
 show(idx+1);
}
function summary(){
 const s=states[current], n=s.labels.length;
 dialog('确认完成 · '+titles[current],`<p>已核对 ${n} 条，所有必填项和复核标记均已处理。请确认这些判断都来自本人独立阅读。</p>
 <p>${connected?'确认后在项目内另存一份答案，后续修改不会覆盖已归档版本。':'确认后将下载完整答案，请妥善保存。'}这里不展示模型排名或成绩。</p>
 <div class="actions"><button id="recheck">返回检查</button><button class="primary" id="seal">确认并保存答案</button></div>`);
 on('recheck',()=>showMap(current));
 on('seal',()=>{
  modal.close();s.status='final';changed(current,true);
  if(!connected)exportFile(current);
  finished();
 });
}
function finished(){
 const name=current;modal.close();
 app.innerHTML=`<section class="panel done"><span class="tag">${titles[name]}</span><h1>已确认 ${counts(name).n} 条判断</h1>
 <p id="receipt"></p><p>独立评价到此结束。后续统计使用确认后的答案。若需要纠正，可重新打开任务并另存一个版本。</p>
 <div class="actions"><button id="returnHome" class="primary">返回任务首页</button><button id="download">下载答案</button><button class="plain" id="revise">重新核对</button></div></section>`;
 const receipt=()=>{
  if(!$('receipt')||current!==name)return;
  $('receipt').textContent=!connected?'请检查下载的答案文件，关闭后可通过备份与恢复载入。':error?'本机保存失败，请先下载答案。':dirty.has(name)?'正在保存，请勿关闭页面…':'已保存到 Dataset/labels/review-v1/'+(snapshots[name]||'');
  if(dirty.has(name)&&connected&&!error)setTimeout(receipt,200);
 };
 receipt();
 on('returnHome',home);on('download',()=>exportFile(name));
 on('revise',()=>{
  if(dirty.has(name)&&connected)return notice('请先等待归档完成或下载备份。');
  if(!confirm('重新打开后可修改作答。请在纠正后再次确认完成。'))return;
  states[name].status='draft';changed(name,true);show(0);
 });
 window.scrollTo(0,0);
}
on('home',home);
on('help',()=>{if(ready)help(!current&&!practice?'match':isMatch()?'match':'type');});
on('backup',()=>{if(ready)backups();});
document.addEventListener('keydown',e=>{
 if(!ready||modal.open||!$('next')||e.isComposing||e.repeat)return;
 if(e.ctrlKey&&e.key==='Enter'){e.preventDefault();advance();return;}
 if(e.ctrlKey||e.altKey||e.metaKey||['TEXTAREA','SELECT'].includes(e.target.tagName))return;
 if(/^[012]$/.test(e.key)&&isMatch()){e.preventDefault();app.querySelector('[name=grade][value="'+e.key+'"]').click();}
});
async function boot(){
 $('date').textContent=data.as_of;status();
 if(connected){
  const all=await api();
  for(const [name,record] of Object.entries(all)){
   if(record.response)states[name]=normalizeState(record.response,name);
   revisions[name]=record.revision;
   if(record.response?.status==='final')snapshots[name]=name+'-final-'+record.revision.slice(0,12)+'.json';
  }
 }
 ready=true;home();
}
boot().catch(e=>{error=e.message;status();app.textContent='读取进度未成功，原有作答不会被覆盖。请核对服务或备份。';});
