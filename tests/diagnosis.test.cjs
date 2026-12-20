const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.resolve(__dirname,'../择岗.html'),'utf8');
const chunks=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
const context=vm.createContext({URL});
vm.runInContext('globalThis.window=globalThis',context);
for(const s of chunks.slice(0,-1))vm.runInContext(s,context);
const feed=context.DEMO_FEED;
vm.runInContext('aliases=DEMO_FEED.dictionary',context);
const analyze=(t,p={})=>context.diagnoseResume(t,feed,p,feed.as_of);

test('intent alone and negation do not become experience',()=>{
  assert.equal(analyze('求职意向：机器人感知、算法、计算机视觉').directions.length,0);
  assert.equal(analyze('未使用 Python，没有接触过 C++。').directions.length,0);
  assert.equal(analyze('我负责市场定位与调试。').directions.length,0);
  assert.equal(analyze('应聘岗位\n机器人感知 / 计算机视觉\n计划学习 PyTorch 和 YOLO').directions.length,0);
  assert.deepEqual([...context.usableLines('我完成电路设计，未用过机器学习，Python 和 YOLO。')],['我完成电路设计']);
});
test('project names starting with 3D or 4D are not numbered list items',()=>{
  const r=analyze('项目经历\n传感器联调\n1. 负责相机标定。\n3D 重建实验\n- 复现三维重建算法。\n4D 时序建模\n2、完成消融实验。');
  assert.deepEqual([...r.blocks].map(b=>b.title),['传感器联调','3D 重建实验','4D 时序建模']);
});
test('educational evidence and project feedback stay separate from tool lists',()=>{
  const text='技能特长\nPython开发、OpenCV、PyTorch、ROS2、YOLO';
  const report=analyze(text);
  assert.equal(report.extracted,1);
  assert(report.directions.length>0);
  assert(report.directions.every(d=>d.hit.every(t=>!t.inAction)));
  const lines='本科\n项目经历\n智能小车\n- 我用 Python 和 OpenCV 实现目标检测，比较测试集召回率。\n机械臂联调\n- 我用 ROS2 实现传感器通信。';
  const r=analyze(lines);
  assert.equal(r.blocks.length,2);
  assert.equal(r.blocks[0].result,true);
  assert.equal(r.blocks[1].result,false);
  assert.equal(r.extracted,5);
  assert(r.directions.some(d=>d.hit.some(h=>h.inAction)));
  for(const d of r.directions)assert(d.modelRank>=1&&d.modelRank<=r.total);
  assert.equal(r.directions.map(d=>d.name).join(),analyze('求职意向：运营\n'+lines).directions.map(d=>d.name).join());
});
test('dated samples stale after 14 days and scoped exclusion on explicit conditions',()=>{
  const r=analyze('我用 Python 和 PyTorch 完成模型训练。',{degree:'本科',days:2,year:2028});
  assert.equal(r.excluded,feed.jobs.filter(j=>j.degree>2||j.days>2||j.years.length&&!j.years.includes(2028)).length);
  assert.equal(context.datedPool(feed,'2100-01-01').length,0);
});
test('projected contribution uses sublinear term frequency and no unrelated token',()=>{
  const grams=context.gramCounts('ABC abc');
  assert.equal(grams.get('ab'),1+Math.log(2));
  assert.equal(context.s4Contribution(grams,{ab:2,'无关':5}),2*(1+Math.log(2)));
});
