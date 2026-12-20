'use strict';
// Evidence is scoped to clauses and the jobs the student chose. No generated facts.
const roles = [
 ['机器人与定位',/机械臂|机器人|智能小车|标定|定位|传感|相机|ROS|SLAM|RGB-D|点云|坐标|导航/i,'选一次标定或联调，说明输入和输出、自己改过的环节，以及怎样复测偏差。'],
 ['图像与模型',/视觉|图像|OpenCV|YOLO|PyTorch|训练|模型|算法|检测|三维|3DGS|渲染|CUDA/i,'写清用的样本、基线和评价方法。有没有一类失败样本让你调整了方案？'],
 ['嵌入式开发',/单片机|嵌入式|开发板|硬件|串口|UART|PWM|驱动|中断|PCB|电路|示波器|固件/i,'选一个具体故障，说清测量工具、改动和复测结果。'],
 ['数据与运营',/分析|指标|SQL|调研|用户|市场|运营|活动|报表|Excel|可视化/i,'写出数据范围、口径、个人处理步骤和这次分析支持的决定。'],
 ['工程交付',/开发|测试|后端|软件|接口|代码|部署|脚本|调试/,'举一个可复现的问题，说明你改了什么、如何验证以及交付了什么。']
];
const teamOnly=/团队|队友|同学负责|小组|项目组|我们|配合他人|协助|共同完成|参与了?|同事负责|其他成员|组员负责|他人负责/;
const individual=/我(?!们)|本人|独自|独立|个人(?:负责|承担|实现|贡献)|由我|自己|亲自/;
function ownership(t){
  const v=t.replace(/^[\s•*·▪●\-–—]+/,'');
  if(!v||listLike(v)||/^(?:熟悉|了解|技能|掌握|精通|技术栈|学习|课程|兴趣|计划|打算|正在学|拟用|想学)/.test(v))return '提及';
  if(/由(?:队友|同学|团队|组员|同事|他人)|交给(?:队友|同学|团队|组员)|^(?:我们|团队|项目组|小组|队友|同学|同事|其他成员)/.test(v)&&!/(?:本人|我(?!们))(?:负责|实际|承担|独立|亲自)/.test(v))return '分工待核实';
  if(!individual.test(v)&&!/^(?:负责|编写|完成|设计|实现|开发|用|使用|基于|通过|进行|搭建|主导|复现|调试|训练)/.test(v)&&
     /^(?:[\w+# ./-]{1,20}(?:开发|设计|训练|工具|编程|操作|实验|调试|处理|基础|学习)[、，, ]*)+$/i.test(v))return '提及';
  if(/^(?:我|本人)?(?:参与|协助|配合)/.test(v)&&!/(?:独立|亲自|我负责|本人负责|个人负责|我完成)/.test(v))return '分工待核实';
  if(teamOnly.test(v)&&!individual.test(v))return '分工待核实';
  if(/(?:我|本人|独立|亲自)(?:曾|主要|实际)?(?:使用|用|通过|基于|利用|借助).{1,65}(?:处理|联调|校准|标定|识别|绘制|排查|评估|对比|检验|分析|提取|检测|搭建|做|写|计算|采样|去重|测试|控制|统计|复测|管理|筛选|制作)/.test(v))return '行动';
  if(/(?:算法|系统|平台|应用|软件|方案|模块|程序|硬件|项目)(?:开发|设计|研究|训练|复现)$/.test(v)&&!individual.test(v)&&!/^负责/.test(v))return '提及';
  if(!diagnosisAction.test(v)&&!/(?:编写|实现了|修复|标定了|测量|编程|重构|对比了|实现|接入|完成了|部署了|封装|提取了|移植|构建|实现|设计了|交付|撰写了|策划了|验证了|联调)/.test(v))return '提及';
  return '行动';
}
function splitOwnership(t){
  return t.split(/[,，](?=\s*(?:但(?:是)?|而|不过|其中|实际(?:上)?|后来|然而|同时|另(?:外)?)?\s*(?:我|本人|个人负责|队友|团队|项目组|小组|同学负责|同事负责|组员负责|其他成员|由我|由队友|他人|独立|亲自|[^，,]{1,20}由(?:同学|团队|队友|组员|他人|同事)))/).map(x=>x.trim());
}
function termEvidence(lines,terms){
  const byTerm=new Map();
  const parts=lines.flatMap(splitOwnership).map(t=>({line:t,kind:ownership(t),flat:norm(t)}));
  for(const term of terms){
    const variants=aliases[term]||[norm(term)];
    for(const part of parts){
      if(!variants.some(v=>part.flat.includes(v))||mentionAt(part.flat,term)<0)continue;
      const inAction=part.kind==='行动';
      const weight=inAction?1:part.kind==='分工待核实'?0:.4;
      if(!byTerm.has(term)||byTerm.get(term).weight<weight)
        byTerm.set(term,{term,inAction,weight,kind:part.kind,line:clip(part.line,135)});
      if(inAction)break;
    }
  }
  return byTerm;
}
function personalEvidence(text,terms){
  const {lines,denied}=resumeClauses(text);
  const active=termEvidence(lines,terms),excluded=termEvidence(denied,terms);
  for(const [term] of excluded)if(!active.get(term)?.inAction)active.delete(term);
  return {lines,active,excluded};
}
function projectAnalysis(title,lines){
  const joined=lines.join('\n'), relevant=Object.keys(aliases).filter(t=>!broadTerms.has(t));
  const evidence=[...termEvidence(lines,relevant).values()];
  const concrete=evidence.filter(x=>x.inAction), waiting=evidence.filter(x=>!x.inAction);
  const actions=lines.flatMap(splitOwnership).filter(x=>ownership(x)==='行动');
  const group=lines.some(x=>x.match(teamOnly));
  const outcome=lines.flatMap(splitOwnership).find(t=>ownership(t)!=='分工待核实'&&diagnosisResult.test(t));
  const area=roles.find(([_,test])=>test.test(title+' '+joined));
  const skill=waiting[0]?.term;
  const prompt=!actions.length?(group?'请把团队成果和你本人负责的部分分开。':'你亲自负责哪个环节？')+
        (skill?'具体用 '+skill+' 改动过什么？':'写清工具、输入和自己的改动。'):
        !outcome?(area?.[2]||followup(actions[0])):
        group?'哪项结果可以归因于你负责的模块？团队成果请注明分工。':
        '核对结果的来源和测试条件，说明自己的改动是怎样验证的。';
  return {title,lines,action:!!actions.length,result:!!outcome,excerpt:clip(actions[0]||lines[0]||'',130),
    proof:outcome?clip(outcome,120):'',group,domain:area?.[0]||'',prompt,concrete,waiting};
}
function usefulTerms(j){
  const all=[...new Set(j.skills||[...j.matched,...j.missing])];
  return all.filter(t=>!broadTerms.has(t)&&!(t==='ROS'&&all.includes('ROS 2'))&&!(t==='模型评测'&&all.includes('模型评估')));
}
// Statistics are always computed from a fixed set of jobs, never the user's
// answers. A term counts once per posting and once per employer.
function marketStats(jobs){
  const employers=new Set(),terms=new Map();
  for(const job of jobs){
    const company=job.company||job.id;
    employers.add(company);
    for(const t of usefulTerms(job)){
      if(!terms.has(t))terms.set(t,{jobs:0,companies:new Set(),required:0,bonus:0});
      const s=terms.get(t);
      s.jobs++;s.companies.add(company);
      if(job.required?.includes(t))s.required++;
      else if(job.bonus?.includes(t))s.bonus++;
    }
  }
  for(const stat of terms.values()){
    const idf=(n,df)=>Math.log((n+1)/(df+1))/Math.log(n+1);
    stat.weight=.55+.85*idf(jobs.length,stat.jobs)+.6*idf(employers.size,stat.companies.size);
    stat.companies=stat.companies.size;
  }
  return {jobs:jobs.length,companies:employers.size,terms};
}
function needWeight(job,t){
  return job.required?.includes(t)?1.4:job.bonus?.includes(t)?0.6:1;
}
function historySignal(lines,pool){
  // S4 is a fixed projection. Only individual actions enter the query.
  // Use the same denominator for every job and every scoped answer variant.
  const actions=[...new Set(lines.flatMap(splitOwnership).filter(t=>ownership(t)==='行动'))];
  const values=new Map();
  let best=0;
  if(actions.length){
    const counts=gramCounts(actions.join(' '));
    for(const {job,weights} of pool){
      const value=Math.max(0,s4Contribution(counts,weights));
      if(value>0){values.set(job.id,value);best=Math.max(best,value);}
    }
  }
  return {values,best};
}
function skillScore(job,keys,ev,stats,method,history){
  const weight=t=>needWeight(job,t)*(['demand','fusion'].includes(method)?stats.terms.get(t)?.weight||1:1);
  const total=keys.reduce((n,t)=>n+weight(t),0);
  let strong=0,listed=0;
  for(const e of ev){
    const w=weight(e.term);
    if(e.inAction)strong+=w;
    else if(e.kind==='提及')listed+=w;
  }
  if(method==='baseline'){
    const n=strong+.4*listed;
    return {action:15*Math.min(1,n/4)+9*(total?n/total:0),list:0,history:0};
  }
  // Keep listing skills useful for exploration but do not let a long list
  // outweigh a concrete task. Smooth the coverage reward for one-word JDs.
  return {
    action:15*Math.min(1,strong/4)+9*strong/(total+2),
    list:Math.min(2,listed*.65),
    history:method==='fusion'&&strong&&history.best?4*(history.values.get(job.id)||0)/history.best:0
  };
}
function evidenceRank(result,{resume,preferences:p},feed=globalThis.DEMO_FEED,method=p.withHistory?'fusion':'demand'){
  if(p.source!=='market'||(p.strategy&&p.strategy!=='default'))return result;
  const pool=datedPool(feed), stats=marketStats(pool.map(x=>x.job));
  const terms=new Set(result.jobs.flatMap(usefulTerms));
  const {lines,active:base,excluded}=personalEvidence(resume,terms);
  const history=method==='fusion'?historySignal(lines,pool):null;
  result.withHistory=method==='fusion';
  for(const j of result.jobs){
    const keys=usefulTerms(j);
    const extra=(p.facts||[]).filter(f=>f.id===j.id).map(f=>f.text);
    const added=extra.length?personalEvidence(extra.join('\n'),keys).active:new Map();
    // An opted-in follow-up has to add an action, not just another keyword.
    if(method!=='baseline')for(const [term,item] of added)if(!item.inAction)added.delete(term);
    const ev=keys.map(t=>((added.get(t)?.weight||0)>(base.get(t)?.weight||0)?added.get(t):base.get(t))).filter(Boolean);
    j.supported=ev.filter(t=>t.inAction).map(t=>t.term);
    j.mentioned=ev.filter(t=>t.kind==='提及').map(t=>t.term);
    j.unclear=ev.filter(t=>t.kind==='分工待核实').map(t=>t.term);
    j.declined=keys.filter(t=>excluded.has(t)&&!base.has(t)&&!added.has(t));
    j.matched=[...j.supported,...j.mentioned];
    j.requirementCount=keys.length;
    j.proof=ev.map(e=>({...e,need:j.required?.includes(e.term)?'要求':j.bonus?.includes(e.term)?'加分':'工作线索',
      frequency:stats.terms.get(e.term)?.companies||0}));
    j.missing=keys.filter(t=>!j.matched.includes(t));
    j.unseen=j.missing.filter(t=>!j.declined.includes(t)&&!j.unclear.includes(t));
    j.evidence=[...new Set(ev.filter(t=>t.weight>0).sort((a,b)=>b.weight-a.weight).map(t=>t.line))].slice(0,4);
    j.reasons=j.reasons.filter(t=>!t.startsWith('经历提到 '));
    if(j.supported.length)j.reasons.push('行动证据 '+j.supported.slice(0,4).join('、'));
    if(j.mentioned.length)j.reasons.push('仅提及 '+j.mentioned.slice(0,3).join('、'));
    if(j.unclear.length)j.reasons.push('分工待核实 '+j.unclear.slice(0,3).join('、'));
    const parts=skillScore(j,keys,ev,stats,method,history);
    const factor=j.penalty??1;
    j.breakdown={base:j.baseScore,action:factor*parts.action,list:factor*parts.list,history:factor*parts.history};
    j.score=+Object.values(j.breakdown).reduce((n,v)=>n+v,0).toFixed(2);
  }
  const tier=j=>j.conditions.status==='已过期'?2:Number(j.conditions.status==='条件冲突');
  result.jobs.sort((a,b)=>tier(a)-tier(b)||b.score-a.score||Number(b.detail)-Number(a.detail)||
    (b.published||'').localeCompare(a.published||'')||a.id.localeCompare(b.id));
  return result;
}
function askForEvidence(jobs,resume,feed=globalThis.DEMO_FEED){
  if(!resume||!jobs.every(j=>j.source==='market'&&Array.isArray(j.supported)))return questions(jobs);
  const blocks=resumeParts(resume);
  const stats=marketStats(datedPool(feed).map(x=>x.job));
  const map=new Map();
  for(const j of jobs){
    const keys=usefulTerms(j).filter(term=>!j.supported.includes(term)&&!j.declined?.includes(term));
    for(const term of keys){
      if(!map.has(term))map.set(term,[]);
      map.get(term).push(j);
    }
  }
  function findBlock(term,scope){
    const vocab=[...new Set(scope.flatMap(usefulTerms))];
    const subjects=roles.filter(([_,rx])=>rx.test(term+' '+scope.map(j=>j.title).join(' ')));
    const rated=blocks.map(b=>{
      const text=[b.title,...b.lines].join(' ');
      return {b,n:(term&&mentionAt(text,term)>=0?12:0)+
                vocab.filter(t=>mentionAt(text,t)>=0).length*2+Number(subjects.some(([_,rx])=>rx.test(text)))};
    }).filter(x=>x.n>0).sort((a,b)=>b.n-a.n);
    return rated[0]?.b;
  }
  const topics=[...map].map(([term,scope])=>{
    const b=findBlock(term,scope);
    // Estimate extra action coverage if this specific gap were confirmed.
    // This is only a question-selection heuristic. No such evidence is stored.
    const priority=scope.length*8+(b?2:0)+scope.reduce((sum,j)=>{
      const keys=usefulTerms(j),actual=j.proof||[];
      const action=ev=>skillScore(j,keys,ev,stats,'demand').action;
      const gain=action([...actual,{term,inAction:true}])-action(actual);
      const trace=j.unclear.includes(term)?5:j.mentioned.includes(term)?3:0;
      return sum+2*(needWeight(j,term)-1)+trace+Math.min(3,gain);
    },0);
    return {term,scope,b,priority};
  }).sort((a,b)=>b.priority-a.priority);
  function prompt(term,scope,b,label,review=false){
    const project=b?.title||'';
    const part=project?'回想「'+project+'」，':'在你做过的项目里，';
    const unclear=scope.some(j=>j.unclear.includes(term));
    const mentioned=scope.some(j=>j.mentioned.includes(term));
    const text=!term?'你能举一件与岗位任务相关、由你亲自完成的事吗？':
      review?part+'你如何验证 '+term+' 相关工作的效果？':
      unclear?part+term+' 这一部分由谁完成？你具体负责了什么？':
      mentioned?part+'你在哪里实际用到了 '+term+'？讲一个自己解决的问题。':
      part+'你亲自用过 '+term+' 吗？如果用过，做了什么具体改动？';
    const required=scope.filter(j=>j.required?.includes(term)).length;
    const reason=review?'已有行动，建议补验证方式':unclear?'团队分工还不明确':mentioned?'只看到技能名称':'没有找到对应行动';
    const seen=stats.terms.get(term)?.companies;
    const proof=b&&term?[...b.waiting,...b.concrete].find(x=>x.term===term):null;
    const tip=roles.find(([_,rx])=>rx.test(term))?.[2]||
      roles.find(([_,rx])=>rx.test(scope.map(j=>j.title).join(' ')))?.[2];
    return {term,scope,project,label,question:text,excerpt:proof?.line||b?.excerpt||'',
      hint:(term?reason+'。'+scope.length+' 个岗位提到，其中 '+required+' 个列在要求里。':'')+
        (seen?'本批有 '+seen+' 家企业提到这项技能。':'')+(tip||'可以说说处理步骤、交付物或如何验证。')+' 没做过可跳过，回答仅用于勾选的岗位。'};
  }
  // Plan at most four questions. A shared topic must never be asked again
  // once per employer. Give each uncovered job a turn before reusing its scope.
  const tasks=[],covered=new Set(),used=new Set();
  const add=(term,scope,b,review=false)=>{
    if(tasks.length>=Math.min(4,jobs.length+1)||term&&used.has(term))return;
    const label=scope.length>1?(review?'共同验证方法':'共同待核实能力'):clip(scope[0].title,28);
    tasks.push(prompt(term,scope,b,label,review));
    if(term)used.add(term);
    scope.forEach(j=>covered.add(j.id));
  };
  const common=topics.find(t=>t.scope.length>1);
  if(common)add(common.term,common.scope,common.b);
  else{
    const shared=[...new Set(jobs.flatMap(j=>j.supported))].map(term=>({term,scope:jobs.filter(j=>j.supported.includes(term))}))
      .filter(t=>t.scope.length>1).sort((a,b)=>b.scope.length-a.scope.length)[0];
    if(shared)add(shared.term,shared.scope,findBlock(shared.term,shared.scope),true);
  }
  for(const j of jobs){
    if(covered.has(j.id))continue;
    const gap=topics.find(t=>!used.has(t.term)&&t.scope.includes(j));
    if(gap)add(gap.term,gap.scope,gap.b);
    else{
      const term=j.supported.find(t=>!used.has(t))||'';
      add(term,[j],findBlock(term,[j]),!!term);
    }
  }
  const next=topics.find(t=>!used.has(t.term)&&(t.scope.length>1||
    t.scope.some(j=>j.unclear.includes(t.term)||j.mentioned.includes(t.term)||j.required?.includes(t.term))));
  if(next)add(next.term,next.scope,next.b);
  return tasks;
}
function assessReply(action,result,term){
  const {lines,denied}=resumeClauses(action);
  const clean=lines.filter(actionLine),signal=term?termEvidence(lines,[term]).get(term):null;
  const negative=!!term&&denied.some(t=>mentionAt(t,term)>=0)&&!signal?.inAction;
  const team=signal?.kind==='分工待核实'||!clean.length&&lines.some(t=>ownership(t)==='分工待核实');
  const proof=usableLines(action+'。'+result).some(t=>ownership(t)!=='分工待核实'&&diagnosisResult.test(t));
  const hint=negative?'已识别到否定表述，不计为这项能力。可以跳过，或写自己实际做的另一件事。':
    team?'还没分清团队和个人贡献。你本人交付了什么，哪一步由别人完成？':
    !clean.length?'试着写出个人动作，例如用什么工具处理了什么问题。':
    term&&!signal?.inAction?'已读到个人行动，但还不能确认与 '+term+' 的关系。确实用过再写明。':
    proof?'已写出行动和验证线索，请核对结果属于自己还是团队。':followup(action);
  return {hint,hasAction:!!clean.length,proof,team,negative,enable:!!clean.length&&!negative&&!team};
}
function measureImpact(before,after,ids){
  const tally=(job)=>job?.supported?.length||0;
  return ids.map(id=>{
    const i=before.findIndex(j=>j.id===id), k=after.findIndex(j=>j.id===id);
    if(i<0||k<0)return {id,comparable:false};
    const a=before[i],b=after[k];
    const ties=(list,q)=>list.filter(x=>x.score===q.score&&x.conditions?.status===q.conditions?.status).length;
    return {id,comparable:true,beforeTies:ties(before,a),afterTies:ties(after,b),oldRank:i+1,rank:k+1,move:i-k,old:tally(a),now:tally(b),total:a.requirementCount||0,
      score:+(b.score-a.score).toFixed(2),added:(b.supported||b.matched).filter(t=>!(a.supported||a.matched).includes(t)),
      conflict:b.conditions?.status==='条件冲突'};
  });
}
