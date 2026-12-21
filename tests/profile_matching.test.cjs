'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const path=require('node:path');
const {runtime}=require('../tools/study_contributions.cjs');
const {metrics}=require('../tools/study_matching.cjs');
const ctx=runtime(path.join(__dirname,'../择岗.html')),feed=ctx.DEMO_FEED;
test('fixed research data stays independent of the live job list',()=>{
  const file=path.join(__dirname,'../择岗.html');
  const fixed=runtime(file,true).DEMO_FEED;
  assert.equal(fixed.version,'76003ddc8ae5');
  assert.equal(fixed.jobs.length,413);
  assert.equal(fixed.model.rows.length,fixed.jobs.length);
  fixed.jobs.pop();
  assert.equal(runtime(file,true).DEMO_FEED.jobs.length,413);
  assert.equal(runtime(file).DEMO_FEED.jobs.length,feed.jobs.length);
});
const cv='专业技能\nExcel、SQL、OpenCV、PyTorch、Python\n项目经历\n订单检查\n• 我使用 SQL 清洗订单，复查重复记录。\n机器人感知\n• 我用 OpenCV 做图像处理，模型由队友用 CUDA 训练。\n• 我没用过 Linux，但我负责用 Python 标定相机。';
async function rank(resume,overrides={}){
  const body={resume,preferences:{source:'market',mode:'smart',...overrides},imported:[]};
  return ctx.evidenceRank(await ctx.ZeGangDemo('search',body),body,feed).jobs;
}
function job(id,skills,required=skills){
  return {id,company:'示例',title:'实习',source:'market',skills,required,bonus:[],matched:[],mentioned:[],supported:[],unclear:[],declined:[]};
}

