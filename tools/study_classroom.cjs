'use strict';
// Replay the current, public job pool. The original 413-job archive is read-only.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {runtime,study}=require('./study_contributions.cjs');
const {evaluate}=require('./study_matching.cjs');
const root=path.resolve(__dirname,'..');
const offline=path.join(root,'择岗.html'), online=path.join(root,'docs/index.html');
const target=path.join(root,'results/classroom/当前岗位实验.json');
const page=path.join(root,'docs/study.html');

async function current(file=offline){
  const ctx=runtime(file),feed=ctx.DEMO_FEED;
  assert.equal(feed.scope,'public-listings-v1');
  const jobs=ctx.datedPool(feed,feed.as_of).map(x=>x.job);
  assert.equal(jobs.length,feed.jobs.length,'发布时已有过期候选，请重新核验岗位');
  assert.equal(new Set(jobs.map(j=>j.id)).size,jobs.length);
  const ranking=await evaluate(file);
  // Use the original selection rule first, then freeze those exact pairs across treatments.
  const baseline=await study(file,'baseline');
  const demand=await study(file,'demand',baseline.rows);
  for(const r of [baseline,demand]){
    assert.equal(r.version,ranking.version);
    assert.equal(r.candidates,ranking.pool);
    assert.equal(r.as_of,ranking.date);
  }
  const pairs=demand.rows.filter(r=>!r.skipped);
  assert(pairs.length>0,'没有可比的双岗案例');
  for(const r of pairs){
    const ref=baseline.rows.find(b=>b.area===r.area);
    assert.deepEqual(r.ids,ref.ids);
    assert.deepEqual(r.jobs,ref.jobs);
    for(const k of ['team','mention','single','both','withdraw'])
      assert.deepEqual(r[k].map(x=>x.id),r.ids);
  }
  const groups=[];
  for(const name of ['全部方向',...new Set(jobs.map(j=>j.category))]){
    const list=name==='全部方向'?jobs:jobs.filter(j=>j.category===name);
    const skills=new Map();
    for(const j of list)for(const s of new Set(j.skills))skills.set(s,(skills.get(s)||0)+1);
    const coverage={};
    for(const field of ['detail','degree','days','months','years'])
      coverage[field]=list.filter(j=>Array.isArray(j[field])?j[field].length:j[field]).length;
    groups.push({name,n:list.length,companies:new Set(list.map(j=>j.company)).size,coverage,
      skills:[...skills].sort((a,b)=>b[1]-a[1]||(a[0]<b[0]?-1:a[0]>b[0]?1:0)).slice(0,8)});
  }
  assert.equal(groups[0].n,ranking.pool);
  const verified=jobs.filter(j=>j.seen===feed.as_of).length;
  return {version:feed.version,as_of:feed.as_of,verified,groups,ranking,baseline,demand};
}
function render(data){
  const html=fs.readFileSync(path.join(__dirname,'classroom.html'),'utf8');
  assert.equal(html.split('/*DATA*/').length,2);
  return html.replace('/*DATA*/',()=>JSON.stringify(data).replaceAll('<','\\u003c'));
}
async function main(){
  const args=process.argv.slice(2);
  assert(args.length===1&&['--write','--verify'].includes(args[0]),'使用 --write 生成或 --verify 复核');
  assert(fs.readFileSync(offline).equals(fs.readFileSync(online)),'网站与离线工作台必须为同一版本');
  const data=await current();
  const html=render(data);
  if(args[0]==='--write'){
    fs.mkdirSync(path.dirname(target),{recursive:true});
    fs.writeFileSync(target,JSON.stringify(data,null,2)+'\n');
    fs.writeFileSync(page,html);
  }
  assert.deepEqual(JSON.parse(fs.readFileSync(target,'utf8')),data);
  assert.equal(fs.readFileSync(page,'utf8').replace(/\r\n/g,'\n'),html.replace(/\r\n/g,'\n'),'课堂页与复算结果不同');
  console.log('课堂复算通过',data.as_of,data.version,data.groups[0],data.ranking.summary.clean,data.demand.summary);
}
module.exports={current,render};
if(require.main===module)main().catch(e=>{console.error(e.message.slice(0,500));process.exitCode=1;});
