'use strict';
// Deterministic counterfactual exercise. Does not estimate preferences or hiring outcomes.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const root=path.join(__dirname,'..');
const cases=[
 ['机器人与感知','C++','我负责用 ROS 2 联调传感器，记录异常时间。','我独立用 C++ 实现了时间戳对齐，逐帧检查输出。'],
 ['视觉与影像','PyTorch','我用 OpenCV 实现图像校正。','我用 PyTorch 训练了分类器，对比不同采样方案。'],
 ['硬件与嵌入式','示波器','我负责绘制原理图。','我用示波器排查了电源纹波，并在更换滤波电容后复测。'],
 ['数据分析','SQL','我负责用 Python 清洗门店订单。','我用 SQL 实现订单去重，抽查重复订单。'],
 ['软件与测试','测试用例','我负责整理版本缺陷和测试报告。','我独立编写测试用例，覆盖空输入和超时两种情况。'],
 ['产品与运营','用户反馈','我负责整理运营周报。','我负责整理用户反馈，对照工单核实分类。']
];
function runtime(file, frozen=false){
 const scripts=[...fs.readFileSync(file,'utf8').matchAll(/<script>([\s\S]*?)<\/script>/g)];
 const ctx=vm.createContext({URL});
 vm.runInContext('globalThis.window=globalThis',ctx);
 // Replay the original inputs with the current ranking code. Parse the archive as data only.
 for(const t of scripts.slice(0,-1)){
  if(frozen&&t[1].startsWith('globalThis.DEMO_FEED=')){
   const archive=path.join(root,'results/release/market-76003ddc8ae5.json.gz');
   const raw=require('node:zlib').gunzipSync(fs.readFileSync(archive)).toString('utf8');
   ctx.DEMO_FEED=JSON.parse(raw);
   assert.equal(ctx.DEMO_FEED.version,'76003ddc8ae5');
  }else vm.runInContext(t[1],ctx);
 }
 if(frozen)assert.equal(ctx.DEMO_FEED?.version,'76003ddc8ae5','未载入原实验岗位');
 vm.runInContext('aliases=DEMO_FEED.dictionary;Date.now=()=>Date.parse(DEMO_FEED.as_of+"T04:00:00Z")',ctx);
 return ctx;
}
async function study(file,method='demand',fixedPairs=null,frozen=false){
 const ctx=runtime(file,frozen),rows=[],feed=ctx.DEMO_FEED;
 for(const [area,skill,resume,reply] of cases){
  async function run(facts=[]){
   const body={resume,preferences:{direction:'',city:'深圳',source:'market',mode:'smart',facts},imported:[]};
   return ctx.evidenceRank(await ctx.ZeGangDemo('search',body),body,feed,method).jobs;
  }
  const before=await run();
  // Target identity is fixed BEFORE looking at the treatment. Prefer two employers.
  const eligible=before.filter(j=>j.category===area&&j.missing.includes(skill));
  const first=eligible[0], pair=[first,eligible.find(j=>j.company!==first?.company)||eligible[1]];
  if(pair.some(j=>!j)){rows.push({area,skill,skipped:'不足两个可比较岗位'});continue;}
  if(fixedPairs){
   const frozen=fixedPairs.find(row=>row.area===area&&row.skill===skill);
   if(frozen?.skipped){rows.push({area,skill,skipped:frozen.skipped});continue;}
   assert.equal(frozen.ids.length,2);
   for(const [idx,id] of frozen.ids.entries()){
    pair[idx]=eligible.find(j=>j.id===id);
    assert(pair[idx],'Frozen job does not meet the same inclusion criteria');
   }
  }
  const ids=pair.map(j=>j.id);
  const item={area,skill,resume,reply,eligible:eligible.length,ids,jobs:pair.map(j=>j.company+' · '+j.title)};
  for(const [experiment,text,count] of [['team','团队完成了 '+skill+' 相关工作。',2],['mention','技能清单 '+skill,2],['single',reply,1],['both',reply,2],['withdraw','',0]]){
   const result=await run(ids.slice(0,count).map(id=>({id,text})));
   const map=new Map(result.map(j=>[j.id,j]));
   assert.equal(map.size,before.length);
   for(const job of before)if(!ids.slice(0,count).includes(job.id))assert.equal(map.get(job.id).score,job.score);
   item[experiment]=ctx.measureImpact(before,result,ids);
   if(experiment==='withdraw'||experiment==='team'||(method!=='baseline'&&experiment==='mention'))assert(item[experiment].every(x=>x.move===0&&x.score===0));
   if(experiment==='both')assert(item.both.every(x=>x.added.includes(skill)));
   if(experiment==='single')assert.equal(item.single[1].score,0);
  }
  rows.push(item);
 }
 const included=rows.filter(r=>!r.skipped),summary={};
 for(const name of ['team','mention','single','both','withdraw']){
  const values=included.flatMap(r=>r[name]);
  summary[name]={pairs:values.length,up:values.filter(x=>x.move>0).length,unchanged:values.filter(x=>x.move===0).length,
   down:values.filter(x=>x.move<0).length,deltaEvidence:values.reduce((n,d)=>n+d.now-d.old,0),
   meanDeltaScore:+(values.reduce((n,d)=>n+d.score,0)/(values.length||1)).toFixed(3)};
 }
 return JSON.parse(JSON.stringify({version:feed.version,as_of:feed.as_of,candidates:feed.jobs.length,
  scope:'六个虚构场景，按预设缺口选岗。测试证据传导与撤回，不测录用率或推荐准确率。',summary,rows}));
}
module.exports={study,runtime};
if(require.main===module){
 const verify=process.argv.includes('--verify'),write=process.argv.includes('--write');
 if(verify&&write)throw Error('复核时不能覆盖保存的实验结果');
 study(path.join(root,'择岗.html'),verify||write?'baseline':'demand',null,verify).then(result=>{
 const output=path.join(root,'results/release/追问对照.json');
 if(write)fs.writeFileSync(output,JSON.stringify(result,null,2)+'\n');
 if(verify)assert.deepEqual(result,JSON.parse(fs.readFileSync(output,'utf8')));
 console.log(result.version,result.summary);
}).catch(e=>{console.error(e);process.exitCode=1});
}
