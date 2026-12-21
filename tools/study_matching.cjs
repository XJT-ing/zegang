'use strict';
// Proxy task: infer the intended occupation from a synthetic experience only.
// Title tests supply binary relevance for evaluation, never ranking features.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {runtime,study}=require('./study_contributions.cjs');
const cases=[
 ['数据分析',/数据分析|经营分析|商业分析|数据科学/,'我使用 SQL 和 Excel 清洗订单，搭建指标体系和数据可视化报表。'],
 ['机器人控制',/机器人|运控|运动控制|具身|机械臂/,'我用 C++ 和 ROS 2 实现机械臂运动规划，负责手眼标定和运动控制。'],
 ['图像算法',/视觉|图像|图形|三维|3D|影像|多模态/,'我使用 Python、OpenCV 和 PyTorch 训练目标检测模型，分析图像分割误差。'],
 ['硬件实验',/硬件|芯片|电子工程|电路|嵌入式/,'我独立完成 PCB 和原理图设计，使用示波器测量电源纹波，负责电路调试。'],
 ['软件测试',/测试|质量保障|测开/,'我用 Python 编写自动化测试脚本，设计测试用例，撰写测试报告。'],
 ['产品设计',/产品|用户研究|交互设计|体验设计/,'我负责用户访谈和竞品分析，使用 Figma 完成原型设计，撰写需求文档。'],
 ['机械结构',/机械|结构|模组|传动/,'我用 SolidWorks 完成机械设计和结构设计，使用 3D打印 加工样件并复测。'],
 ['人力资源',/人力资源|招聘|HR|人才寻访/i,'我负责简历筛选和人才寻访，整理候选人信息并优化招聘流程。'],
 ['财务',/财务|会计|税务|应收|审计/,'我使用 Excel 完成财务核算和费用结算，核对账务并撰写财务分析报告。'],
 ['大模型应用',/Agent|智能体|大模型|LLM|AI应用/i,'我用 Python 搭建 RAG 问答系统，接入大模型并实现 Agent 工具调用。'],
 ['内容传播',/营销|市场|社媒|内容|新媒体|视频|广告|Marketing/i,'我负责社交媒体的内容运营和视频制作，策划广告投放，跟踪转化率。'],
 ['后端开发',/后端|服务端|软件开发|全栈|后台/,'我用 Java 和 MySQL 开发订单接口，在 Linux 下用 Docker 部署服务。']
];
const noise='专业技能\nPython、Excel、C++、Linux、Git、PyTorch、SQL、PPT、数据分析、机器学习、Figma、Java';
const methods=['baseline','bounded','demand','fusion'];
const round=n=>Math.round(n*10000)/10000;
const mean=values=>values.reduce((s,x)=>s+x,0)/values.length;
const discount=i=>1/Math.log2(i+2);
// Expected DCG under a uniform shuffle within each exact score tie.
function metrics(jobs,relevant,k=5){
 const positives=jobs.filter(relevant).length;
 if(!positives)return null;
 let dcg=0,hits=0;
 for(let i=0;i<Math.min(k,jobs.length);){
   let j=i+1;
   while(j<jobs.length&&jobs[j].score===jobs[i].score&&jobs[j].conflict===jobs[i].conflict)j++;
   const p=jobs.slice(i,j).filter(relevant).length/(j-i);
   for(let t=i;t<Math.min(j,k);t++){dcg+=discount(t)*p;hits+=p;}
   i=j;
 }
 const ideal=Array.from({length:Math.min(positives,k)},(_,i)=>discount(i)).reduce((s,v)=>s+v,0);
 return {ndcg:round(dcg/ideal),precision:round(hits/k),employers:new Set(jobs.slice(0,k).map(j=>j.company)).size};
}
async function evaluate(file,variants=methods,excluded=[],frozen=false){
 const ctx=runtime(file,frozen),feed=ctx.DEMO_FEED,rows=[];
 const frequencies=new Map();
 for(const j of feed.jobs)frequencies.set(j.company,(frequencies.get(j.company)||0)+1);
 const largest=[...frequencies].sort((a,b)=>b[1]-a[1]).slice(0,3);
 if(excluded.length){
   const keep=feed.jobs.map(j=>!excluded.includes(j.company));
   feed.model.rows=feed.model.rows.filter((_,i)=>keep[i]);
   feed.jobs=feed.jobs.filter((_,i)=>keep[i]);
 }
 const pool=ctx.datedPool(feed,feed.as_of).map(x=>x.job);
 for(const [name,re,action] of cases){
   const relevant=j=>re.test(j.title);
   const row={name,pattern:re.source,action,positives:pool.filter(relevant).length};
   const cleanTop=new Map();
   if(!row.positives){rows.push(row);continue;}
   for(const [condition,resume] of [['clean',action],['noise',action+'\n'+noise]]){
     const req={resume,preferences:{source:'market',mode:'smart',city:'深圳',direction:''},imported:[]};
     const raw=await ctx.ZeGangDemo('search',req);
     assert.equal(raw.jobs.length,pool.length);
     row[condition]={};
     for(const method of variants){
       const result=ctx.evidenceRank(structuredClone(raw),req,feed,method).jobs;
       row[condition][method]=metrics(result,relevant);
       const ids=result.slice(0,5).map(j=>j.id);
       if(condition==='clean')cleanTop.set(method,new Set(ids));
       else row[condition][method].retention=ids.filter(id=>cleanTop.get(method).has(id)).length/5;
     }
   }
   rows.push(row);
 }
 const summary={};
 for(const condition of ['clean','noise']){
   summary[condition]={};
   for(const method of variants){
     const values=rows.filter(r=>r.positives).map(r=>r[condition][method]);
     summary[condition][method]=Object.fromEntries(Object.keys(values[0]||{}).map(k=>[k,round(mean(values.map(x=>x[k])))]));
   }
 }
 const report={version:feed.version,model:feed.model.version,date:feed.as_of,pool:pool.length,noise,summary,rows};
 if(!excluded.length){
   const old=JSON.parse(fs.readFileSync(path.join(__dirname,'../results/release/追问对照.json'),'utf8'));
   if(old.version===feed.version){
     const fixed=await study(file,'demand',old.rows,frozen);
     report.followUp={ids:fixed.rows.map(r=>r.ids),baseline:old.summary,current:fixed.summary};
   }
   report.largest=largest;
   report.withoutLargest=[];
   for(const [name] of largest){
     const removed=await evaluate(file,variants,[name],frozen);
     report.withoutLargest.push({name,candidates:removed.pool,available:removed.rows.filter(r=>r.positives).length,summary:removed.summary.clean});
   }
 }
 return report;
}
module.exports={metrics,evaluate};
if(require.main===module){
 const root=path.join(__dirname,'..');
 const verify=process.argv.includes('--verify');
 if(verify&&process.argv.includes('--write'))throw Error('复核时不能覆盖保存的实验结果');
 evaluate(path.join(root,'择岗.html'),process.argv.includes('--baseline')?['baseline']:methods,[],verify).then(report=>{
   const output=path.join(root,'results/release/岗位匹配对照.json');
   console.log(report.version,report.pool,report.summary);
   console.log(report.withoutLargest.map(r=>[r.name,r.candidates,r.available,...Object.values(r.summary).map(v=>v.ndcg)]));
   console.table(report.rows.map(r=>({case:r.name,n:r.positives,...Object.fromEntries(Object.entries(r.clean||{}).map(([k,v])=>[k,v.ndcg]))})));
   if(process.argv.includes('--write'))fs.writeFileSync(output,JSON.stringify(report,null,2)+'\n');
   if(process.argv.includes('--verify'))assert.deepEqual(report,JSON.parse(fs.readFileSync(output,'utf8')));
 }).catch(err=>{console.error(err);process.exitCode=1;});
}
