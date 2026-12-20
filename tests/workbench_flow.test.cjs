
const { test }=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const { bundle }=require('../extension/capture.js');
const logic=fs.readFileSync(path.resolve(__dirname,'../workbench/flow.js'),'utf8');
const f=vm.runInNewContext(logic+`
aliases={'OpenCV':['opencv','cv2']};
({decodeJobs, mergeJobs, incomplete, mentionAt, jdLine, questions, confirmedFacts, prioritize, buildVersion})`,{URL});

test('extension handoff preserves distinct duties and completes a card',()=>{
  const card={title:'视觉实习生',company:'甲公司',location:'深圳',url:'https://example.org/job?id=123'};
  const x={...card,description:'使用 OpenCV 整理实验结果，记录图像质量差异。'};
  const y={...card,description:'参与传感器调试，处理时间戳不对齐问题，评估结果并整理报告。'};
  const jobs=f.decodeJobs(bundle([card,x,y]));
  assert.equal(jobs[0].url,'https://example.org/job');
  assert(f.incomplete(jobs[0]));
  const merged=f.mergeJobs([],jobs,0);
  assert.equal(merged.jobs.length,2);
  assert.equal(merged.updated,1);
  assert.equal(f.mergeJobs(merged.jobs,jobs.slice(1),merged.seq).duplicates,2);
  assert.throws(()=>f.decodeJobs(JSON.stringify({schema:'jobdesk.jobs.v1',jobs:[{...card,url:'file:///local'}]})));
  assert.equal(f.decodeJobs('视觉 | 公司A | 深圳\n负责测试\n---\n感知｜公司B｜广州\n整理报告').length,2);
});
test('evidence uses aliases without false substrings',()=>{
  assert.equal(f.mentionAt('熟悉 JavaScript','Java'),-1);
  assert.equal(f.mentionAt('使用 MySQL','SQL'),-1);
  assert(f.mentionAt('使用 cv2 处理数据','OpenCV')>=0);
  assert.equal(f.jdLine({description:'熟悉 MySQL 环境。使用 SQL 管理数据'},'SQL'),'使用 SQL 管理数据');
});
test('shared question only for jobs with shared evidence',()=>{
  const make=(id,matched)=>({id,matched,missing:[],title:'职位'+id});
  const tasks=f.questions([make(1,['Python','OpenCV']),make(2,['Python','ROS']),make(3,['Java'])]);
  assert.equal(tasks.length,4);
  assert.equal(tasks[0].scope.length,2);
  assert.equal(tasks[1].scope[0].id,1);
  assert.equal(tasks[2].term,'ROS');
});
test('keep project titles, dates and bullets together',()=>{
  const text='项目经历\n机器人\n2024 年\n• 完成联调\n图像质量\n2025 年\n• 使用 cv2\n专业技能\nC++';
  const result=f.prioritize(text,{title:'图像质量',matched:['OpenCV'],description:'图像质量评价'});
  assert.equal(result.moved,'图像质量');
  assert(result.text.startsWith('项目经历\n图像质量\n2025 年\n• 使用 cv2\n机器人\n2024 年\n• 完成联调'));
  assert.equal(result.text.length,text.length);
  const ambiguous=text.replace('• 使用 cv2','详情待补');
  assert.equal(f.prioritize(ambiguous,{title:'图像质量',matched:[]}).text,ambiguous);
});
test('only enabled facts can replace unique unchanged bullets',()=>{
  const anchor='• 原句';
  const edit={enabled:true,text:'补充后的事实',anchor};
  const v={text:'项目经历\n'+anchor,job:{title:'视觉实习生'},facts:[edit,
    {text:'未确认',enabled:false},{text:'补充事例',enabled:true}]};
  assert.equal(f.buildVersion(v).text,'项目经历\n• 补充后的事实');
  assert.equal(f.buildVersion(v).highlights.join(''),'补充事例');
  assert.throws(()=>f.buildVersion({...v,text:'正文已改'}));
  assert.throws(()=>f.buildVersion({...v,facts:[edit,edit]}));
  assert.throws(()=>f.buildVersion({...v,text:v.text+'\n'+anchor}));
});

test('selected campus rows remain distinct, and private headers are refused',()=>{
  const rows=f.decodeJobs('设备调试助理 2026-12-15 示范企业甲\n3000-4000 广东省深圳市南山区 | 实习 | 本科\n开发工程师 2026-12-10\n示范企业乙\n面议 广东省深圳市龙岗区 | 全职 | 硕士');
  assert.equal(rows.length,2);
  assert.equal(rows[0].company,'示范企业甲');
  assert.equal(rows[1].location,'广东省深圳市龙岗区');
  assert.equal(rows[0].requirements,'实习，学历要求：本科');
  assert(f.incomplete(rows[1]));
  for(const t of ['您好，测试者','Cookie: example','登录密码：测试','验证码 0000']){
    assert.throws(()=>f.decodeJobs(t+'\n前端实习 | 示例公司 | 深圳'));
  }
});

test('a shared gap comes first, never authorizes all versions',()=>{
  const selected=['u1','u2','u3'].map(id=>({id,title:'测试',matched:['Java'],missing:['STM32'],requirements:'掌握 STM32'}));
  const qs=f.questions(selected);
  assert.equal(qs[0].term,'STM32');
  assert.equal(qs[0].scope.length,3);
  assert.equal(qs.filter(q=>q.scope.length===1).length,3);
  const state={answers:[{text:'本人联调了 STM32',ids:['u1','u2']}],
    versions:selected.map(job=>({job,facts:[{source:0,enabled:job.id!=='u2',text:'改写不参与匹配'}]}))};
  assert.deepEqual(JSON.parse(JSON.stringify(f.confirmedFacts(state))),[{id:'u1',text:'本人联调了 STM32'}]);
});