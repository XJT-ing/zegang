const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');

async function sampler(){
  const scope=vm.createContext({URL});
  vm.runInContext('globalThis.window=globalThis',scope);
  for(const name of ['flow','catalog','browser']){
    vm.runInContext(fs.readFileSync(path.resolve(__dirname,name==='catalog'?'fixtures/demo_catalog.js':'../workbench/'+name+'.js'),'utf8'),scope);
  }
  const catalog=await scope.ZeGangDemo('catalog');
  vm.runInContext('aliases='+JSON.stringify(catalog.aliases),scope);
  return {api:scope.ZeGangDemo,catalog};
}

test('demonstration has no private corpus or default student profile',async()=>{
  const {api,catalog}=await sampler();
  assert.equal(catalog.groups,13);
  assert.deepEqual(Object.keys(await api('intent',{text:'嵌入式'})),['direction']);
  const parsed=await api('intent',{text:'深圳，2027 届本科，想做嵌入式，每周最多三天'});
  assert.deepEqual(JSON.parse(JSON.stringify(parsed)),{city:'深圳',degree:'本科',year:2027,direction:'嵌入式',days:3});
  const res=await api('search',{preferences:{...parsed,mode:'strict'},resume:'',imported:[]});
  assert.equal(res.total,2);
  assert(res.jobs.every(j=>j.source==='demo' && !j.url && !j.matched.length && j.days<=3));
});

test('a scoped answer changes evidence only where enabled, never waives a requirement',async()=>{
  const {api}=await sampler();
  const student={direction:'嵌入式',city:'深圳',degree:'本科',days:3,year:2027,mode:'smart'};
  const run=async facts=> (await api('search',{preferences:{...student,facts},resume:'我参与过智能小车项目。',imported:[]})).jobs;
  const answer=id=>({id,text:'我用 STM32 实现了串口通信，复测后核对日志。'});
  const jobs=await run(['d_fw','d_iot','d_hw'].map(answer));
  const after=await run([answer('d_iot')]);
  const has=(list,id)=>list.find(j=>j.id===id).matched.includes('STM32');
  assert(has(jobs,'d_fw')&&has(jobs,'d_iot'));
  assert(!has(after,'d_fw')&&has(after,'d_iot'));
  assert.equal(jobs.find(j=>j.id==='d_hw').conditions.status,'条件冲突');
  assert(!has(await run([{id:'d_fw',text:'我未用过 STM32。'}]),'d_fw'));
  assert.deepEqual((await run([])).map(j=>j.matched.length).join(''), '0'.repeat(13));
});

test('individual imports stay separate, a preference does not cause a hard exclusion',async()=>{
  const {api}=await sampler();
  const imported=['每周至少五天','每周五天优先','暂未明确'].map((x,i)=>({id:'u'+i,title:'测试实习生',
    company:'测试'+i,location:'深圳',url:'',description:'整理测试结果、复测并核对数据。',requirements:x}));
  const result=await api('search',{preferences:{source:'import',mode:'strict',days:3},imported,resume:''});
  assert.deepEqual(Array.from(result.jobs,j=>j.id),['u1','u2']);
  assert(result.jobs.every(j=>j.source==='import'));
});

test('replay the frozen two-job intervention, including skill overlap and rank ties',async()=>{
  const {api}=await sampler();
  const p=await api('intent',{text:'深圳，2027 届本科，每周最多三天'});
  const ids=['d_fw','d_iot'];
  const query=async facts=>(await api('search',{resume:'我参与了智能小车项目。',preferences:{...p,mode:'smart',facts},imported:[]})).jobs;
  const initial=await query([]);
  const ranks=jobs=>ids.map(id=>jobs.findIndex(j=>j.id===id)+1);
  assert.deepEqual(ranks(initial),[5,6]);
  assert.equal(initial[4].score,initial[5].score);
  const result=await query(ids.map(id=>({id,text:'我用 STM32 调试串口通信。复测后核对日志。'})));
  assert.deepEqual(ranks(result),[1,2]);
  assert(result.slice(0,2).every(j=>j.matched.includes('STM32')&&j.matched.includes('串口通信')));
  assert(result.every(j=>ids.includes(j.id)||initial.find(x=>x.id===j.id).score===j.score));
});