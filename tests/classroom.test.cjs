'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const {render}=require('../tools/study_classroom.cjs');
const {runtime}=require('../tools/study_contributions.cjs');
const root=path.join(__dirname,'..');
const html=fs.readFileSync(path.join(root,'docs/study.html'),'utf8');
const data=require('../results/classroom/当前岗位实验.json');

test('classroom uses the same dated pool, targets and inputs as the public workbench',()=>{
  const feed=runtime(path.join(root,'docs/index.html')).DEMO_FEED;
  assert.equal(data.as_of,feed.as_of);
  assert.equal(data.version,feed.version);
  assert.equal(data.verified,feed.jobs.filter(j=>j.seen===feed.as_of).length);
  assert.equal(data.groups[0].n,feed.jobs.length);
  assert.equal(data.groups.slice(1).reduce((n,g)=>n+g.n,0),feed.jobs.length);
  assert.equal(data.ranking.pool,feed.jobs.length);
  assert.equal(html,render(data));
  assert.doesNotMatch(html,/fetch\(|<script[^>]+src=|https?:\/\//);
  for(const a of data.demand.rows.filter(r=>!r.skipped)){
    const b=data.baseline.rows.find(r=>r.area===a.area);
    for(const k of ['ids','jobs','resume','reply'])assert.deepEqual(a[k],b[k]);
    for(const id of a.ids)assert(feed.jobs.some(j=>j.id===id));
    for(const k of ['withdraw','mention','team'])assert(a[k].every(x=>x.oldRank===x.rank&&x.score===0&&x.now===x.old));
    assert.equal(a.single[1].score,0);
    assert(a.both.every(x=>x.added.includes(a.skill)));
  }
});
test('offline playback switches all scenarios, buttons and market groups',()=>{
  const nodes=new Map();
  for(const [,id] of html.matchAll(/\bid="([^"]+)"/g)){
    assert(!nodes.has(id));
    nodes.set(id,{innerHTML:'',textContent:'',selectedIndex:0,setAttribute(k,v){this[k]=v;}});
  }
  const el=id=>nodes.get(id);
  const scripts=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  assert.equal(scripts.length,1);
  vm.runInNewContext(scripts[0][1],{document:{getElementById:el}});
  assert(el('stamp').textContent.includes(data.as_of));
  assert(el('intro').textContent.includes(String(data.ranking.pool)));
  assert(el('methods').innerHTML.includes(data.ranking.summary.clean.demand.ndcg.toFixed(4)));
  assert.equal(el('mention')['aria-pressed'],'true');
  for(const [i,r] of data.demand.rows.filter(r=>!r.skipped).entries()){
    el('case').selectedIndex=i;
    el('case').onchange();
    assert.equal(el('resume').textContent,r.resume);
    for(const k of ['team','mention','single','both','withdraw']){
      el(k).onclick();
      assert.equal(el(k)['aria-pressed'],'true');
      assert(el('reply').textContent&&el('verdict').textContent);
      if(['single','both'].includes(k))assert.equal(el('reply').textContent,r.reply);
      for(const x of r[k]){
        assert(el('delta').innerHTML.includes(x.oldRank+' → '+x.rank));
        assert(el('delta').innerHTML.includes(x.score.toFixed(2)));
      }
    }
  }
  for(const [i,g] of data.groups.entries()){
    el('area').selectedIndex=i;
    el('area').onchange();
    assert(el('count').textContent.includes(g.n+' 个岗位'));
    assert(el('missing').textContent.includes('学历 '+(g.n-g.coverage.degree)));
  }
});
