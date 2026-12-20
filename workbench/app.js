
'use strict';
const $=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const main=$('app'), modal=$('modal');
const demo=!!window.ZeGangDemo;
const steps=['求职需求','挑选岗位','补充经历','核对导出'];
let catalog, toastTimer, epoch=0;
function initial(){
  return {step:0,resume:'',label:'',intent:'',parsed:'',prefs:{direction:'',city:'',degree:'',days:0,months:0,year:0,mode:'smart',source:'all'},
    imports:[],seq:0,rank:null,selected:[],page:0,questions:[],answers:[],pending:[],index:0,versions:[],tab:0};
}
let s=initial();
function note(t) {
  clearTimeout(toastTimer); $('notice').textContent=t; $('notice').hidden=false;
  toastTimer=setTimeout(()=>$('notice').hidden=true,4550);
}
async function api(path,body,ext=''){
  if(demo)return window.ZeGangDemo(path,body,ext);
  const resp=await fetch('/api/'+path,body===undefined?{}:{
    method:'POST',headers:{'X-Jobdesk':'local','Content-Type':ext?'application/octet-stream':'application/json','X-Format':ext},
    body:ext?body:JSON.stringify(body)
  }).catch(()=>{throw Error('本机服务没有响应，请确认工作台命令窗口仍在运行。');});
  if (!resp.ok) throw Error((await resp.json().catch(()=>({}))).error||'请求没有完成，请重试。');
  return path==='export' ? resp.blob() : resp.json();
}
function act(id,fn){$(id)?.addEventListener('click',fn);}
function bind(selector,fn){document.querySelectorAll(selector).forEach(el=>el.onclick=()=>fn(el));}
function options(values,current){
  return values.map(([k,v])=>`<option value="${esc(k)}" ${k===current?'selected':''}>${esc(v)}</option>`).join('');
}
function goto(n,scroll=true) {
  if(!catalog) return;
  s.step=n;
  highlight(n===3?'files':'jobs');
  main.className=n===0?'home':'';
  $('steps').hidden=n===0;
  $('steps').innerHTML=steps.map((t,k)=>`<button data-goto="${k}" ${k>=n?'disabled':''} ${k===n?'aria-current="step"':''}><b>${k<n?'✓':k+1}</b>${t}</button>`).join('');
  bind('[data-goto]',el=>goto(+el.dataset.goto));
  [profile,results,interview,review][n]();
  if(scroll) window.scrollTo(0,0);
}
function dialog(title,content){
  modal.scrollTop=0;
  modal.innerHTML=`<div class="row"><h2 id="dialogTitle">${title}</h2><button class="close" aria-label="关闭">×</button></div>${content}`;
  modal.querySelector('.close').onclick=()=>modal.close();
  if(!modal.open) modal.showModal();
}
function discard(){
  if ((s.versions.length||s.answers.some(Boolean)||s.pending.some(Boolean)) && !confirm('这会重置当前的问答和岗位版本，继续吗？')) return false;
  s.questions=[]; s.answers=[]; s.pending=[]; s.versions=[]; s.index=s.tab=0;
  return true;
}
act('reset',()=>{
  if (confirm('清空本次简历、岗位和回答？收藏、投递记录和已下载的文件会保留。')){
    epoch++; $('steps').inert=main.inert=false; modal.close(); modal.replaceChildren(); s=initial();if(catalog.market)s.prefs.source='market'; goto(0); note('本次内容已清空。');
  }
});
const icon=`<svg aria-hidden="true" width="70" height="70" viewBox="0 0 74 74" fill="none">
<circle cx="37" cy="37" r="35" fill="#deefe5"/><rect x="13" y="19" width="32" height="40" rx="5" transform="rotate(-13 13 19)" fill="#eac074" stroke="#153c35" stroke-width="1.6"/>
<rect x="25" y="12" width="34" height="46" rx="4" transform="rotate(8 25 12)" fill="white" stroke="#153c35" stroke-width="1.8"/>
<path d="M32 25l17 2m-18 5 17 2m-18 5 9 1" stroke="#153c35" stroke-width="2" stroke-linecap="round"/>
<circle cx="53" cy="52" r="12" fill="#0a6954"/><path d="M53 58V46m-5 5 5-5 5 5" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
function highlight(key){
  document.querySelectorAll('#sections button').forEach(el=>el.id===key+'Home'?el.setAttribute('aria-current','page'):el.removeAttribute('aria-current'));
}
modal.addEventListener('close',()=>{if(!modal.open){highlight(s.step===3?'files':'jobs');modal.replaceChildren();}});
function original(){
  modal.close();goto(0,false);
  if(!s.resume)$('resumeToggle').click();
  $('cvPart').scrollIntoView({block:'center'});
}
function pickJobs(){
  modal.close();
  if(s.rank&&s.resume===s.lastResume&&s.filters===JSON.stringify(s.prefs)&&s.intent===s.parsed)goto(1);
  else{goto(0);$('intent').focus();}
}
function files(){
  highlight('files');
  const versions=s.versions.map((v,i)=>`<button class="slot" data-file="${i}"><b>${esc(v.job.title)}</b><small>${esc(v.job.company)} · ${v.confirmed?'已核对':'待核对'} · ${v.facts.filter(f=>f.enabled).length} 条补充</small></button>`);
  dialog('我的简历',`<p>通用简历和每个岗位的版本分别编辑。刷新前请下载需要保留的版本。</p>
    <h3>通用简历</h3><button class="slot" id="openOrigin"><b>${s.resume?'查看或修改原文':'＋ 粘贴经历或选择文件'}</b><small>${s.resume?esc(clip(s.resume.trim().replace(/\s+/g,' '),50)):'可导入文字版 PDF、Word（.docx）或 TXT，也可以直接写一段项目经历。'}</small></button>
    <button id="fileDiagnosis" class="link">查看简历诊断与求职方向</button><h3>岗位定制稿 · ${versions.length}</h3>${versions.join('')||'<p>选好岗位后，补充一次经历，逐份确认。</p><button class="primary" id="startVersion">去挑选岗位</button>'}
    ${s.selected.length?`<h3>对照岗位要求</h3>${s.selected.map(j=>`<details><summary>${esc(j.title)}</summary><p>经历提到　${esc(j.matched.join('、')||'暂未找到')}</p><p>需本人核实　${esc(j.missing.slice(0,5).join('、')||'暂无')}</p><small>按上次检索的通用简历比对。没有提及不代表不会。</small></details>`).join('')}`:''}`);
  act('fileDiagnosis',diagnosis);act('openOrigin',original);act('startVersion',pickJobs);
  bind('[data-file]',el=>{modal.close();s.tab=+el.dataset.file;goto(3);});
}
function mine(){
  highlight('mine');
  dialog('我的求职进度',`${catalog.market?`
    <button class="slot" id="myShelf"><b>收藏与投递 · ${tracked.size} 个岗位</b><small>${[...tracked.values()].filter(due).length} 个待跟进 · ${disk?'仅保存在此浏览器':'只保留在当前页面'}</small></button>
    <button class="slot" id="handoff"><b>换设备继续</b><small>用加密文件带走进度或恢复求职草稿</small></button>`:''}
    <p>简历与回答只在当前页面使用。关闭前请先导出。</p>
    <button class="slot" id="goPicks"><b>已选岗位 · ${s.selected.length} / 3</b><small>${esc(s.selected.map(j=>j.title).join('、')||'搜索后可以跨页挑选')}</small></button>
    <button class="slot" id="goFiles"><b>岗位简历 · ${s.versions.filter(x=>x.confirmed).length} / ${s.versions.length} 已核对</b><small>核对回答，按岗下载</small></button>
    <button class="slot" id="goDiagnosis"><b>简历诊断</b><small>查看项目证据、方向建议和待补内容</small></button>
    <div class="bar"><button id="myImports">导入岗位 · ${s.imports.length}</button><button id="clearPage" class="link">清空本次</button></div>`);
  act('myShelf',()=>showShelf());act('handoff',handoff);act('goPicks',pickJobs);act('goFiles',files);act('goDiagnosis',diagnosis);act('myImports',()=>importedDialog());act('clearPage',()=>$('reset').click());
}
act('jobsHome',()=>{if(catalog)goto(0);});
act('filesHome',()=>{if(catalog)files();});
act('diagnoseHome',()=>{if(catalog)diagnosis();});
act('mineHome',()=>{if(catalog)mine();});
const resumeMimes={pdf:'application/pdf',docx:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',txt:'text/plain'};
const resumeTypes=Object.entries(resumeMimes).map(([ext,type])=>'.'+ext+','+type).join(',');
const resumeFormats='文字版 PDF、Word（.docx）、TXT';
function resumeInput(id){
  return `<input type="file" id="${id}" accept="${resumeTypes}" hidden>
    <div id="${id}Status" class="fileStatus" role="status" aria-live="polite" hidden></div>`;
}
function bindResumeInput(id,buttons,apply){
  const input=$(id),status=$(id+'Status');
  let seq=0;
  function report(message,error=false){
    status.textContent=message;
    status.hidden=!message;
    status.classList.toggle('warn',error);
  }
  async function load(file){
    if(!file)return;
    input.value='';
    // Some mobile document providers expose a MIME type without a suffix.
    const ext=file.name.includes('.')?file.name.split('.').pop().toLowerCase():
      Object.keys(resumeMimes).find(key=>resumeMimes[key]===file.type);
    const request=++seq;
    const active=()=>input.isConnected&&request===seq;
    for(const button of buttons)button.disabled=true;
    try{
      if(ext==='doc')return report('旧版 .doc 请用 Word 或 WPS 另存为 .docx 或文字版 PDF。',true);
      if(!['txt','docx','pdf'].includes(ext)||!file.size||file.size>8388608)
        return report('请选择非空的'+resumeFormats+' 文件，大小不超过 8 MB。',true);
      report('正在本地读取 '+ext.toUpperCase()+'…');
      const {text,pages,warning}=await api('resume',file,ext);
      if(!active())return;
      const label=[ext.toUpperCase(),pages&&pages+' 页',text.length+' 字'].filter(Boolean).join(' · ');
      if(!apply(text,label))return report('');
      report(warning||'',!!warning);
    }catch(e){if(active())report(e.message,true);}
    finally{if(active())for(const button of buttons)button.disabled=false;}
  }
  input.onchange=()=>load(input.files[0]);
  return load;
}
function profile() {
  const p=s.prefs,market=catalog.market,available=datedPool(market);
  const count=available.length,companies=new Set(available.map(x=>x.job.company)).size;
  const areas=[...new Set(available.map(x=>x.job.category))].filter(x=>x!=='综合支持');
  main.innerHTML=`<div class="mast">
    <div class="mastCopy"><div class="edition"><i></i>${market?.exampleOnly?'课堂演示 · '+count+' 个虚构岗位':market?'深圳 · '+companies+' 家企业 · '+count+' 个实习岗位':demo?'样例版 · '+catalog.groups+' 个虚构岗位':'研究版 · '+catalog.groups.toLocaleString()+' 组岗位'}</div>
    <h1>找到适合你的<span>实习</span></h1>
    <p>输入想做的工作，或者用项目经历看看适合哪个方向。</p></div>
    <img src="/bay.svg" alt="" class="bay"></div>
    <section class="profile"><div class="intentBox">
    <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
    <textarea id="intent" rows="1" aria-label="一句话求职需求" maxlength="400" placeholder="比如，深圳嵌入式实习，本科，每周能去三天">${esc(s.intent)}</textarea>
    <button id="find" class="primary">找实习</button></div>
    <div class="suggestions"><span>试试</span>${['嵌入式','计算机视觉','机器人','数据分析','产品运营'].map((k,i)=>`<button class="choice" ${!i?'id="tryIntent"':''} data-fill="${k}">${k}</button>`).join('')}</div>
    <details class="fine" id="fine" ${p.direction||p.year||p.degree||p.city||p.days||p.months?'open':''}><summary>细化条件 <span>城市、学历、届别、出勤、时长</span></summary>
    <div class="row"><small id="hints" role="status">可直接修改。识别出的内容只用于筛选。</small><button id="parseIntent" class="link">重新识别</button></div>
    <div class="formrow"><label>方向<input id="direction" maxlength="120" placeholder="如 视觉算法、机器人感知" value="${esc(p.direction)}"></label>
    <label>城市<input id="city" maxlength="80" placeholder="如 深圳、广州" value="${esc(p.city)}"></label></div>
    <div class="eligibilityForm"><label>学历<select id="degree">${options([['','暂不填'],...['大专','本科','硕士','博士'].map(t=>[t,t])],p.degree)}</select></label>
    <label>毕业届别<input id="year" inputmode="numeric" maxlength="4" placeholder="如 2027" value="${esc(p.year||'')}"></label>
    <label>每周最多到岗<select id="days">${options([[0,'暂不填'],...[1,2,3,4,5,6,7].map(k=>[k,k+' 天'])],p.days)}</select></label>
    <label ${market?'':'hidden'}>可实习时长<select id="months">${options([[0,'暂不填'],...Array.from({length:12},(_,i)=>[i+1,i+1+' 个月'])],p.months||0)}</select></label></div>
    </details>
    <div class="switches"><button id="resumeToggle" aria-expanded="${!!s.resume}"><b>＋</b> ${s.resume?'查看已添加的经历':'添加简历或项目经历'}</button>
    <button id="example" class="link">试用虚构简历</button></div>
    <div id="cvPart" ${s.resume?'':'hidden'}>
    ${resumeInput('cvfile')}
    <div id="drop" class="drop" ${s.resume?'hidden':''}>
    <button id="browse">${icon}<strong>选择简历文件<span class="dragHint">，或拖到这里</span></strong><small>${resumeFormats} <span class="fileLimit">· 最大 8 MB</span></small></button>
    <button id="paste" class="link">直接粘贴文字</button></div>
    <div id="editor" ${s.resume?'':'hidden'}><div class="row"><small id="filename">${esc(s.label||'直接编辑')}</small><button class="link" id="replace">更换文件</button></div>
    <textarea id="cv" aria-label="简历正文" rows="6" maxlength="40000" spellcheck="false" placeholder="粘贴教育、项目、个人分工、技能等，不必填写联系方式。">${esc(s.resume)}</textarea>
    <small>请核对姓名、联系方式、分段和项目归属。导出会重新排版。</small></div>
    </div>
    <div class="homeBottom"><button id="inlineDiag" class="link" ${s.resume?'':'hidden'}>诊断这份简历</button><small>${demo?'无需注册 · 输入内容仅在此页处理':catalog.market?'本机计算 · 简历不外传':'本机处理 · '+esc(catalog.date)+' 观测，非实时在招'}</small><button id="applyPrefs" class="primary" ${p.direction||s.resume?'':'hidden'}>查看推荐岗位</button></div></section>
    ${market&&tracked.size?`<button class="slot quickShelf" id="quickShelf"><b>收藏与投递 · ${tracked.size} 个岗位</b><small>${[...tracked.values()].filter(due).length} 个待跟进　查看进度 →</small></button>`:''}
    <div class="duo"><button class="feature" id="openDiagnosis"><span>简历诊断</span><b>我的求职方向</b><small>逐项看项目证据</small></button>
    <button class="feature" id="browseAll"><span>岗位库</span><b>${market?'浏览 '+count+' 个岗位':'浏览内置岗位'}</b><small>${market?.exampleOnly?'自编样例 · 不可投递':market?esc(market.as_of)+' 更新':demo?'自编样例 · 仅供演示':'历史快照 · 投递前请核实'}</small></button></div>
    ${market?`<div class="areaList">${areas.map(t=>`<button data-area="${esc(t)}">${esc(t)} <b>${available.filter(x=>x.job.category===t).length}</b></button>`).join('')}</div>`:''}
    <footer><span id="offlineHint">${document.documentElement.dataset.offlineReady==='yes'?(navigator.onLine?'本浏览器已缓存岗位页，可离线再打开。':'正在离线使用，核对原岗需要联网。'):''}</span>${market?.exampleOnly?'仅供课堂演示，企业和岗位均为虚构。':market?(count?'企业招聘页抽样收录。核验日与发布日期分开，申请前请核实原站。':'本期快照已超过核验期限，请更新岗位库。'):demo?'独立课程演示 · 所有内置单位和岗位均为虚构，不能投递。':'请到原站核实招聘状态。'} 刷新会清除简历和回答。${market?'主动收藏和投递记录保存在本浏览器。':''}</footer>`;
  act('quickShelf',()=>showShelf());act('inlineDiag',diagnosis);act('openDiagnosis',diagnosis);act('browseAll',()=>browseArea(''));
  bind('[data-area]',el=>browseArea(el.dataset.area));
  act('resumeToggle',()=>{cvOpen($('cvPart').hidden);});

  function cvOpen(open){$('cvPart').hidden=!open;$('resumeToggle').setAttribute('aria-expanded',String(open));if(open)$('applyPrefs').hidden=false;}
  $('fine').ontoggle=()=>{$('applyPrefs').hidden=!$('fine').open&&$('cvPart').hidden;};
  function show(focus=true){
    cvOpen(true);$('inlineDiag').hidden=false;$('drop').hidden=true; $('editor').hidden=false;
    if(focus)$('cv').focus();
  }
  function fill(txt,label){
    if(s.resume.trim() && !confirm('用新内容替换当前简历？'))return false;
    $('cv').value=s.resume=txt;
    delete p.experience_lines;
    $('filename').textContent=s.label=label;
    show(false); return true;
  }
  act('browse',()=>$('cvfile').click());act('replace',()=>$('cvfile').click());act('paste',show);
  act('example',()=>{if(fill(catalog.example,'虚构样例 · 可自由编辑')){
    $('direction').value=p.direction='视觉算法、机器人感知'; $('city').value=p.city='深圳';
    $('intent').value=s.intent=s.parsed='';$('fine').open=true;
  }});
  $('intent').oninput=e=>{s.intent=e.target.value;};
  async function suggest(auto=false){
    if(!s.intent.trim()){ $('intent').focus();return note('先写下求职意向，或直接填下方条件。'); }
    const token=++epoch;
    $('steps').inert=main.inert=true;
    try{
      const fields=await api('intent',{text:s.intent});
      if(token!==epoch)return;
      s.parsed=s.intent;
      if(!fields.direction&&!Object.keys(fields).length&&s.intent.trim().length<=120)fields.direction=s.intent.trim();
      if(!auto)$('fine').open=true;
      const duration=s.intent.normalize("NFKC").match(/(?:可|能|连续|稳定|实习|到岗|做|为期)\s*(1[012]|[1-9一二两三四五六七八九十])\s*个?月/);
      if(catalog.market&&duration)fields.months=+duration[1]||' 一二三四五六七八九十'.indexOf(duration[1].replace('两','二'));
      const names={months:'时长',direction:'方向',city:'城市',degree:'学历',year:'届别',days:'出勤'};
      const found=Object.keys(fields);
      for(const [key,value] of Object.entries(fields))$(key).value=p[key]=value;
      $('hints').textContent=found.length?'已识别'+found.map(k=>names[k]).join('、')+'。其余条件保持原值，请核对后查看岗位。':'没识别到常用条件，请直接在下方填写。';
      $('hints').className=found.length?'ok':'warn';
      return true;
    }catch(e){note(e.message);}finally{if(token===epoch)$('steps').inert=main.inert=false;}
  }
  bind('[data-fill]',e=>{
    if(catalog.market)p.source='market';
    $('intent').value=s.intent=e.dataset.fill;$('direction').value=p.direction=e.dataset.fill;
    s.parsed=s.intent;$('find').click();
  });
  act('parseIntent',()=>suggest());
  act('applyPrefs',()=>$('find').click());
  $('intent').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing&&!e.shiftKey){e.preventDefault();$('find').click();}};
  $('cv').oninput=e=>{s.resume=e.target.value;$('inlineDiag').hidden=!s.resume.trim();delete p.experience_lines;};
  for(const k of ['city','direction','degree','months','days','year']) $(k).oninput=e=>p[k]=['year','days','months'].includes(k)?+e.target.value:e.target.value;
  const load=bindResumeInput('cvfile',['find','applyPrefs','inlineDiag','example','replace','browse'].map($),fill);
  $('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('hover');};
  $('drop').ondragleave=()=>$('drop').classList.remove('hover');
  $('drop').ondrop=e=>{e.preventDefault();$('drop').classList.remove('hover');load(e.dataTransfer.files[0]);};
  act('find',async()=>{
    p.area='';
    if(s.intent.trim()&&s.parsed!==s.intent&&!await suggest(true))return;
    if($('year').value&&!/^20\d{2}$/.test($('year').value)){ $('year').focus();return note('请填四位毕业年份，例如 2027。'); }
    if(!(p.source==='import'&&s.imports.length)&&![s.resume.trim(),p.direction.trim(),p.city.trim(),p.degree,p.days,p.year,p.months].some(Boolean)){
      if(catalog.market)return browseArea('');
      $('intent').focus();return note('写一个方向或点一下示例，简历可以稍后加。');
    }
    if(s.lastResume===s.resume && s.filters===JSON.stringify(s.prefs) && s.rank)return goto(1);
    if(!discard())return;
    search({},null,true);
  });
}
async function searchJobs(body){
  // Native market retrieval uses a TF-IDF component. Do not let a negation,
  // wish list or team attribution leak back in through that component.
  const market=body.preferences.source==='market'&&(!body.preferences.strategy||body.preferences.strategy==='default');
  // On the static site the initial pass only needs the filters. Compute the
  // evidence once for the whole batch, including any scoped follow-up facts.
  const query=market?{...body,resume:demo?'':usableLines(body.resume).filter(actionLine).join('\n'),
    preferences:{...body.preferences,facts:[]}}:body;
  return evidenceRank(await api('search',query),body,catalog.market);
}
async function search(changes={},incoming=null,refreshPicks=false) {
  const token=++epoch;
  const p={...s.prefs,...changes};
  $('steps').inert=main.inert=true;
  try{
    const res=await searchJobs({resume:s.resume,preferences:p,imported:incoming?.jobs??s.imports});
    if(token!==epoch)return;
    if(p.area&&p.source==='market'){
      res.jobs=res.jobs.filter(j=>j.category===p.area);
      res.total=res.jobs.length;res.conflicts=res.jobs.filter(j=>j.conditions.status==='条件冲突').length;
    }
    if(incoming){
      s.imports=incoming.jobs; s.seq=incoming.seq;
      s.selected=s.selected.filter(j=>j.source!=='import');
    }
    if(!refreshPicks&&'withHistory' in changes)s.selected=s.selected.map(j=>res.jobs.find(x=>x.id===j.id)||j);
    if(refreshPicks){
      const before=s.selected.length;
      s.selected=s.selected.map(j=>res.jobs.find(x=>x.id===j.id)).filter(Boolean);
      if(before>s.selected.length)note('有已选岗位不在当前结果范围，请重新核对选择。');
    }
    s.prefs=p;s.rank=res;s.lastResume=s.resume;s.filters=JSON.stringify(p);s.page=0;goto(1);
  }catch(e){note(e.message);}
  finally{if(token===epoch)$('steps').inert=main.inert=false;}
}

function importedDialog(){
  dialog('批量导入自己的岗位',`<p>可选功能。选择岗位夹文件，或一次粘贴多个岗位。各岗位以独立一行 --- 分隔。</p>
    <textarea rows="7" id="inputJobs" maxlength="1800000" aria-label="岗位内容" placeholder="视觉算法实习生 | 示例公司 | 深圳&#10;负责图像处理、模型训练与测试，要求熟悉 Python。&#10;---&#10;机器人感知实习生 | 另一家公司 | 广州&#10;在下一行粘贴完整职责与要求"></textarea>
    <input type="file" hidden id="inputFile" accept=".json,.txt">
    <div class="row"><button id="fromFile">选择岗位夹 JSON</button><button class="primary" id="parse">预览岗位</button></div>
    <p class="error" id="importError" role="alert"></p>
    <div id="stash"></div>`);
  function stash(){
    $('stash').innerHTML=s.imports.length?`<h3>已导入 ${s.imports.length} 条</h3>`+s.imports.map(j=>`<div class="row saved"><span>${esc(j.company)}　${esc(j.title)} ${incomplete(j)?' · 待补':''}</span><button class="link" data-edit="${j.id}">编辑</button><button class="link" data-remove="${j.id}">移除</button></div>`).join(''):'';
    bind('[data-edit]',el=>editJob(el.dataset.edit));
    bind('[data-remove]',el=>{
      if (!discard()) return;
      const remaining=s.imports.filter(j=>j.id!==el.dataset.remove);
      refreshImports(remaining.length?s.prefs.source:catalog.market?'market':'campus',remaining);
    });
  }
  stash();
  act('fromFile',()=>$('inputFile').click());
  $('inputFile').onchange=async e=>{
    const file=e.target.files[0]; if(!file)return;
    if(file.size>6000000){$('importError').textContent='文件超过 6 MB，请分批导出。';return;}
    const box=$('inputJobs');
    try {box.value=await file.text();}catch{$('importError').textContent='无法读取，请改为粘贴。';}
  };
  act('parse',()=>{
    try{
      const incoming=decodeJobs($('inputJobs').value);
      const merged=mergeJobs(s.imports,incoming,s.seq);
      dialog('确认这批岗位',`<p>新增 ${merged.added} 条，补全 ${merged.updated} 条，重复 ${merged.duplicates} 条。正文不足 15 字的请补全后再定制。</p>`+
        incoming.map(j=>`<details><summary>${esc(j.company)}　${esc(j.title)}　${incomplete(j)?'待补正文':''}</summary><p>${esc(j.location)}</p><div class="full">${esc(bodyOf(j))}</div></details>`).join('')+
        `<div class="bar"><button id="backImport">返回</button><button class="primary" id="confirmImport">加入并查看</button></div>`);
      act('backImport',()=>{importedDialog();$('inputJobs').value=JSON.stringify({schema:'jobdesk.jobs.v1',jobs:incoming});});
      act('confirmImport',()=>{
        if(!merged.added && !merged.updated){modal.close();search({source:'import',mode:'smart'});return;}
        if(!discard())return;
        refreshImports('import',merged.jobs,merged.seq);
      });
    }catch(e){$('importError').textContent=e.message;}
  });
}
function refreshImports(source,jobs,seq=s.seq){
  modal.close();
  search({source,mode:'smart'},{jobs,seq});
}
function editJob(id){
  const j=s.imports.find(x=>x.id===id);
  if(!j)return;
  dialog('核对岗位内容',`
    <label>岗位名称<input id="editTitle" value="${esc(j.title)}" maxlength="200"></label>
    <div class="formrow"><label>单位<input id="editCo" value="${esc(j.company)}" maxlength="200"></label><label>城市<input id="editLoc" value="${esc(j.location)}" maxlength="200"></label></div>
    <label>工作职责<textarea rows="4" id="editRole" maxlength="12000">${esc(j.description)}</textarea></label>
    <label>任职要求<textarea rows="4" id="editReq" maxlength="12000">${esc(j.requirements)}</textarea></label>
    <div class="row"><small>调整后需重选导入的岗位。</small><button class="primary" id="saveJD">保存并重排</button></div>`);
  act('saveJD',()=>{
    if(!$('editTitle').value.trim()){ $('editTitle').focus(); return; }
    if(!discard())return;
    const edited=Object.assign({},j,{title:$('editTitle').value.trim(),company:$('editCo').value.trim(),location:$('editLoc').value.trim(),
      requirements:$('editReq').value.trim(),description:$('editRole').value.trim()});
    refreshImports('import',s.imports.map(x=>x.id===id?edited:x));
  });
}
function conditionBar(j){
  const c=j.conditions;
  if(!c)return '';
  const labels=c.items.map(t=>[t.field==='days'?'每周':'',t.summary,t.kind==='要求'?'':t.kind].join(''));
  const caution=['条件冲突','已过期'].includes(c.status);
  return `<div class="conditionBar"><b class="${caution?'blocked':c.status==='待核实'?'uncertain':''}">${esc(c.status)}</b>
    <span>${c.role==='待核实'?'类型待核实':esc(c.role)}</span>
    ${[...new Set(labels)].slice(0,5).map(t=>`<span>${esc(t)}</span>`).join('')}</div>`;
}
function scoreDetails(j){
  if(!j.breakdown||!s.resume.trim())return '';
  const p=j.breakdown;
  const parts=[['方向与条件',p.base],['个人行动',p.action],['仅提及',p.list]];
  if(!demo)parts[0][0]='条件与文本';
  if(s.prefs.withHistory)parts.push(['历史 S4',p.history]);
  return `<div class="scoreExplain"><h3>本次排序依据 · ${j.score.toFixed(2)} 分</h3>
    <p>${parts.map(([k,x])=>k+' '+x.toFixed(2)).join('　')}</p>
    ${j.proof.map(e=>`<div><b>${esc(e.term)}</b>　${esc(e.need)} · ${esc(e.kind)} · ${e.frequency} 家企业提到</div>`).join('')}
    <small>企业数按本批有效岗位去重。行动按岗位要求和技能在样本中的出现频率加权。只列名称合计最多 2 分，明确冲突单独排在后面。分数仅用于排序。</small></div>`;
}
function sourceDetails(j){
  const href=safeURL(j.url);
  const info=j.conditions,unseen=j.unseen||j.missing;
  return `<details><summary>查看条件、简历依据和来源</summary>
    ${info?`<h3>${!j.exampleOnly&&j.source==='market'?'提取的条件 · 请以原站为准':'资格条件'}</h3>${info.items.map(t=>`<div class="requirement"><strong>${esc(t.label)} · ${esc(t.summary)}</strong> <small>${esc(t.kind)}　${esc(t.source)}</small><blockquote>${esc(t.quote)}</blockquote></div>`).join('')}
      ${info.unknown.length?`<p>尚无明确门槛　${esc(info.unknown.join('、'))}。请向招聘方核实。</p>`:''}
      ${info.role_quote?`<h3>岗位类型 · ${esc(info.role)}</h3><blockquote>${esc(info.role_quote)}</blockquote>`:''}`:''}
    ${scoreDetails(j)}
    ${j.declined?.length?`<p class="warn">原文有否定表述　${esc(j.declined.join('、'))}。暂不计分或追问，请核对上下文。</p>`:''}
    ${j.evidence.length?`<h3>简历中的相关原句</h3>${j.evidence.map(t=>`<blockquote>${esc(t)}</blockquote>`).join('')}`:''}
    ${unseen.length?`<p>${s.resume.trim()?'简历暂未提及':'岗位提到'}　${esc(unseen.slice(0,8).join('、'))}。请结合原文区分必需项和加分项。</p>`:''}
    ${j.requirements?`<h3>${j.source==='market'?'条件摘要':'任职要求'}</h3><div class="full">${esc(j.requirements)}</div>`:''}
    ${j.description?`<h3>${j.source==='market'?'来源提取的任务与技能线索':'工作职责'}</h3><div class="full">${esc(j.source==='market'&&j.detail?j.description.replace(/^列表提到/,'详情提到'):j.description)}</div>`:''}
    <p>${j.exampleOnly?'课堂自编岗位':j.source==='market'?'企业招聘'+(j.detail?'详情':'列表')+' · '+esc(j.seen)+' 核验':j.source==='campus'?'Job Radar · '+esc(j.seen)+' 观测':j.source==='demo'?'自编体验岗位 · 不可投递':'本次自行导入'}　${j.end?'截止 '+esc(j.end):'截止时间待确认'}
      ${href?`<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">查看原网页</a>`:''}</p>
    ${j.source==='import'&&s.step===1?`<button data-edit="${j.id}">编辑岗位</button>`:''}</details>`;
}
const strategies={text:'只看文字',shared:'加入条件',rule:'工作台策略',keyword:'关键词',campus:'校园 TF-IDF',blend:'等权名次'};
const featureNames={intent_title:'意向 × 标题',exp_title:'经历 × 标题',intent_body96:'意向 × 职责',exp_body96:'经历 × 职责',
  city_match:'城市交集',degree_gap:'学历差',degree_low:'低于门槛',degree_unknown:'学历未知'};
function experimentPanel(){
  const ex=s.rank.experiment;
  if(!catalog.model)return `<small>${esc(catalog.model_message)}</small>`;
  if(!ex)return `<button class="link" id="compare">比较排序方法</button>`;
  const selection=s.prefs.experience_lines;
  const core=['text','shared','rule'];
  const other=Object.entries(strategies).filter(([key])=>!core.includes(key));
  return `<section class="lab"><div class="row"><h2>排序对照</h2><button id="leaveLab" class="link">返回日常推荐</button></div>
    <p class="caption">评估日 ${esc(ex.as_of)}　·　快照 ${esc(s.prefs.source==='market'?catalog.market.as_of:catalog.date)}　·　${esc(ex.version)}</p>
    ${ex.fallback?`<p class="warn">${esc(ex.fallback)}</p>`:`
    <div class="row labMethods"><div class="seg">${core.map(k=>`<button data-method="${k}" aria-pressed="${ex.strategy===k}">${strategies[k]}</button>`).join('')}</div>
      <select id="otherMethod" aria-label="更多对照方法">${options([['','更多方法'],...other],ex.strategy)}</select></div>
    <p class="caption">当前按 <strong>${strategies[ex.strategy]}</strong> 排序。只看文字用 S4，加入条件用 ${ex.plan}。${({S4:'未填城市和学历，两者相同。',S5:'仅增加城市。',S7:'仅增加学历。',S8:'增加城市和学历。'})[ex.plan]}
      各方法都先把明确冲突和过期岗位放到后面，同一组内再按各自分数排序。历史投递模型仍待独立学生评价。</p>
    ${s.resume.trim()?`<button class="link" id="evidenceLines">选择参与对照的经历原句 · ${selection?selection.length+' 行':'自动'}</button>`:''}
    ${ex.has_experience?'':'<small>没有可用经历，经历相似度按 0 处理。</small>'}`}</section>`;
}
function chooseLines(){
  const selected=s.prefs.experience_lines;
  const lines=s.resume.trim().split('\n');
  dialog('哪些原句描述了你的经历？',`<p>选中的原句用于本次所有排序和匹配依据。核对后重新比较，通用简历和已选岗位保持原样。联系方式和明确否定句仍会经过过滤。</p>
    <div class="lineChoice">${lines.map((t,i)=>t.trim()?`<label class="tick"><input type="checkbox" name="useLine" value="${i}" ${selected?.includes(i)?'checked':''}>${esc(t)}</label>`:'').join('')}</div>
    <div class="bar"><button id="autoLines">恢复自动</button><button class="primary" id="applyLines">按原句重排</button></div>`);
  function apply(value){modal.close();search({experience_lines:value});}
  act('autoLines',()=>apply(null));
  act('applyLines',()=>{
    const ids=Array.from(modal.querySelectorAll('[name=useLine]:checked'),el=>+el.value);
    if(!ids.length)return note('请选择至少一行，或恢复自动。');
    apply(ids);
  });
}
function comparison(j){
  const c=j.comparison;
  if(!c)return '';
  const active=s.rank.experiment.strategy;
  const delta=c.ranks.text-c.ranks.shared;
  const fmt=v=>v===undefined?'—':(v>0?'+':'')+v.toFixed(4);
  const rank=k=>`<span class="${k===active?'activeRank':''}">${strategies[k]} <b>${c.ranks[k]}</b></span>`;
  return `<div class="rankLine">${['text','shared','rule'].map(rank).join('')}
      <strong>${delta?'加入条件后'+(delta>0?'上升':'下降')+Math.abs(delta)+' 名':'加入条件后不变'}</strong></div>
    <details class="explain"><summary>查看分项贡献与条件依据</summary>
      <div class="rankLine">${['keyword','campus','blend'].map(rank).join('')}</div>
      <p>学历门槛 ${esc(c.minimum||'待确认')}　·　每周到岗 ${c.days?c.days+' 天':'待确认'}　·　${c.city_known?'已比较城市集合':'城市未填或待确认'}</p>
      ${c.quotes.map(t=>`<blockquote>${esc(t)}</blockquote>`).join('')}
      <table><thead><tr><th>输入</th><th>特征值</th><th>S4 贡献</th><th>${c.shared.model} 贡献</th></tr></thead>
      <tbody>${c.shared.terms.map((t,i)=>`<tr><td>${featureNames[t.field]}</td><td>${+t.value.toFixed(4)}</td><td>${fmt(c.text.terms[i]?.contribution)}</td><td>${fmt(t.contribution)}</td></tr>`).join('')}
      <tr><td>截距</td><td></td><td>${fmt(c.text.intercept)}</td><td>${fmt(c.shared.intercept)}</td></tr>
      <tr><th>原始分</th><td></td><th>${fmt(c.text.logit)}</th><th>${fmt(c.shared.logit)}</th></tr></tbody></table>
      <p class="caption">贡献等于标准化特征乘回归系数，含截距相加得到原始分，显示值已四舍五入。各版本独立拟合，系数也会变。原始分不代表录用率。学历未知时差值和不足均记 0，城市缺失时用训练均值或移除该列。</p>
      <p class="caption">历史词表看原始标题与去除部分招聘模板后的职责前 96 字。${c.body_known?'':'职责缺失，两项职责相似度均为 0。'}校园词表对意向、经历与清理后的岗位文本取余弦均值（${c.campus.toFixed(4)}）。</p>
      <p class="caption">关键词按方向直接命中和重合技能计数（${c.keyword}）。工作台策略在原分上乘 ${c.penalty.toFixed(3)} 后得 ${c.rule.toFixed(2)} 分。等权名次取工作台与条件模型名次的平均值。有关原句见下方详情。</p>
    </details>`;
}
function results(){
  const {jobs,total}=s.rank, p=s.prefs, start=s.page*5;
  const selected=j=>s.selected.some(x=>x.id===j.id);
  main.innerHTML=`${demo&&(!catalog.market||catalog.market.exampleOnly)?'<p class="caption">演示版 · 内置岗位为虚构样例。</p>':''}<div class="row heading"><h1>${p.area?esc(p.area):'哪些岗位值得一试？'}</h1><button id="resultDiagnosis">简历诊断</button></div>
    <p>${esc([p.direction,p.city,p.degree,p.year?p.year+' 届':'',p.days?'每周最多 '+p.days+' 天':'',p.months&&p.source==='market'?'可实习 '+p.months+' 个月':''].filter(Boolean).join('　/　')||(s.resume.trim()?'按简历内容推荐':'已导入的岗位'))}　<button class="link" id="pref">修改条件${s.resume.trim()?'':'或补充简历'}</button></p>
    <div class="row filters"><div class="seg"><button id="smart" aria-pressed="${p.mode==='smart'}">智能推荐</button><button id="strict" aria-pressed="${p.mode==='strict'}">严格筛选</button></div>
    <select id="source" aria-label="岗位来源">${options([...(catalog.market?[['market',catalog.market.exampleOnly?'自编岗位':'近期岗位']]:[]),...(!demo||!catalog.market?[['campus',demo?'虚构样例':'研究快照']]:[]),...(s.imports.length?[['import','我的导入'],['all',demo?'全部来源':'快照与导入']]:[])],p.source)}</select></div>
    ${demo?'':experimentPanel()}
    ${p.source==='market'&&s.resume.trim()&&catalog.market?.model?`<details class="rankOptions"><summary>排序方式 · ${p.withHistory?'岗位证据 + 历史模型':'岗位与个人行动'}</summary>
    <label class="tick"><input id="withHistory" type="checkbox" ${p.withHistory?'checked':''}>加入历史招聘模型 S4，比较排序</label>
    <small>默认结合岗位要求和个人实践。开启后，已找到行动依据的岗位可再获得最多 4 分，来自通用简历行动与岗位标题、摘要的历史文本贡献。补充回答只影响选定岗位的证据分。</small></details>`:''}
    <p class="caption">${p.mode==='smart'?`相近方向也保留，${s.rank.conflicts||0} 组明确冲突、${s.rank.expired||0} 组过期排在后面。`:'要求方向和城市命中，过滤明确冲突和过期项，保留条件不明的岗位。'} 共 ${total.toLocaleString()} 组${total>jobs.length?'，可浏览前 '+jobs.length+' 组':''}。${catalog.market?.exampleOnly?'课堂样例不可投递。':'请到原网页核实在招状态。'}</p>
    <div class="jobs">${jobs.slice(start,start+5).map((j,i)=>`<article class="${selected(j)?'picked':''}" data-card="${j.id}">
       <div class="row top"><div><small>${String(i+start+1).padStart(2,'0')}　${esc(j.company||'单位待确认')}　·　${esc(j.location||'地点待确认')}</small><h2>${esc(j.title)}</h2></div>
       ${incomplete(j)?j.source==='import'?`<button data-edit="${j.id}">补全 JD</button>`:'<small>待补正文</small>':`<button data-pick="${j.id}" aria-pressed="${selected(j)}">${selected(j)?'✓ 已选':'＋ 选择'}</button>`}</div>
       ${conditionBar(j)}
       ${j.source==='market'&&j.skills.length?`<p class="clues">岗位提及　${esc(j.skills.slice(0,5).join('、'))}</p>`:''}
       <div class="tags">${j.matched.slice(0,5).map(t=>`<span>${esc(t)}</span>`).join('')}</div>
       <p class="why">${j.comparison?'规则线索　':''}${esc(j.reasons.join(' · ')||(j.comparison?'未直接命中':s.resume.trim()?'按岗位描述和简历的文字相似度排序':'按已填条件筛选，尚未比较个人经历'))}</p>
       ${j.warnings.length?`<p class="warn">${esc(j.warnings.join(' · '))}</p>`:''}
       ${comparison(j)}
       ${j.source==='market'&&!j.exampleOnly?`<div class="row cardLinks"><small>${esc(j.category)} · ${j.published?esc(j.published)+' 发布 · ':''}${esc(j.seen)} ${j.detail?'详情':'列表'}核验</small><a href="${esc(safeURL(j.url))}" target="_blank" rel="noopener noreferrer">查看原岗</a></div>`:''}
       ${saveControl(j)}${sourceDetails(j)}</article>`).join('')||`<section><h2>当前没有合适的岗位</h2><p>${p.source==='import'&&!s.imports.length?'可先导入岗位，或将来源切回全部。':'试试智能推荐，或者放宽城市和方向。'}</p></section>`}</div>
    ${jobs.length>5?`<div class="pages"><button id="prev" ${!start?'disabled':''}>上一页</button>${s.page+1} / ${Math.ceil(jobs.length/5)}<button id="next" ${start+5>=jobs.length?'disabled':''}>下一页</button></div>`:''}
    <aside class="bar" id="basket"></aside>`;
  act('withHistory',()=>search({withHistory:$('withHistory').checked}));
  connectRecords();act('pref',()=>goto(0));act('resultDiagnosis',diagnosis);
  act('compare',()=>search({strategy:'rule'}));
  act('leaveLab',()=>search({strategy:'default',experience_lines:null}));
  act('evidenceLines',chooseLines);
  bind('[data-method]',el=>search({strategy:el.dataset.method}));
  if($('otherMethod'))$('otherMethod').onchange=e=>{if(e.target.value)search({strategy:e.target.value});};
  act('prev',()=>{s.page--;goto(1);}); act('next',()=>{s.page++;goto(1);});
  ['smart','strict'].forEach(mode=>act(mode,()=>search({mode})));
  $('source').onchange=e=>search({source:e.target.value,area:''});
  bind('[data-edit]',el=>editJob(el.dataset.edit));
  function toggle(id){
    const has=s.selected.some(j=>j.id===id);
    if(!has&&s.selected.length>=3)return note('一次最多选 3 岗，先移除一个再选择。');
    if(!discard())return;
    if(has)s.selected=s.selected.filter(j=>j.id!==id);
    else s.selected.push(jobs.find(j=>j.id===id));
    const btn=main.querySelector(`[data-pick="${id}"]`);
    if(btn){
      btn.setAttribute('aria-pressed',String(!has));btn.textContent=has?'＋ 选择':'✓ 已选';btn.closest('article').classList.toggle('picked',!has);
    }
    basket();
  }
  function basket(){
    $('basket').innerHTML=`<div><strong>已选 ${s.selected.length} / 3</strong>　${s.selected.map(j=>`<button class="link" title="${esc(j.company+' '+j.title)}" data-drop="${j.id}">${esc(clip(j.title,10))} ×</button>`).join(' ')||'<small>可跨页选择</small>'}</div><button id="ask" class="primary" ${!s.selected.length?'disabled':''}>补充经历</button>`;
    bind('[data-drop]',el=>toggle(el.dataset.drop));
    act('ask',()=>{
      if(!s.resume.trim()){
        goto(0,false);$('paste').click();$('cv').scrollIntoView({block:'center'});
        return note('已保留选择。写一段真实经历或上传简历，再查看推荐并继续。');
      }
      if(!s.questions.length){s.questions=askForEvidence(s.selected,s.resume,catalog.market);s.index=0;}
      goto(2);
    });
  }
  bind('[data-pick]',el=>toggle(el.dataset.pick));basket();
}

function interview(){
  const i=s.index, q=s.questions[i], saved=s.pending[i]||s.answers[i], last=i+1===s.questions.length;
  const references=q.scope.flatMap(j=>j.evidence);
  const line=q.excerpt||(q.term?references.find(t=>mentionAt(t,q.term)>=0):references[0]);
  main.innerHTML=`<div class="intro"><small>第 ${i+1} / ${s.questions.length} 题　·　${esc(q.label)}</small><h1>${esc(q.question)}</h1><p>${esc(q.hint)}</p></div>
    <section><div class="info">${q.scope.map(j=>`<div><small>${esc(j.company)}　${esc(j.title)}</small><p>${esc(jdLine(j,q.term))}</p></div>`).join('')}</div>
    ${line?`<details><summary>对照通用简历里的相关原句</summary><blockquote>${esc(line)}</blockquote></details>`:''}
    <label>我的实际贡献<textarea id="action" maxlength="580" rows="3" placeholder="在哪个项目，做了什么，用了什么方法？">${esc(saved?.action)}</textarea></label>
    <div id="follow" hidden><label><span id="followLabel"></span><textarea id="outcome" maxlength="380" rows="2" placeholder="可选。没有可靠数据时，照实描述，不必编数字。">${esc(saved?.result)}</textarea></label>
    <div class="draft"><small>准备写入简历的原话</small><div id="fact"></div><small id="answerState"></small></div></div>
    ${q.scope.length>1?`<fieldset><legend>这条经历可以用在哪些岗位？</legend>${q.scope.map(j=>`<label class="tick"><input name="scope" type="checkbox" value="${j.id}" ${!saved||saved.ids.includes(j.id)?'checked':''}>${esc(j.company+' '+j.title)}</label>`).join('')}</fieldset>`:''}
    <div class="bar qnav"><button id="back">${i?'上一题':'重选岗位'}</button><button class="link" id="skip">${saved?'撤回并跳过':'跳过'}</button>
    <button id="answer" class="primary">${last?'核对简历':'确认并继续'}</button></div></section>
    <footer>只使用你确认的回答。跳过的内容不会写入。</footer>`;
  function update(){
    const a=$('action').value.trim();
    $('follow').hidden=!a;
    $('answer').disabled=!a;
    const check=assessReply(a,$('outcome').value,q.term);
    $('followLabel').textContent=check.hint;
    $('answerState').textContent=check.enable?'确认后可用于所选岗位。':'还需要核对本人贡献。确认后保留在草稿里，默认不勾选。';
    $('fact').textContent=joinFact(a,$('outcome').value);
  }
  function retain(){
    update();
    const ids=q.scope.length===1?[q.scope[0].id]:Array.from(document.querySelectorAll('input[name=scope]:checked'),el=>el.value);
    s.pending[i]={action:$('action').value,result:$('outcome').value,ids};
  }
  $('action').oninput=retain;$('outcome').oninput=retain;
  document.querySelectorAll('input[name=scope]').forEach(el=>el.onchange=retain);
  update();
  act('back',()=>{if(i){s.index--;goto(2);}else goto(1);});
  function next(answer){
    if(JSON.stringify(answer)!==JSON.stringify(s.answers[i]??null)){
      if(s.versions.length&&!confirm('回答有变动，所有草稿将从通用简历重新生成，手动修改会重置。继续吗？'))return;
      s.versions=[];s.answers[i]=answer;
    }
    s.pending[i]=null;
    if(last){if(!s.versions.length)prepare();goto(3);}
    else{s.index++;goto(2);}
  }
  act('skip',()=>next(null));
  act('answer',()=>{
    const ids=q.scope.length===1?[q.scope[0].id]:Array.from(document.querySelectorAll('input[name=scope]:checked'),el=>el.value);
    if(!ids.length)return note('请至少选择一个可使用的岗位，或直接跳过。');
    const action=$('action').value.trim(), result=$('outcome').value.trim();
    if(!action)return;
    if(!usableLines(action).length||/^(?:没有|不会|无|没做过|没用过|不清楚|不熟悉|略|否|跳过)[。.!！]*$/.test(action)){
      if(confirm('看起来没有这方面的经历。是否跳过本题，避免写入简历？'))next(null);
      return;
    }
    next({action,result,ids,text:joinFact(action,result)});
  });
}
function prepare(){
  s.tab=0;
  s.versions=s.selected.map(job=>{
    const organized=organizeDraft(s.resume,job);
    const facts=s.answers.map((a,i)=>a?.ids.includes(job.id)?{text:a.text,source:i,enabled:assessReply(a.action,a.result,s.questions[i]?.term).enable}:null).filter(Boolean);
    return {job,organized,facts,text:organized.text,confirmed:false};
  });
}
let revision=0;
async function impact(){
  const target=$('impact'),token=++revision;
  if(!target)return;
  const facts=confirmedFacts(s);
  if(!facts.length){target.textContent='未启用补充经历，沿用原推荐依据。';return;}
  const prefs={...JSON.parse(s.filters),strategy:'default',experience_lines:null};
  const payload={resume:s.lastResume,preferences:prefs,imported:s.imports};
  try{
    const [before,after]=await Promise.all([searchJobs(payload),searchJobs({...payload,preferences:{...prefs,facts}})]);
    if(!target.isConnected||token!==revision)return;
    if(prefs.area)for(const set of [before,after])set.jobs=set.jobs.filter(j=>j.category===prefs.area);
    const diff=measureImpact(before.jobs,after.jobs,s.versions.map(v=>v.job.id));
    const lines=s.versions.map((v,i)=>{
      const d=diff[i],count=facts.filter(f=>f.id===d.id).length;
      if(!d.comparable)return `<p>${esc(v.job.title)} · 未进入两次候选列表，无法比较</p>`;
      return `<div class="change"><strong>${esc(v.job.title)}</strong><small>${count} 条已采用 · ${d.conflict?'条件冲突仍在':'资格要求未改变'}</small>
        <div class="impactGrid"><div><small>候选名次</small><b>${d.oldRank} → ${d.rank}</b></div><div><small>排序分变化</small><b>${d.score>0?'+':''}${d.score}</b></div>
        ${d.total?`<div><small>有行动依据 / ${d.total} 项</small><b>${d.old} → ${d.now}</b></div>`:''}</div>
        ${(d.beforeTies>1||d.afterTies>1)&&d.total?`<small>含本岗的同分组　${d.beforeTies} → ${d.afterTies} 岗</small>`:''}
        <small>${d.added.length?'新增'+(d.total?'行动证据':'匹配词')+'　'+esc(d.added.join('、')):'没有新增可识别证据'}</small></div>`;
    });
    target.innerHTML=`<strong>确认回答后，推荐有何变化？</strong>${lines.join('')}<p>相同筛选范围 · ${before.jobs.length} 个候选。仅用勾选的原回答试排。近期岗位只给新增个人行动计分，编辑后的文字不计分。排名也受其他岗位变化影响，排序分不代表录用概率。同分时按详情核验、发布日期和岗位编号排序。</p>`;
  }catch(e){if(target.isConnected)target.textContent='暂时无法复算，简历仍可照常编辑。';}
}
function versionLabel(v){
  return clip(s.versions.filter(t=>t.job.company===v.job.company).length>1?v.job.title:v.job.company||v.job.title,12);
}
function review(){
  const v=s.versions[s.tab],j=v.job, multi=s.versions.length>1;
  main.innerHTML=`<div class="intro"><h1>逐份确认，再导出</h1><p>这里的改动只影响当前岗位。通用简历保持原样。</p></div>
    ${multi?`<div class="tabs">${s.versions.map((x,i)=>`<button data-tab="${i}" aria-pressed="${i===s.tab}" title="${esc(x.job.title)}">${x.confirmed?'✓ ':''}${esc(versionLabel(x))} · ${i+1}</button>`).join('')}</div>`:''}
    <div class="impact" id="impact" aria-live="polite">正在复算已确认的回答…</div>
    <section><small>应聘目标</small><h2>${esc(j.company+'　'+j.title)}</h2>
    ${sourceDetails(j)}
    <div class="line"></div>
    <h3>岗位相关经历</h3>
    <div id="draftCheck" class="scoreExplain" hidden></div>
    ${j.supported?.length?`<p class="projectTip">可以优先展示这些已有行动依据的技能　${esc(j.supported.slice(0,5).join('、'))}</p>`:''}
    ${j.source==='market'?saveControl(j):''}
    ${v.facts.map((f,i)=>`<div class="fact"><label class="tick"><input type="checkbox" data-use="${i}" ${f.enabled?'checked':''}>采用第 ${f.source+1} 题的回答　${s.answers[f.source].ids.length>1?'多岗共用':'仅此岗位'}</label>
    <textarea data-fact="${i}" aria-label="补充经历 ${i+1}" maxlength="1000" rows="2" ${f.enabled?'':'disabled'}>${esc(f.text)}</textarea>
    <div class="placement"><button class="link" data-place="${i}" ${f.enabled?'':'disabled'}>${f.anchor?(f.after?'接在项目原句后 · 更改':'替换项目原句 · 更改'):'放在简历前部 · 更改'}</button><details><summary>原回答</summary><blockquote>${esc(s.answers[f.source].text)}</blockquote></details></div>
    ${f.enabled&&f.anchor?`<blockquote>${f.after?'接在这句后面':'将替换'}「${esc(f.anchor)}」</blockquote>`:''}</div>`).join('')||'<p>没有补充经历。可以返回问答，或直接编辑正文。</p>'}
    <div class="row"><h3>完整正文</h3><button class="link" id="restore">还原原文</button></div>
    ${v.organized.moved||v.organized.skillsFirst?`<p class="caption">初稿按本岗整理。${v.organized.moved?'优先展示项目「'+esc(clip(v.organized.moved,48))+'」。':''}${v.organized.skillsFirst?'技能栏优先展示 '+esc(v.organized.skillsFirst.join('、'))+'。':''}<button id="reorder" class="link">重新应用</button></p>`:''}
    <details><summary>对照通用版原文</summary><div class="full">${esc(s.resume)}</div></details>
    ${/^(?:求职意向|应聘岗位|意向岗位|目标岗位)\s*[：:]\s*\S/m.test(v.text)?'<p class="warn">正文里还有原求职意向。<button class="link" id="oldTarget">核对并移除原意向行</button></p>':''}
    <textarea id="finalText" rows="11" maxlength="40000" aria-label="当前岗位的简历正文" spellcheck="false">${esc(v.text)}</textarea>
    <small>上面是可编辑的正文，替换原句会在导出时生效。请删去重复内容、旧意向和不希望分享的信息。</small>
    <details id="preview"><summary>预览本岗简历 · 核对内容与顺序</summary><div class="paper" id="combined"></div></details>
    <label class="tick verify"><input type="checkbox" id="confirm" ${v.confirmed?'checked':''}>已核对本岗位的事实、职责、数字及联系方式</label>
    <div class="bar"><button id="return">回到问答</button><button class="primary" id="one">导出这份 Word</button></div>
    </section>
    ${multi?`<div class="bar"><span id="progress"></span><button id="nextVersion">核对下一份 →</button><button class="primary" id="batch">打包全部 Word</button></div>`:''}
    <footer>导出后请在 Word 中检查分页。刷新网页会丢失未导出的修改。</footer>`;
  impact();
  bind('[data-star]',el=>{
    trackJob(j,{star:!tracked.get(j.id)?.star});review();
  });
  bind('[data-stage]',()=>progressEdit(j));
  bind('[data-tab]',el=>{s.tab=+el.dataset.tab;goto(3);});
  function update(){
    $('one').disabled=!v.confirmed;
    $('confirm').checked=v.confirmed;
    const done=s.versions.filter(x=>x.confirmed).length;
    if(multi){
      $('progress').textContent=`已确认 ${done} / ${s.versions.length} 份`;
      $('batch').hidden=done<s.versions.length;
      $('nextVersion').hidden=done===s.versions.length;
    }
    const tab=main.querySelector(`[data-tab="${s.tab}"]`);
    if(tab)tab.textContent=(v.confirmed?'✓ ':'')+tab.textContent.replace(/^✓ /,'');
  }
  function preview(){
    const check=$('draftCheck');
    check.hidden=true;
    try{
      const output=buildVersion(v);
      if(j.supported){
        const r=draftCoverage(output,j);
        check.hidden=false;
        check.innerHTML=`<b>当前稿件 · ${r.action.length} 项技能有行动依据</b>
          ${r.required.length?`<p>岗位要求中有 ${r.required.length} 项可核对，已写明做法 ${r.required.length-r.missing.length} 项。</p>`:''}
          ${r.strongest?`<p>可以重点讲 ${esc(r.strongest.term)}</p><blockquote>${esc(r.strongest.line)}</blockquote>`:''}
          ${r.missing.length?`<p>尚无行动依据　${esc(r.missing.slice(0,5).join('、'))}。只补自己做过的部分。</p>`:''}
          ${!r.proof?'<p>试着补充如何复测，或交付了什么。不需要编造数字。</p>':''}
          ${r.repeated?`<p class="warn">有 ${r.repeated} 行内容重复，请检查正文和补充经历。</p>`:''}
          <small>按本稿最终文字检查。手动改稿不影响原回答的推荐对照。</small>`;
      }
      $('combined').innerHTML=resumeLayout(output).map(row=>`<div class="doc-${row.type}">${esc(row.text)}</div>`).join('');
      return true;
    }catch(e){$('combined').textContent=e.message;return false;}
  }
  preview();
  $('preview').ontoggle=preview;
  let previewTimer;
  function dirty(){
    v.confirmed=false;update();clearTimeout(previewTimer);
    if($('preview').open)preview();
    else previewTimer=setTimeout(()=>{if(s.versions[s.tab]===v&&$('combined'))preview();},220);
  }
  bind('[data-place]',el=>{
    const fact=v.facts[+el.dataset.place];
    const rows=bulletLines(v.text);
    dialog('把这条回答写在哪里？',`<blockquote>${esc(fact.text)}</blockquote>
      <label class="tick"><input type="radio" name="placement" value="-1" ${!fact.anchor?'checked':''}>简历前部的「岗位相关经历」</label>
      <h3>写入对应的项目</h3>
      <label class="tick"><input type="checkbox" id="insertAfter" ${!fact.anchor||fact.after?'checked':''}>保留原句，在后面追加一条要点</label>
      <small>${rows.length?'选择你实际参与的项目原句。取消上方勾选会替换该句。':'没有找到能独立定位的项目要点，可直接编辑本岗位正文。'}</small>
      ${rows.map((row,i)=>`<label class="tick"><input type="radio" name="placement" value="${i}" ${row===fact.anchor?'checked':''}>${esc(row)}</label>`).join('')}
      <p class="error" id="placementError"></p><button class="primary" id="applyPlacement">确定位置</button>`);
    act('applyPlacement',()=>{
      const checked=modal.querySelector('input[name=placement]:checked');
      if(!checked){$('placementError').textContent='请重新选择写入位置。';return;}
      const anchor=rows[+checked.value]||'';
      const after=!!anchor&&$('insertAfter').checked;
      if(anchor&&!after&&v.facts.some(f=>f!==fact&&f.enabled&&!f.after&&f.anchor===anchor)){
        $('placementError').textContent='这条原句已有一条回答，请选择其他位置。';return;
      }
      fact.anchor=anchor;fact.after=after;modal.close();v.confirmed=false;review();
    });
  });
  function recover(text){if(v.text===text||!confirm('覆盖当前版本的正文编辑？'))return; v.text=$('finalText').value=text;dirty();}
  act('oldTarget',()=>{
    const outdated=/^(?:求职意向|应聘岗位|意向岗位|目标岗位)\s*[：:][^\r\n]+$/;
    const lines=v.text.split('\n'),old=lines.filter(t=>outdated.test(t.trim()));
    if(old.length&&confirm('只从本岗位版本中移除以下行，请确认没有其他需要保留的内容。\n'+old.join('\n'))){
      v.text=lines.filter(t=>!outdated.test(t.trim())).join('\n');v.confirmed=false;review();
    }
  });
  act('restore',()=>recover(s.resume));act('reorder',()=>recover(v.organized.text));
  $('finalText').oninput=e=>{v.text=e.target.value;dirty();};
  document.querySelectorAll('[data-fact]').forEach(el=>el.oninput=()=>{v.facts[+el.dataset.fact].text=el.value;dirty();});
  bind('[data-use]',el=>{
    v.facts[+el.dataset.use].enabled=el.checked;
    v.confirmed=false;review();
  });
  $('confirm').onchange=e=>{
    if(!preview()){note($('combined').textContent);dirty();return;}
    v.confirmed=e.target.checked;update();
  };
  act('return',()=>{s.index=0;goto(2);});
  act('nextVersion',()=>{
    const k=s.versions.findIndex((x,i)=>!x.confirmed&&i!==s.tab);
    if(k===-1)return note('还剩当前版本需要确认。');
    s.tab=k;goto(3);
  });
  act('one',()=>download([v]));act('batch',()=>download(s.versions));update();
}
async function download(list){
  if(!list.every(x=>x.confirmed))return;
  const variants=list.map(buildVersion);
  const token=++epoch; $('steps').inert=main.inert=true;
  try{
    const blob=await exportDocuments(variants);
    if(token!==epoch)return;
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download=list.length>1?'择岗_定制简历.zip':'简历_'+(variants[0].company+'_'+variants[0].title).replace(/[^\p{L}\p{N}\-_]+/gu,'_').slice(0,72)+'.docx';
    document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),10000);
    note('文件已生成，请检查浏览器下载记录和 Word 分页。');
  }catch(e){note(e.message);}finally{if(token===epoch)$('steps').inert=main.inert=false;}
}
modal.addEventListener('close',()=>{if(!modal.open)modal.replaceChildren();});
api('catalog').then(data=>{catalog=data;aliases={...data.aliases,...data.market?.dictionary};if(catalog.market){s.prefs.source='market';loadShelf();}goto(0);}).catch(e=>{main.textContent=e.message;});


function browseArea(area){
  if(!discard())return;
  modal.close();s.intent=s.parsed='';
  search({direction:'',source:catalog.market?'market':'campus',area,mode:'smart',
          strategy:'default',experience_lines:null,city:catalog.market?'深圳':s.prefs.city||'深圳'},null,true);
}
function profileView(p){
  if(!p?.jobs)return '';
  const groups=[['能说明做法',p.action],['只列出技能',p.mention],['分工待核对',p.team]];
  if(!groups.some(([,rows])=>rows.length))return '';
  const row=e=>`<details class="profileSkill"><summary><b>${esc(e.term)}</b>　${e.companies} 家 · ${e.jobs} 岗</summary>
    ${e.project?`<small>${esc(e.project)}</small>`:''}<blockquote>${esc(e.line)}</blockquote>
    <p>${e.required} 岗在要求中提到，${e.bonus} 岗列为加分项，其余来自岗位描述。</p>
    <small>${e.inAction?'核对技术细节与验证结果。':e.kind==='提及'?'可以补充在哪个项目里使用、自己做过哪一步。':'请说明自己的分工，团队成果不会直接计为个人行动。'}</small></details>`;
  return `<section class="portrait"><h3>个人能力画像</h3>
    <p class="caption">对照排除已知冲突后的 ${p.jobs} 岗、${p.companies} 家企业。按提及企业数排序，点击技能可查看自己的原句。</p>
    ${groups.filter(([,rows])=>rows.length).map(([name,rows])=>`<h4>${name} · ${rows.length} 项</h4>${rows.slice(0,3).map(row).join('')}
      ${rows.length>3?`<details><summary>其余 ${rows.length-3} 项</summary>${rows.slice(3).map(row).join('')}</details>`:''}`).join('')}
    <small>仅统计简历与本批岗位能对应的技能。提及频率反映样本需求，不能衡量个人熟练程度。</small></section>`;
}
function diagnosis(){
  highlight('diagnose');
  if(!s.resume.trim()){
    dialog('用经历找方向',`<p>不需要完整简历。写一段真实经历，或选择文件。可以略去姓名、电话和邮箱。</p>
    ${resumeInput('diagInput')}
    <label>项目或简历原文<textarea id="diagText" rows="7" maxlength="40000" placeholder="我在什么项目里，用什么方法解决了什么问题？怎样验证结果？"></textarea></label>
    <small id="diagInfo">${resumeFormats} <span class="fileLimit">· 最大 8 MB</span></small>
    <div class="row"><button class="link" id="diagSample">试用虚构经历</button><button class="link" id="diagFile">选择简历文件</button></div>
    <div class="bar"><small>仅用于本次诊断与匹配</small><button class="primary" id="runDiag">开始诊断</button></div>`);
    act('diagSample',()=>{$('diagInfo').textContent='虚构样例 · 可自由编辑';$('diagInputStatus').hidden=true;$('diagText').value='示例同学 · 2027 届本科\n项目经历\n智能小车视觉感知\n- 我用 Python、OpenCV 和 YOLO 实现目标检测，分析不同照度下的误检。\n- 用测试集对比了两套模型的召回率。\n机械臂联调\n- 使用 ROS2 传递相机数据，完成机械臂联调。';});
    act('diagFile',()=>$('diagInput').click());
    bindResumeInput('diagInput',[$('runDiag'),$('diagSample'),$('diagFile')],(text,label)=>{
      if($('diagText').value.trim()&&!confirm('用文件内容替换刚才填写的经历？'))return false;
      $('diagText').value=text;
      $('diagInfo').textContent=label+' · 请核对分段与项目归属';
      return true;
    });
    act('runDiag',()=>{
      const value=$('diagText').value.trim();
      if(!value){$('diagText').focus();return;}
      s.resume=value;s.label='诊断原文';delete s.prefs.experience_lines;
      if(s.step===0)profile();
      diagnosis();
    });
    return;
  }
  const r=diagnoseResume(s.resume,catalog.market,s.prefs);
  const leader=r.directions[0];
  const focus=leader?.hit.find(t=>t.inAction);
  const weak=r.blocks.find(b=>!b.action||!b.result);
  const summary=leader?(focus?`可以先了解<b>${esc(leader.name)}</b>。你写过怎样使用 ${esc(focus.term)}。${weak?'建议先补充「'+esc(weak.title)+'」的'+(weak.action?'验证方式':'个人分工')+'。':'优先放入能说明个人贡献和验证方法的项目。'}`:`技能词与<b>${esc(leader.name)}</b>有交集。建议先用一段项目说明怎样用过 ${esc(leader.hit[0].term)}，再决定是否主投。`):'';
  const report=r.directions.map((d,i)=>`<section class="advice">
    <div class="row"><h3>${esc(d.name)}</h3><button data-dir="${i}">看岗位</button></div>
    <small>${d.count} 岗 · ${d.companies} 家企业 · ${d.evidenceJobs} 岗与现有关键词有交集</small>
    <div class="tags">${d.hit.map(k=>`<span>${esc(k.term)} · ${k.n} 岗</span>`).join('')}</div>
    <b>${d.hit[0].inAction?'项目中的证据':'简历中有提及，建议写清用法'}</b><blockquote>${esc(d.hit[0].line)}</blockquote>
    ${d.missing.length?`<p>这些岗位还提到 ${d.missing.map(([t,n])=>esc(t)+'（'+n+' 岗）').join('、')}。简历里暂未找到，做过再补充。</p>`:''}
    ${d.modelRank?`<p class="caption">下方岗位按 S4 经历贡献排第 ${d.modelRank} / ${r.total-r.excluded}。方向建议还考虑技能和企业覆盖。</p>`:''}
    ${d.example.exampleOnly?'虚构样例 · '+esc(d.example.title):`<a href="${esc(safeURL(d.example.url))}" target="_blank" rel="noopener noreferrer">原岗 · ${esc(d.example.company+' '+d.example.title)}</a>`}
    </section>`).join('');
  dialog('简历诊断',`<div class="diagnostic">
    <div class="readiness"><div class="progressMeter" data-n="${r.extracted}"><b>${r.extracted} / 5</b></div>
    <div><h3>已识别的材料要素</h3><p>只检查简历中写出的信息。未识别到的内容可手动核对。</p></div></div>
    <div class="auditList">${r.checks.map(([name,ok,tip])=>`<div class="${ok?'done':'todo'}"><b>${ok?'✓':'○'} ${name}</b>${ok?'':`<small>${tip}</small>`}</div>`).join('')}</div>
    ${summary?`<div class="summaryBox"><strong>诊断小结</strong><p>${summary}</p></div>`:''}
    ${profileView(r.profile)}
    <h3>可以优先了解的方向</h3>
    ${r.total?`<p class="caption">与 ${r.total} 个${catalog.market?.exampleOnly?'虚构':'深圳实习'}岗位比对，排除 ${r.excluded} 个已知学历、届别、出勤或时长冲突。岗位条件缺失仍需核实。</p>`:''}
    ${report||`<p>${r.total?'没有找到足够的岗位技能交集。可以补充用过的工具、项目任务或具体成果。':catalog.market?'此批岗位已超过核验期限，更新后可继续比较。':'当前是自编样例版，仅做材料和项目诊断。职业定位请使用近期岗位版。'}</p>`}
    ${catalog.market?.exampleOnly?'<p>仅按自编岗位技能和行动证据练习，不代表真实招聘需求。</p>':r.total?`<details><summary>为什么建议这些方向？</summary><p>方向探索按岗位技能证据 65%、个人行动与岗位文本的历史 S4 贡献 35% 组合，再优先选择不同企业的三个岗位。求职意向与团队表述不计为个人行动。排除泛词与孤立的通用工具，综合支持类暂不作方向推断。权重是试用配置。</p>
    <p>单列技能合计最多贡献 2 分。历史贡献只对已有行动依据的岗位生效。技能数字表示岗位摘要中提到该词的样本数。样本覆盖受企业、岗位和文本缺失影响，仅用于探索，不预测录用概率。${esc(r.version)}</p></details>`:''}
    <h3>逐项检查项目表达</h3>
    ${r.blocks.map((b,i)=>`<details class="projectCheck" ${i===0?'open':''}><summary>${esc(b.title)}</summary>
      <p>${b.action?'✓ 已写行动':'○ 核实个人分工'}　${b.result?'✓ 有结果线索':'○ 可补验证方法'}</p>
      ${b.excerpt?`<blockquote>${esc(b.excerpt)}</blockquote>`:''}${b.concrete.length?`<p><b>有行动依据</b>　${esc(b.concrete.map(t=>t.term).slice(0,6).join('、'))}</p>`:''}
      ${b.waiting.length?`<p>需核实用法或分工　${esc(b.waiting.map(t=>t.term).slice(0,5).join('、'))}</p>`:''}
      ${b.proof&&b.proof!==b.excerpt?`<p>结果线索　${esc(b.proof)}</p>`:''}
      ${b.jobs?`<p>${b.jobs} 个岗位提到相关技能 · ${esc(b.relevant.join('、'))}</p>`:''}
      <p class="projectTip">${esc(b.prompt)}</p></details>`).join('')||'<p>建议将“项目经历”单独成行，每个项目下写明个人行动和结果。</p>'}
    <div class="bar"><button id="editOriginal">修改通用简历</button><button class="primary" id="diagJobs">按经历匹配</button></div>
    </div>`);
  act('editOriginal',original);
  act('diagJobs',()=>browseArea(''));
  bind('[data-dir]',el=>browseArea(r.directions[+el.dataset.dir].name));
  modal.scrollTop=0;
}