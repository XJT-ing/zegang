'use strict';
// Compare experience against the same fixed public job set. Never use a desired title as evidence.
function datedPool(feed,today=new Date(Date.now()+8*3600e3).toISOString().slice(0,10)){
  if(feed?.scope==='practice-v2')return feed.jobs.map(job=>({job,weights:{}}));
  if(!feed||feed.scope!=='public-listings-v1')return [];
  const min=Date.parse(today)-(feed.ttl||14)*86400000;
  return feed.jobs.map((j,i)=>({job:j,weights:feed.model?.rows[i]||{}}))
    .filter(({job:j})=>Date.parse(j.seen)>min&&(!j.end||j.end>=today));
}
function gramCounts(text){
  const chars=Array.from(text.normalize('NFKC').toLowerCase().replace(/[\s|]+/g,' ').trim());
  const counts=new Map();
  for(let i=0;i<chars.length-1;i++)for(let n=2;n<=3&&i+n<=chars.length;n++){
    const key=chars.slice(i,i+n).join('');
    counts.set(key,(counts.get(key)||0)+1);
  }
  for(const [k,v] of counts)counts.set(k,1+Math.log(v));
  return counts;
}
function s4Contribution(counts,weights){
  let sum=0;
  for(const [token,weight] of Object.entries(weights))sum+=weight*(counts.get(token)||0);
  return sum;
}
// A denial may govern a list, but ends when a new explicit subject/action begins.
function resumeClauses(text){
  const negated=/没用|不会|无经验|^没有[。！!\s]*$|没有(?:接触|用|亲自|做|实际|学|使用|掌握|参与|负责|相关|开发|项目|经验)|(?:没有|缺乏|暂无|还没|不具备|无).{0,20}(?:经验|基础|经历|实践|掌握|用过|实操)|不熟|未曾|未用|未使用|未接触|未掌握|不了解|未做|没做|从未|未参与|未负责|没接触|没学过|没使用|不具备|并非我|不是我|不负责|未实际|未独立|不曾(?:用|做)|不懂|还没(?:有|用|做|接触)|并未(?:用|做|接触)|只(?:是)?旁观/;
  const intent=/求职意向|应聘岗位|意向岗位|期望岗位|目标岗位|目标方向|希望从事|想做|期待从事|(?:计划|准备|希望|打算|想要|未来|想)(?:学习|掌握|使用|尝试)|尚在学习|(?:准备|计划|将要|希望|想要|打算)(?:用|做|开发|实现|训练|掌握)/;
  const lines=[],denied=[];
  let nextIsIntent=false;
  for(const raw of text.split(/[\r\n。；;！？]+/)){
    const t=raw.trim();
    if(!t)continue;
    if(/^(?:求职意向|应聘岗位|意向岗位|期望岗位|目标岗位|目标方向)[：:]?$/.test(t)){
      nextIsIntent=true;continue;
    }
    if(nextIsIntent){nextIsIntent=false;continue;}
    if(/@|电话|微信|籍贯|出生|政治面貌|性别|年龄|民族|身份证|1[3-9]\d{9}/.test(t))continue;
    for(const piece of splitOwnership(t)){
      const parts=piece.split(/[，,]/),end=parts.findIndex(p=>negated.test(p)||intent.test(p));
      const positive=(end<0?piece:parts.slice(0,end).join('，')).trim();
      if(positive.length>1)lines.push(positive);
      if(end>=0&&negated.test(parts[end]))denied.push(parts.slice(end).join('，'));
    }
  }
  return {lines,denied};
}
function usableLines(text){return resumeClauses(text).lines;}
const broadTerms=new Set(['电子信息','计算机','专业','沟通能力','定位','调试','机器人','调研','技术文档','分析','标注','采集','报告撰写','项目管理','英语','数据处理','沟通','办公软件','文案','推理','数据整理','跨部门协作','视频','产品需求','项目经历']);
const listLike=t=>(t.match(/[、,，|]/g)||[]).length>=3&&!/我|本人|独立|负责|主导|完成了|提交了|对比了|交付了/.test(t);
function actionLine(t){return splitOwnership(t).some(part=>ownership(part)==='行动');}
const diagnosisAction=/负责|独立|实现|开发|设计|搭建|构建|排查|实施|提出|复现|训练|改进|优化|部署|调试|采集|清洗|撰写|整理|拍摄|制作|运营了|策划了|完成|验证|定位了|联调|使用.{1,30}(?:进行|构建|处理)/;
const diagnosisResult=/复测|验收|交付|上线|发布|落地|对照|对比|基线|消融|验证集|测试集|提升|降低|误差|准确率|召回率|获奖|荣获|[一二三]等奖|第[一二三]名|产出|报告|转化率|[0-9.]+\s*(?:%|％|ms\b|帧|秒|条|份|人次|个样本|组实验|篇)/i;
function resumeParts(text){
  const raw=text.split(/\r?\n/).map(t=>t.trim()).filter(Boolean);
  let active=false,cur=null;
  const blocks=[];
  for(const line of raw){
    const header=line.replace(/[\s：:]/g,'');
    if(/^(?:科研与|科研及|实习与|个人|学术)?(?:项目|科研|竞赛|实习|实践|工作)(?:经历|经验|实践|项目)?$/.test(header)){
      active=true;cur=null;continue;
    }
    if(/^(?:教育背景|教育经历|专业技能|技能特长|技能|获奖情况|奖励|荣誉奖项|自我评价|证书|论文|语言能力|社会实践|求职意向)$/.test(header)){active=false;continue;}
    if(!active)continue;
    const body=/^[•●▪◦◆➢*·\-–—]|^\d+(?:[.、)）]|\s|年|-)|^(?:项目描述|职责|工作内容|项目内容|核心工作|个人贡献|项目成果|技术栈|研究内容|主要工作|成果|负责|使用|参与|本人|独立|我|团队|小组|队友|用(?=[a-zA-Z\s]))/.test(line);
    if(!cur||(!body&&line.length<=52&&!/[。，；]/.test(line)&&!diagnosisAction.test(line.slice(0,2)))){
      cur={title:body?'项目经历 '+(blocks.length+1):clip(line,46),lines:[]};blocks.push(cur);
    }
    cur.lines.push(line);
  }
  const actions=usableLines(text).filter(actionLine);
  if(!blocks.length)for(const t of actions.slice(0,6))blocks.push({title:'经历片段 '+(blocks.length+1),lines:[t]});
  return blocks.slice(0,10).map(b=>{
    const lines=usableLines(b.lines.filter(line=>line!==b.title).join('\n'));
    return projectAnalysis(b.title,lines);
  });
}
// Describe evidence against the eligible pool, with distinct employer counts.
// A single project may support multiple skills. Job counts must be deduplicated.
function capabilityProfile(observed,blocks,stats){
  const items=[];
  for(const [term,match] of observed){
    const market=stats.terms.get(term);
    if(!market)continue;
    if(term==='ROS'&&observed.has('ROS 2')&&match.line===observed.get('ROS 2').line)continue;
    const project=blocks.find(b=>[...b.concrete,...b.waiting].some(e=>e.term===term&&e.line===match.line));
    items.push({...match,...market,project:project?.title||''});
  }
  items.sort((a,b)=>b.companies-a.companies||b.required-a.required||b.jobs-a.jobs||a.term.localeCompare(b.term,'zh'));
  return {jobs:stats.jobs,companies:stats.companies,
    action:items.filter(e=>e.inAction),mention:items.filter(e=>e.kind==='提及'),team:items.filter(e=>e.kind==='分工待核实')};
}
function diagnoseResume(text,feed,prefs={},today){
  const lines=usableLines(text), blocks=resumeParts(text), joined=lines.join('\n');
  const checks=[
    ['教育信息',/本科|学士|硕士|博士|专科|大学|学院/.test(joined),'补充专业、学历和预计毕业时间。'],
    ['项目或实践',!!blocks.length||/项目经历|实习经历|课程设计|竞赛|科研经历/.test(joined),'写一段课程设计、比赛或实习经历。'],
    ['技能或工具',Object.keys(aliases).some(k=>!broadTerms.has(k)&&mentionAt(joined,k)>=0),'把实际用过的工具写到对应项目中。'],
    ['个人贡献',lines.some(actionLine),'区分团队目标和个人负责的部分。'],
    ['结果或验证',lines.some(t=>ownership(t)!=='分工待核实'&&diagnosisResult.test(t)),'补充复测方法、交付物或可核实的结果。']
  ];
  const pool=datedPool(feed,today), degree=['','大专','本科','硕士','博士'].indexOf(prefs.degree);
  const groups=new Map(),history=historySignal(lines,pool);
  const {active:observed,excluded:denied}=personalEvidence(text,new Set(pool.flatMap(x=>usefulTerms(x.job))));
  const found=new Map([...observed].filter(([,e])=>e.weight>0));
  let excluded=0;
  const scores=[];
  for(const {job:j} of pool){
    if((degree>0&&j.degree>degree)||(prefs.days&&j.days>prefs.days)||(prefs.months&&j.months>prefs.months)||(prefs.year&&j.years.length&&!j.years.includes(prefs.year))){
      excluded++;continue;
    }
    const hit=usefulTerms(j).filter(t=>found.has(t));
    const raw=history.values.get(j.id)||0;
    scores.push({j,raw,hit});
  }
  const stats=marketStats(scores.map(x=>x.j));
  const profile=capabilityProfile(observed,blocks,stats);
  const ranked=[...scores].sort((a,b)=>b.raw-a.raw);
  ranked.forEach((r,i)=>r.modelRank=i+1);
  const best=Math.max(0,...scores.map(x=>x.raw));
  for(const row of scores){
    const {j,raw,hit}=row;
    const evidence=skillScore(j,usefulTerms(j),hit.map(t=>found.get(t)),stats,'demand');
    // Prioritize evidence, with the historical experience contribution as a supporting signal.
    row.strength=.65*(evidence.action+evidence.list)/26+.35*(hit.some(t=>found.get(t).inAction)&&best?raw/best:0);
    if(!groups.has(j.category))groups.set(j.category,[]);
    groups.get(j.category).push(row);
  }
  const directions=[];
  for(const [name,rows] of groups){
    rows.sort((a,b)=>b.strength-a.strength);
    const others=new Set(),top=[];
    for(const r of rows)if(!others.has(r.j.company)&&top.length<3){others.add(r.j.company);top.push(r);}
    const sample=top.concat(rows.filter(x=>!top.includes(x))).slice(0,3);
    const keywords=new Map();
    for(const {j} of rows)for(const t of usefulTerms(j))keywords.set(t,(keywords.get(t)||0)+1);
    const order=[...keywords].sort((a,b)=>b[1]-a[1]);
    const specific=t=>!['Python','Linux','Git','Excel','PPT','英语','Java','C++','数据处理','相机'].includes(t);
    const hit=order.filter(([term])=>found.has(term)&&!broadTerms.has(term)&&!(term==='ROS'&&keywords.has('ROS 2')&&found.has('ROS 2')))
      .sort(([a],[b])=>Number(found.get(b).inAction)-Number(found.get(a).inAction)||Number(specific(b))-Number(specific(a)));
    if(!hit.some(([t])=>specific(t))&&hit.length<3)continue;
    const missing=order.filter(([term,n])=>!observed.has(term)&&!denied.has(term)&&!broadTerms.has(term)&&n>=2).slice(0,3);
    const example=rows.find(r=>r.hit.includes(hit[0]?.[0]))||rows.find(r=>r.hit.length);
    if(!example||!hit.length||name==='综合支持'||(hit.length<2&&!hit[0]?.[0]?.match(/机器人感知|嵌入式|数据分析|电路设计|计算机视觉|图像处理|硬件开发|产品运营|人力资源|机器学习|三维重建|视觉算法/)))continue;
    directions.push({name,count:rows.length,companies:new Set(rows.map(x=>x.j.company)).size,
      evidenceJobs:rows.filter(r=>r.hit.length).length,hit:hit.slice(0,5).map(([term,n])=>({term,n,...found.get(term)})),
      missing,example:example.j,modelRank:example.raw>0?example.modelRank:null,score:sample.reduce((s,r)=>s+r.strength,0)/3});
  }
  for(const b of blocks){
    const names=b.concrete.map(t=>t.term);
    const linked=scores.filter(r=>r.hit.some(t=>names.includes(t)));
    b.jobs=linked.length;
    b.relevant=[...new Set(linked.sort((a,b)=>b.strength-a.strength).map(x=>x.j.category))].slice(0,2);
  }
  directions.sort((a,b)=>b.score-a.score);
  return {checks,blocks,profile,extracted:checks.filter(c=>c[1]).length,total:pool.length,excluded,
    directions:directions.slice(0,3),version:feed?.model?.version||''};
}
