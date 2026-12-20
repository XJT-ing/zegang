
'use strict';
// Pure transformations. Jobs can supply prompts and relevance, never résumé content.
const fields = {title:200, company:200, location:200, description:12000, requirements:12000, url:2000};
const clip = (s, n) => s.length > n ? s.slice(0,n-1)+'…' : s;
const norm = s => s.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,' ');
const bodyOf = j => [j.requirements,j.description].filter(Boolean).join('\n');
const incomplete = j => bodyOf(j).replace(/\s/g,'').length < 15;
const safeURL = val => {
  if (!/^https?:\/\//i.test(val)) return '';
  try {
    const u = new URL(val);
    if (!u.username && !u.password) return u.href;
  } catch {}
  return '';
};
// Accept selected list text only. No full-page identity, contacts or private URLs.
function campusCards(text){
  if(/^.+?[|｜].+?[|｜]/.test(text)||! /\d{4}[-/.]\d{1,2}[-/.]\d{1,2}/.test(text)||!/实习|全职|兼职/.test(text))return null;
  const lines=text.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  const cards=[];
  for(let i=0;i<lines.length;i++){
    const m=lines[i].match(/^(.{0,100}?)\s*(20\d\d[-/.]\d{1,2}[-/.]\d{1,2})\s*(.*)$/);
    if(!m)continue;
    const title=(m[1]||lines[i-1]||'').trim();
    const company=(m[3]||lines[i+1]||'').trim();
    const row=lines.slice(i+(m[3]?1:2),i+6).join(' ').split(/20\d\d[-/.]\d{1,2}[-/.]\d{1,2}/)[0];
    const loc=row.match(/([\u4e00-\u9fa5]{2,32}(?:市|区|县|省|镇|街道)|深圳|广州|北京|上海)\s*(?:[|｜]\s*)?(实习|全职|兼职)\s*(?:[|｜]\s*)?(本科|大专|硕士|博士|不限|研究生|专科)?/);
    if(!title||!company||!loc)continue;
    cards.push({title,company,location:loc[1],requirements:[loc[2],loc[3]&&loc[3]!=='不限'?'学历要求：'+loc[3]:''].filter(Boolean).join('，')});
  }
  return cards.length?cards:null;
}
function decodeJobs(text) {
  text = text.trim();
  if(/(?:校园卡号|登录密码|登录口令|验证码|密码\s*[:：]|^\s*您?你好[，,]|^\s*您好[，,]|(?:^|\n)\s*退出\s*(?:$|\n)|\b(?:cookie|authorization|sessionid|password|access_token)\s*[:=])/im.test(text))throw Error('请只粘贴岗位信息，去掉页眉、登录或账号相关内容。');
  if (!text) throw Error('请先粘贴岗位，或选择扩展导出的 JSON。');
  let rows;
  if (/^[{[]/.test(text)) {
    let data;
    try { data = JSON.parse(text); } catch { throw Error('JSON 格式不完整，请重新复制岗位夹内容。'); }
    if (data?.schema !== 'jobdesk.jobs.v1' || !Array.isArray(data.jobs)) throw Error('请使用岗位夹导出的 jobdesk.jobs.v1 文件。');
    rows = data.jobs;
  } else {
    rows = campusCards(text) || text.split(/^\s*---+\s*$/m).map(s=>s.trim()).filter(Boolean).map(block=>{
      const [head,...lines] = block.split(/\r?\n/);
      const [title,company,location] = head.split(/[|｜]/);
      return {title, company, location, description:lines.join('\n')};
    });
  }
  if (!rows.length || rows.length>100) throw Error('请一次加入 1 到 100 个岗位。');
  return rows.map((row,i)=>{
    const obj = {};
    for (const [key,max] of Object.entries(fields)) {
      const val = row?.[key] ?? '';
      if (typeof val!=='string' || val.length>max || /[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(val))
        throw Error(`第 ${i+1} 条的 ${key} 格式有误或超过 ${max} 字。`);
      obj[key] = val.trim();
    }
    if (!obj.title) throw Error(`第 ${i+1} 条缺少职位名称。`);
    if (obj.url && !safeURL(obj.url)) throw Error(`第 ${i+1} 条的来源链接有误。`);
    if(obj.url) {const clean=new URL(obj.url);obj.url=clean.origin+clean.pathname;}
    return obj;
  });
}
function mergeJobs(prev, incoming, seq) {
  const jobs = [...prev];
  let added=0, updated=0;
  for (const x of incoming) {
    const index = jobs.findIndex(y=> (x.url && x.url===y.url && norm(x.title)===norm(y.title)
        && (incomplete(x) || incomplete(y))
        && (!x.company || !y.company || norm(x.company)===norm(y.company))
        && (!x.location || !y.location || norm(x.location)===norm(y.location)))
      || ['title','company','location','description','requirements'].every(k=>norm(x[k])===norm(y[k])));
    if (index===-1) {
      jobs.push({...x,id:'u'+(++seq)});
      added++;
    } else if (bodyOf(x).length>bodyOf(jobs[index]).length) {
      const old=jobs[index];
      jobs[index]={...x,id:old.id,location:x.location||old.location,company:x.company||old.company};
      updated++;
    }
  }
  if (jobs.length>100) throw Error('本次最多保留 100 条外部岗位，请先移除不需要的岗位。');
  if (JSON.stringify(jobs).length>1800000) throw Error('内容太长，请分批处理岗位。');
  return {jobs,seq,added,updated,duplicates:incoming.length-added-updated};
}
let aliases = {};
function mentionAt(text, term) {
  const source = norm(text);
  if (!term) return -1;
  for (const w of (aliases[term] || [norm(term)])) {
    let at=-1;
    while (w && (at=source.indexOf(w,at+1))!==-1) {
      if (/^[\x00-\x7f]/.test(w) && /[a-z0-9_]/.test(source[at-1]||'')) continue;
      if (/[\x00-\x7f]$/.test(w) && /[a-z0-9_]/.test(source[at+w.length]||'')) continue;
      return at;
    }
  }
  return -1;
}
function jdLine(job, word='') {
  const lines=bodyOf(job).split(/[\n；;。]/).map(s=>s.trim()).filter(s=>s.length>5);
  if (!word) return clip(lines[0] || bodyOf(job),200);
  const direct=lines.find(s=>mentionAt(s,word)>=0);
  if (!direct) return '请对照岗位原文确认这项要求。';
  if (direct.length<=200) return direct;
  const index=mentionAt(direct,word);
  return (index>72?'…':'')+clip(direct.slice(Math.max(0,index-72)),200);
}
function questions(jobs) {
  const pool=[...new Set(jobs.flatMap(j=>j.matched))];
  const overlap=pool.map(term=>({term,scope:jobs.filter(j=>j.matched.includes(term))}))
    .sort((a,b)=>b.scope.length-a.scope.length)[0];
  const shared=overlap?.scope.length>1 ? overlap.term : '';
  const tasks=[];
  const gaps=[...new Set(jobs.flatMap(j=>j.missing))].map(term=>{
    const scope=jobs.filter(j=>j.missing.includes(term));
    const importance=scope.filter(j=>mentionAt(j.requirements||'',term)>=0).length;
    return {term,scope,priority:scope.length*10+importance};
  }).filter(x=>x.scope.length>1).sort((a,b)=>b.priority-a.priority);
  const common=gaps[0];
  if(common){
    tasks.push({...common,label:'共同待核实能力',question:`这 ${common.scope.length} 个岗位都提到了 ${common.term}，你实际用它做过什么？`,
      hint:'简历里暂时没找到证据。请写出用过的工具、你完成的步骤和可复核的结果。没有做过就跳过。'});
  }else if (shared) {
    tasks.push({scope:overlap.scope, term:shared, label:'共用经历',
      question:`哪一次使用 ${shared} 的经历，最能说明你亲自做了什么？`,
      hint:'写清任务和个人分工。仅协助的部分也请如实说明。'});
  }
  for (const j of jobs) {
    const familiar=j.matched.find(t=>t!==shared);
    const gap=j.missing.find(w=>w!==common?.term);
    const term=familiar||gap||'';
    const title=clip(j.title,22);
    let question = `做过与「${title}」的这项职责相关的工作吗？`;
    if (gap && !familiar) question=`简历里暂未找到「${gap}」。你在具体项目中用过吗？`;
    else if (familiar && /视觉|图像|视频|检测/.test(j.title)) question = `哪次视觉实验用到了 ${familiar}？你负责了哪个环节？`;
    else if (familiar && /机器人|嵌入式|感知|硬件/.test(j.title)) question = `用 ${familiar} 做过哪些调试或验证？当时处理了什么问题？`;
    else if (familiar) question = `哪段 ${familiar} 实践最能回应这个岗位的要求？`;
    tasks.push({scope:[j],term,label:title,question,
      hint:gap&&!familiar?'没有做过就跳过，岗位要求不会自动写入简历。':'只写亲自参与的部分，可以补充岗位描述中没提到的细节。'});
  }
  return tasks;
}
function confirmedFacts(state){
  return state.versions.flatMap(v=>v.facts.filter(f=>f.enabled&&state.answers[f.source]?.ids.includes(v.job.id))
    .map(f=>({id:v.job.id,text:state.answers[f.source].text})));
}
function followup(action) {
  if (/标注|清洗|数据集|样本/.test(action)) return '怎么检查样本或数据质量？有可核对的产出吗？';
  if (/实验|性能|模型|训练|算法/.test(action)) return '和什么做了对比，用哪项指标或现象验证结果？';
  if (/调试|联调|排查|测试|修复/.test(action)) return '复测时观察到了什么，如何确认问题得到处理？';
  if (/分析|报表|可视化/.test(action)) return '分析支持了什么判断，交付给谁使用？';
  return '产生了什么可核实的结果，或交付了什么？';
}
function joinFact(action,result) {
  return [action,result].map(v=>v.trim().replace(/[。！；，,;]+$/,'')).filter(Boolean).join('。')+'。';
}
// PDF and Word imports sometimes lose list markers. Only treat explicit
// first-person task sentences as standalone points in that case.
function projectPoint(line){
  return /^\s*(?:[•●▪◦◆➢]|[-*]\s)\s*\S/.test(line)||
    /^\s*(?:我(?!们)|本人|个人贡献[：:]|个人职责[：:]|主要负责|独立(?:完成|负责|实现|开发|设计)|负责(?:用|使用|开发|实现|设计)).{4,}[。；.!！]$/.test(line);
}
// Only move intact, unambiguous title/date/bullets blocks inside project sections.
// If a boundary is uncertain, keep the entire input unchanged.
function prioritize(text, job) {
  const unaltered={text, moved:'',count:0};
  const rows=text.split('\n');
  const begin=rows.findIndex(t=>/^(?:科研与|科研及|实习与|学术)?项目(?:经历|经验|实践)[：:]?$/.test(t.replace(/\s/g,'')))+1;
  if(!begin) return unaltered;
  let end=begin;
  while(end<rows.length && !/^(?:.{0,6}(?:技能|荣誉|奖项|证书|特长|获奖|评价|总结|能力|优势|论文|成果|经历|背景).{0,4}|自我介绍|其他)[：:]?$/.test(rows[end].replace(/\s/g,''))) end++;
  const blocks=[];
  let current=null;
  for (const line of rows.slice(begin,end)) {
    const point=projectPoint(line);
    const continuation=!line.trim() || /^.{1,8}[：:]\s*(?:[a-z]+\.)/i.test(line) || /^(?:项目链接|项目地址|代码链接|代码地址|项目仓库|https?:\/\/)/i.test(line.trim());
    if (point || continuation) {
      if (!current && (point||line.trim())) return unaltered;
      if (current) { current.lines.push(line); current.hasPoint ||= point; }
    } else if (!current || current.hasPoint) {
      if (line.length>100 || /[。，；]$/.test(line)) return unaltered;
      current={lines:[line],hasPoint:false};
      blocks.push(current);
    } else if(current.lines.filter(t=>t.trim()).length===1 && /20\d\d/.test(line)) current.lines.push(line);
    else return unaltered;
  }
  if (blocks.length<2 || blocks.some(b=>!b.hasPoint)) return unaltered;
  const target=norm(job.title+' '+bodyOf(job));
  for(const b of blocks) {
    const body=norm(b.lines.join(' '));
    const tokens=new Set(norm(b.lines[0]).match(/[\u4e00-\u9fff]{2,}/g)?.flatMap(t=>Array.from({length:t.length-1},(_,i)=>t.slice(i,i+2))) || []);
    b.score=job.matched.filter(w=>mentionAt(body,w)>=0).length*3 + [...tokens].filter(w=>target.includes(w)).length;
    if(job.supported && typeof termEvidence==='function'){
      const ev=termEvidence(usableLines(b.lines.slice(1).join('\n')),job.matched);
      b.score=[...ev.values()].reduce((sum,x)=>sum+x.weight*(job.required?.includes(x.term)?6:4),0)+Math.min(2,b.score/5);
    }
  }
  const ranked=[...blocks].sort((a,b)=>b.score-a.score);
  const best=ranked[0];
  if(ranked.every((b,i)=>b===blocks[i]))return unaltered;
  const ordered=ranked.flatMap(b=>b.lines);
  if (ordered.length!==end-begin) return unaltered;
  return {text:[...rows.slice(0,begin),...ordered,...rows.slice(end)].join('\n'),moved:best.lines[0],count:blocks.length};
}

// Reorder simple enumeration items only. Leave proficiency groups, narrative
// sentences, qualifications and descriptions containing commas intact.
function organizeDraft(text,job){
  const organized=prioritize(text,job);
  if(!job.supported)return organized;
  const rows=organized.text.split('\n');
  const header=/^(?:专业技能|技能特长|技术技能|技术栈|技能清单|技能|工具)[：:]?$/;
  for(let i=0;i<rows.length;i++){
    const match=rows[i].match(/^(\s*(?:专业技能|技能特长|技术技能|技术栈|技能清单|技能|工具)\s*[：:]\s*)(.+)$/);
    const list=match?.[2]||rows[i];
    if(!match&&!header.test(rows[i-1]?.trim()||''))continue;
    const parts=list.split('、');
    if(parts.length<2||parts.some(t=>!t.trim()||t.length>26||/[，,。；;:：()（）\[\]【】]|熟悉|精通|了解|掌握|基础|入门|负责|完成|未用/.test(t)))continue;
    const order=parts.map(value=>{
      const hits=job.matched.filter(t=>mentionAt(value,t)>=0);
      return {value,score:Math.max(0,...hits.map(t=>needWeight(job,t)+(job.supported.includes(t)?2:0)))};
    }).sort((a,b)=>b.score-a.score);
    const next=order.map(x=>x.value).join('、');
    if(next===list)continue;
    rows[i]=(match?.[1]||'')+next;
    organized.skillsFirst=order.filter(x=>x.score>0).slice(0,4).map(x=>x.value);
  }
  organized.text=rows.join('\n');
  return organized;
}
function draftCoverage(output,job){
  const text=[output.text,...output.highlights].join('\n');
  const keys=usefulTerms(job),found=personalEvidence(text,keys).active;
  const action=keys.filter(t=>found.get(t)?.inAction);
  const required=keys.filter(t=>job.required?.includes(t));
  const missing=required.filter(t=>!action.includes(t));
  const strongest=[...found.values()].filter(e=>e.inAction).sort((a,b)=>needWeight(job,b.term)-needWeight(job,a.term))[0];
  const proof=usableLines(text).some(t=>ownership(t)!=='分工待核实'&&diagnosisResult.test(t));
  const normalized=text.split('\n').map(t=>norm(t.replace(/^\s*[•●▪◦◆➢*\-]\s*/,''))).filter(t=>t.length>=12);
  const repeated=normalized.length-new Set(normalized).size;
  return {action,required,missing,strongest,proof,repeated};
}

// Resolve a replacement by exact bullet text at confirm/export time.
// Never rely on a line number after the user edits or reorders the body.
function bulletLines(text) {
  const rows=text.split('\n');
  return rows.filter((t,i)=>projectPoint(t) &&
    rows.indexOf(t)===i && rows.lastIndexOf(t)===i);
}
function buildVersion(version) {
  const {text,job,facts}=version;
  const rows=text.split('\n'), result=[...rows], used=new Set(), highlights=[];
  const notes=new Map();
  if (!text.trim()) throw Error('请填写正文。');
  for(const f of facts.filter(f=>f.enabled)){
    if (!f.text.trim()) throw Error('请填写补充经历，或取消勾选。');
    if (!f.anchor) { highlights.push(f.text.trim()); continue; }
    const i=rows.indexOf(f.anchor);
    if(i<0 || rows.lastIndexOf(f.anchor)!==i || !projectPoint(f.anchor)) throw Error('定位的原句已修改或重复，请重新选择写入位置。');
    if(f.after){
      const point='• '+f.text.trim().replace(/^\s*(?:[•●▪◦◆➢]|[-*]\s)\s*/,'').replace(/\r?\n+/g,' ');
      if(!notes.has(i))notes.set(i,new Set());
      notes.get(i).add(point);
      continue;
    }
    if(used.has(i)) throw Error('两条回答不能替换同一句原文，请为它们选择不同位置。');
    used.add(i);
    result[i]='• '+f.text.trim().replace(/^\s*(?:[•●▪◦◆➢]|[-*]\s)\s*/,'').replace(/\r?\n+/g,' ');
  }
  const final=result.flatMap((line,i)=>[line,...(notes.get(i)||[])]);
  return {title:job.title,company:job.company,text:final.join('\n'),highlights,confirmed:version.confirmed};
}