test('preserve new subject after a denial, distinguish team and list from action',()=>{
  const report=ctx.diagnoseResume(cv,feed,{},feed.as_of),p=report.profile;
  assert.equal(p.jobs,ctx.datedPool(feed,feed.as_of).length);
  assert.equal(p.companies,new Set(feed.jobs.map(j=>j.company)).size);
  for(const key of ['Python','OpenCV']){
    const entry=p.action.find(t=>t.term===key);
    assert.equal(entry.project,'机器人感知');
    assert.equal(entry.companies,new Set(feed.jobs.filter(j=>j.skills.includes(key)).map(j=>j.company)).size);
  }
  assert(p.team.some(t=>t.term==='CUDA'));
  assert(p.mention.some(t=>t.term==='PyTorch'));
  assert(!p.action.some(t=>['Linux','CUDA','PyTorch'].includes(t.term)));
  assert(!report.blocks[1].concrete.some(e=>e.term==='CUDA'));
  const evidence=ctx.personalEvidence('技能清单 SQL、Java\n我没有 SQL 基础，但我用 Python 做数据分析。我计划学习 Java。',['Python','SQL','Java']);
  assert(evidence.active.get('Python').inAction&&!evidence.active.has('SQL'));
  assert(!evidence.active.get('Java').inAction);
  assert.equal(ctx.ownership('Python 开发'),'提及');
  assert.equal(ctx.ownership('我参与了团队模型训练'),'分工待核实');
});
test('frequency counts are deduplicated; constraints and expired snapshots change the portrait',()=>{
  const x=job('x',['CUDA','CUDA','Python']),y=job('y',['Python']),z={...y,id:'z',company:'第二家'};
  const stats=ctx.marketStats([x,y,z]);
  assert.equal(stats.terms.get('CUDA').jobs,1);
  assert.equal(stats.terms.get('Python').companies,2);
  assert(stats.terms.get('CUDA').weight>stats.terms.get('Python').weight);
  const r=ctx.diagnoseResume(cv,feed,{degree:'本科',days:2},feed.as_of);
  assert.equal(r.profile.jobs,r.total-r.excluded);
  assert.equal(ctx.diagnoseResume(cv,feed,{},'2100-01-01').profile.action.length,0);
});
test('bounded lists, projected actions only, exact score decomposition and hard tiers',async()=>{
  const list=await rank('技能清单 Python、Excel、PyTorch、C++、Linux、SQL、Git、OpenCV',{withHistory:true});
  assert(list.every(j=>!j.breakdown.history&&j.breakdown.list<=2&&j.breakdown.action===0));
  const prefs={degree:'本科',days:2,year:2028,months:2,withHistory:true};
  const rows=await rank(cv,prefs);
  assert(rows.some(j=>j.supported.length&&j.breakdown.history>0));
  assert(rows.every(j=>j.breakdown.history>=0&&j.breakdown.history<=4));
  for(const j of rows)assert.equal(+Object.values(j.breakdown).reduce((s,x)=>s+x,0).toFixed(2),j.score);
  const start=rows.findIndex(j=>j.conflict);
  assert(start>0&&rows.slice(start).every(j=>j.conflict));
  const strict=await rank(cv,{...prefs,mode:'strict'});
  assert(strict.length&&strict.every(j=>!j.conflict));
});
test('shared gaps appear once, explicit denials are skipped, vague answers are held for review',()=>{
  const jobs=['a','b','c'].map(id=>({...job(id,['CUDA','SQL','Linux']),declined:['Linux'],unclear:['CUDA']}));
  const q=ctx.askForEvidence(jobs,cv,feed);
  assert.equal(q[0].term,'CUDA');
  assert(q[0].excerpt.includes('队友')&&q[0].question.includes('机器人感知'));
  assert.equal(new Set(q.map(x=>x.term)).size,q.length);
  assert(q.every(x=>x.scope.length===3&&x.term!=='Linux'));
  assert(!ctx.assessReply('团队实现了 CUDA 开发','','CUDA').enable);
  assert(!ctx.assessReply('熟悉 CUDA','','CUDA').enable);
  assert(!ctx.assessReply('我没用过 CUDA，我负责数据清洗','','CUDA').enable);
  assert(ctx.assessReply('我独立用 CUDA 实现算子。','在测试集复测误差。','CUDA').proof);
});
test('a single answer never changes other jobs or rewards bare mentions',async()=>{
  const rows=await rank('我负责标定相机。',{withHistory:true});
  const target=rows.find(j=>j.skills.includes('Python'));
  const apply=text=>rank('我负责标定相机。',{withHistory:true,facts:[{id:target.id,text}]});
  for(const text of ['技能清单 Python','团队用 Python 开发脚本','我没用过 Python']){
    const result=await apply(text);
    assert.deepEqual(result.map(j=>[j.id,j.score]),rows.map(j=>[j.id,j.score]));
  }
  const changed=await apply('我用 Python 编写测试脚本。');
  const byId=new Map(changed.map(j=>[j.id,j]));
  assert(byId.get(target.id).score>target.score);
  for(const j of rows)if(j.id!==target.id)assert.equal(byId.get(j.id).score,j.score);
});
test('draft per job preserves original facts, order of proficiency groups and user-selected insertion',()=>{
  const make=t=>({...job(t,[t]),supported:[t],matched:[t]});
  const vision=ctx.organizeDraft(cv,make('OpenCV')),sql=ctx.organizeDraft(cv,make('SQL'));
  assert(vision.text.startsWith('专业技能\nOpenCV、')&&vision.text.includes('项目经历\n机器人感知'));
  assert(sql.text.includes('项目经历\n订单检查')&&sql.text.startsWith('专业技能\nSQL、'));
  const levels='专业技能：精通 SQL、了解 OpenCV';
  assert.equal(ctx.organizeDraft(levels,make('OpenCV')).text,levels);
  const anchor=ctx.bulletLines(vision.text)[0],text='我用 OpenCV 实现标定并复测。';
  const item={text:vision.text,job:make('OpenCV'),facts:[{enabled:true,anchor,text,after:true}]};
  const out=ctx.buildVersion(item);
  assert(out.text.includes(anchor+'\n• '+text));
  assert(ctx.draftCoverage(out,item.job).proof);
  assert(!sql.text.includes(text)&&!cv.includes(text));
  assert.throws(()=>ctx.buildVersion({...item,text:item.text.replace(anchor,'已编辑')}));
});
test('unbulleted imported project paragraphs stay with their own titles and dates',()=>{
  const source='项目经历\n活动分析\n2025 年\n我使用 SQL 清洗活动记录。\n相机联调\n2026 年\n我用 OpenCV 实现了相机标定。\n专业技能\nSQL、OpenCV';
  const j={...job('cv',['OpenCV']),supported:['OpenCV'],matched:['OpenCV']};
  const out=ctx.organizeDraft(source,j);
  assert(out.text.startsWith('项目经历\n相机联调\n2026 年\n我用 OpenCV 实现了相机标定。\n活动分析\n2025 年'));
  assert.equal(ctx.bulletLines(out.text).length,2);
  assert.equal(source.split('\n').length,out.text.split('\n').length);
});
test('evaluation averages tied relevance at the fifth place',()=>{
  const rows=Array.from({length:10},(_,i)=>({score:1,company:'公司',good:i%2===0}));
  assert.equal(metrics(rows,j=>j.good).ndcg,.5);
  assert.equal(metrics(rows.reverse(),j=>j.good).precision,.5);
  assert.equal(metrics(rows,()=>false),null);
});
