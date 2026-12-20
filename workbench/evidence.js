'use strict';
// Evidence is scoped to clauses and the jobs the student chose. No generated facts.
const roles = [
 ['机器人与定位',/机械臂|机器人|智能小车|标定|定位|传感|相机|ROS|SLAM|RGB-D|点云|坐标|导航/i,'选一次标定或联调，说明输入和输出、自己改过的环节，以及怎样复测偏差。'],
 ['图像与模型',/视觉|图像|OpenCV|YOLO|PyTorch|训练|模型|算法|检测|三维|3DGS|渲染|CUDA/i,'写清用的样本、基线和评价方法。有没有一类失败样本让你调整了方案？'],
 ['嵌入式开发',/单片机|嵌入式|开发板|硬件|串口|UART|PWM|驱动|中断|PCB|电路|示波器|固件/i,'选一个具体故障，说清测量工具、改动和复测结果。'],
 ['数据与运营',/分析|指标|SQL|调研|用户|市场|运营|活动|报表|Excel|可视化/i,'写出数据范围、口径、个人处理步骤和这次分析支持的决定。'],
 ['工程交付',/开发|测试|后端|软件|接口|代码|部署|脚本|调试/,'举一个可复现的问题，说明你改了什么、如何验证以及交付了什么。']
];
const teamOnly=/团队|队友|同学负责|小组|项目组|我们|配合他人|协助|共同完成|参与了?/;
const individual=/我(?!们)|本人|独自|独立|个人(?:负责|承担|实现|贡献)|由我|自己|亲自/;
function ownership(t){
  const v=t.replace(/^[\s•*·▪●\-–—]+/,'');
  if(!v||listLike(v)||/^(?:熟悉|了解|技能|掌握|精通|技术栈|学习|课程|兴趣|计划|打算|正在学|拟用|想学)/.test(v))return '提及';
  if(teamOnly.test(v)&&!individual.test(v))return '分工待核实';
  if(/(?:算法|系统|平台|应用|软件|方案|模块|程序|硬件|项目)(?:开发|设计|研究|训练|复现)$/.test(v)&&!individual.test(v)&&!/^负责/.test(v))return '提及';
  if(!diagnosisAction.test(v)&&!/(?:编写|实现了|修复|标定了|测量|编程|重构|对比了|实现|接入|完成了|部署了|封装|提取了|移植|构建|实现|设计了|交付|撰写了|策划了|验证了|联调)/.test(v))return '提及';
  return '行动';
}
function splitOwnership(t){
  return t.split(/[,，](?=\s*(?:我(?!们)|本人|个人负责|队友|团队|我们|项目组|小组|同学负责|由我|他人))/);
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
function projectAnalysis(title,lines){
  const joined=lines.join('\n'), relevant=Object.keys(aliases).filter(t=>!broadTerms.has(t));
  const evidence=[...termEvidence(lines,relevant).values()];
  const concrete=evidence.filter(x=>x.inAction), waiting=evidence.filter(x=>!x.inAction);
  const actions=lines.flatMap(splitOwnership).filter(x=>ownership(x)==='行动');
  const group=lines.some(x=>x.match(teamOnly));
  const outcome=lines.find(t=>diagnosisResult.test(t));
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
function evidenceRank(result,{resume,preferences:p}){
  if(p.source!=='market'||(p.strategy&&p.strategy!=='default'))return result;
  const terms=new Set(result.jobs.flatMap(usefulTerms));
  const base=termEvidence(usableLines(resume),terms);
  for(const j of result.jobs){
    const keys=usefulTerms(j);
    const extra=(p.facts||[]).filter(f=>f.id===j.id).map(f=>f.text);
    const added=extra.length?termEvidence(usableLines(extra.join('\n')),keys):new Map();
    const weight=t=>j.required?.includes(t)?1.4:j.bonus?.includes(t)?0.6:1;
    const ev=keys.map(t=>((added.get(t)?.weight||0)>(base.get(t)?.weight||0)?added.get(t):base.get(t))).filter(Boolean);
    j.supported=ev.filter(t=>t.inAction).map(t=>t.term);
    j.mentioned=ev.filter(t=>t.kind==='提及').map(t=>t.term);
    j.unclear=ev.filter(t=>t.kind==='分工待核实').map(t=>t.term);
    j.matched=[...j.supported,...j.mentioned];
    j.requirementCount=keys.length;
    j.missing=keys.filter(t=>!j.matched.includes(t));
    j.evidence=[...new Set(ev.filter(t=>t.weight>0).sort((a,b)=>b.weight-a.weight).map(t=>t.line))].slice(0,4);
    j.reasons=j.reasons.filter(t=>!t.startsWith('经历提到 '));
    if(j.supported.length)j.reasons.push('行动证据 '+j.supported.slice(0,4).join('、'));
    if(j.mentioned.length)j.reasons.push('仅提及 '+j.mentioned.slice(0,3).join('、'));
    if(j.unclear.length)j.reasons.push('分工待核实 '+j.unclear.slice(0,3).join('、'));
    const n=ev.reduce((sum,t)=>sum+weight(t.term)*t.weight,0);
    const max=keys.reduce((sum,t)=>sum+weight(t),0);
    const bonus=15*Math.min(1,n/4)+9*(max?n/max:0);
    j.score=+(j.baseScore+(j.penalty??1)*bonus).toFixed(2);
  }
  const tier=j=>j.conditions.status==='已过期'?2:Number(j.conditions.status==='条件冲突');
  result.jobs.sort((a,b)=>tier(a)-tier(b)||b.score-a.score||Number(b.detail)-Number(a.detail)||
    (b.published||'').localeCompare(a.published||'')||a.id.localeCompare(b.id));
  return result;
}
function askForEvidence(jobs,resume){
  if(!resume||!jobs.every(j=>j.source==='market'&&Array.isArray(j.supported)))return questions(jobs);
  const blocks=resumeParts(resume);
  const map=new Map();
  for(const j of jobs){
    const keys=usefulTerms(j).filter(term=>!j.supported.includes(term));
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
    const priority=scope.length*10+(b?2:0)+scope.reduce((sum,j)=>sum+(j.required?.includes(term)?3:0)+
      (j.unclear.includes(term)?4:j.mentioned.includes(term)?2:0)-(j.bonus?.includes(term)?2:0),0);
    return {term,scope,b,priority};
  }).sort((a,b)=>b.priority-a.priority);
  function prompt(term,scope,b,label,review=false){
    const project=b?.title||'';
    const part=project?'在「'+project+'」中，':'在你做过的项目里，';
    const unclear=scope.some(j=>j.unclear.includes(term));
    const text=!term?'你能举一件与岗位任务相关、由你亲自完成的事吗？':
      review?part+'你如何验证 '+term+' 相关工作的效果？':
      unclear?part+term+' 这一部分由谁完成？你具体负责了什么？':
      part+'你亲自用过 '+term+' 吗？如果用过，做了什么具体改动？';
    const tip=roles.find(([_,rx])=>rx.test(term+' '+scope.map(j=>j.title).join(' ')))?.[2];
    return {term,scope,project,label,question:text,excerpt:b?.excerpt||'',
      hint:(tip||'可以说说处理步骤、交付物或如何验证。')+' 没做过可跳过，回答只用于勾选的岗位。'};
  }
  let common=topics.find(t=>t.scope.length>1);
  if(!common){
    const known=[...new Set(jobs.flatMap(j=>j.supported))].map(term=>({term,scope:jobs.filter(j=>j.supported.includes(term))}))
      .filter(t=>t.scope.length>1).sort((a,b)=>b.scope.length-a.scope.length);
    if(known[0])common={...known[0],review:true,b:findBlock(known[0].term,known[0].scope)};
  }
  const tasks=[];
  if(common)tasks.push(prompt(common.term,common.scope,common.b,common.review?'共同验证方法':'共同待核实能力',common.review));
  for(const j of jobs){
    const gap=topics.find(x=>x!==common&&x.scope.includes(j));
    const term=gap?.term||j.supported.find(t=>t!==common?.term)||'';
    if(common&&!term)continue;
    tasks.push(prompt(term,[j],findBlock(term,[j]),clip(j.title,28),!gap));
  }
  return tasks;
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
