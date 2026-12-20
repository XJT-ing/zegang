const {test}=require('node:test'),assert=require('node:assert/strict');
const {webcrypto}=require('node:crypto');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const {runtime,study}=require('../tools/study_contributions.cjs');
const html=path.resolve(__dirname,'../择岗.html');
const ctx=runtime(html);
Object.assign(ctx,{crypto:webcrypto,Blob,TextEncoder,TextDecoder});
const sample='项目经历\n相机标定\n- 团队用 CUDA 训练模型，我负责用 OpenCV 实现图像变换。\n- 复测了标定误差。\n机械臂调试\n- 我用 ROS 2 实现传感器通信。';
function fake(id){
  return {id:'m123456789012'+id,company:'示例企业',title:'测试工程师',source:'market',description:'自动化测试',
    skills:['OpenCV','CUDA'],matched:['OpenCV'],missing:['CUDA'],supported:['OpenCV'],unclear:['CUDA'],mentioned:[],required:['CUDA'],bonus:[]};
}
test('technical ownership stays in the right clause and project',()=>{
  const parts=ctx.resumeParts(sample);
  assert.equal(parts.length,2);
  assert.equal(parts[0].concrete.some(e=>e.term==='OpenCV'),true);
  assert.equal(parts[0].waiting.find(e=>e.term==='CUDA').kind,'分工待核实');
  assert(!parts[1].result);
  assert.equal(ctx.usableLines('求职意向：CUDA 开发\n我未使用 CUDA。').length,0);
  const q=ctx.askForEvidence([fake(1),fake(2)],sample);
  assert.equal(q[0].term,'CUDA');assert.equal(q[0].scope.length,2);
  assert(q[0].question.includes('相机标定')&&q[0].question.includes('谁完成'));
});
test('already demonstrated shared skills trigger validation, not a false gap',()=>{
  const jobs=[fake(1),fake(2)].map(j=>({...j,skills:['OpenCV'],missing:[],unclear:[]}));
  const shared=ctx.askForEvidence(jobs,sample);
  assert.equal(shared.length,1);
  assert.equal(shared[0].scope.length,2);
  assert(shared[0].question.includes('验证'));
});
test('only active allowed answers can add evidence, ties remain stable and are counted',async()=>{
  const out=await study(html);
  assert(out.summary.both.pairs>=2);
  assert.equal(out.summary.both.pairs,out.summary.both.deltaEvidence);
  assert.equal(out.summary.team.up,0);
  assert.equal(out.summary.withdraw.down,0);
  assert.equal(out.summary.mention.deltaEvidence,0);
  assert(out.rows.filter(r=>r.both).every(r=>r.both.every(v=>v.beforeTies>=1)));
});
test('monthly commitments filter strict results but keep unknown entries',async()=>{
  const request={resume:'',preferences:{source:'market',mode:'strict',months:2},imported:[]};
  const r=await ctx.ZeGangDemo('search',request);
  assert(r.jobs.every(j=>!j.months||j.months<=2));
  assert(r.jobs.some(j=>!j.months));
  const report=ctx.diagnoseResume(sample,ctx.DEMO_FEED,{months:2},ctx.DEMO_FEED.as_of);
  assert.equal(report.excluded,ctx.DEMO_FEED.jobs.filter(j=>j.months>2).length);
});
test('browser record allow-list, no raw content, single deletion and storage denied',()=>{
  let mem='';
  ctx.localStorage={setItem:(k,v)=>{mem=v},getItem:()=>mem,removeItem:()=>{mem=''}};
  const a={...fake(1),resume:'不可保存',url:'https://example.org',notes:'秘密'};
  ctx.trackJob(a,{star:true,notes:'秘密'});
  assert(!/不可保存|秘密|https/.test(mem));
  ctx.trackJob(a,{stage:'已投递',star:false});
  assert.equal(JSON.parse(mem)[0].stage,'已投递');
  ctx.trackJob(a,{stage:'待准备'});
  assert.equal(mem,'');
  assert.throws(()=>ctx.cleanRecord({...a,id:'bad',star:true,stage:'已投递',updated:'2026-12-20'}));
  ctx.localStorage.setItem=()=>{throw Error('blocked')};ctx.trackJob(a,{star:true});
  assert(vm.runInContext('!disk&&tracked.size===1',ctx));
});
test('encrypted transfer rejects incorrect codes and changed files',async()=>{
  const sample={resume:'不应为明文',x:['投递']};
  const {code,file}=await ctx.sealSession(sample),raw=await file.arrayBuffer();
  assert(!Buffer.from(raw).includes('不应为明文'));
  assert.equal((await ctx.unsealSession(raw,code)).resume,sample.resume);
  await assert.rejects(ctx.unsealSession(raw,'0'.repeat(32)));
  new Uint8Array(raw)[17]^=1;await assert.rejects(ctx.unsealSession(raw,code));
});
test('no candidate-controlled URLs or unauthorized writes carry over, confirmation resets',()=>{
  const job=fake(1),q={label:'核实',term:'CUDA',ids:[job.id],question:'如何验证？',hint:''};
  const data={resume:sample,selected:[job.id],questions:[q],answers:[{ids:[job.id],action:'我实现图像处理',result:'已复测'}],
      pending:[],versions:[{id:job.id,confirmed:true,text:sample,facts:[{source:0,enabled:true,text:'已验证'}]}]};
  const state=ctx.checkedDraft(data,[job]);
  assert.equal(state.versions[0].confirmed,false);
  assert.equal(state.answers[0].text,'我实现图像处理。已复测。');
  assert.throws(()=>ctx.checkedDraft(data,[]));
  data.answers[0].ids=[];assert.throws(()=>ctx.checkedDraft(data,[job]));
});
test('layout preserves contact order, headings and unique statements',()=>{
  const rows=ctx.resumeLayout({company:'示例公司',title:'视觉实习',text:'虚构同学\n联系信息\n项目经历\n相机标定\n• 完成标定',highlights:['完成标定','补充测试']});
  assert.equal(rows.map(r=>r.type).join(),'Title,Target,Contact,Heading1,Point,Heading1,Project,Point');
  assert.equal(rows.filter(t=>t.text.includes('完成标定')).length,1);
});
