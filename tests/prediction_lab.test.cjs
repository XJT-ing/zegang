'use strict';
// Offline integration test. Only the real loopback service may handle HTTP requests.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const root = path.resolve(__dirname, '..');
const local = fs.existsSync(path.join(root, 'results/history-v2/tuning-20261225/frozen/manifest.json'));

async function start(t) {
  const child = spawn(process.env.ZEGANG_PYTHON || 'D:/Anaconda/envs/jobmatch/python.exe',
    ['-B','-m','prediction_lab','--no-browser'], {
      cwd:root,windowsHide:true,env:{...process.env,PYTHONUTF8:'1',PYTHONNOUSERSITE:'1'}
    });
  t.after(()=>child.kill());
  child.stderr.on('data',buf=>process.stderr.write(buf));
  let text='';
  for await(const chunk of child.stdout.iterator({destroyOnReturn:false})) {
    text+=chunk;
    const match=text.match(/http:\/\/127\.0\.0\.1:\d+\//);
    if(match) {
      child.stdout.resume();
      return match[0];
    }
  }
  throw Error('预测服务未启动');
}

test('offline prediction lab on loopback', {skip:!local,timeout:90000}, async t=>{
  const {chromium} = require('playwright-core');
  const url=await start(t);
  const browser=await chromium.launch({
    executablePath:process.env.ZEGANG_BROWSER || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless:true,args:['--disable-background-networking','--disable-sync','--no-first-run','--disable-extensions']
  });
  t.after(()=>browser.close());
  const context=await browser.newContext({
    viewport:{width:1366,height:768},deviceScaleFactor:1,offline:true,serviceWorkers:'block'
  });
  const errors=[],foreign=[],pages=[];
  let prediction, batch, comparison;
  let slowNext=false, slowFinished;
  await context.route('**/*',async route=>{
    const req=route.request();
    if(!req.url().startsWith(url)) {
      foreign.push(req.url());
      return route.abort();
    }
    // Chromium's offline switch blocks even loopback. Forward local requests with
    // their real method, body and headers. No fixtures and no redirects.
    const response=await route.fetch({maxRedirects:0});
    assert.equal(response.status(),200,req.url());
    assert.equal(response.headers()['cache-control'],'no-store');
    const target=req.url().slice(url.length);
    pages.push(target);
    // Compare the rendered values with this round's responses without publishing case data.
    if(target==='api/predict') prediction=(await response.json()).models;
    if(target==='api/predict-all') batch=(await response.json()).models;
    if(target==='api/reveal') comparison=(await response.json()).comparison;
    if(['api/setup','api/preview','api/predict','api/predict-all','api/study'].includes(target)) {
      assert.doesNotMatch(await response.text(),/"(?:label|delivered|correct|position|user_id|jd_no|key_sha256|FN|phi|answers|comparison|ranks|key|label|position|case_id)"|漏判|真实已投递/);
    }
    if(slowNext && target==='api/compare') {
      slowNext=false;
      await new Promise(resolve=>{slowFinished=resolve;});
    }
    return route.fulfill({response});
  });
  const page=await context.newPage();
  page.setDefaultTimeout(6000);
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
  const click=name=>page.getByRole('button',{name,exact:true}).click();
  const loc=sel=>page.locator(sel);
  const visible=text=>page.getByText(text,{exact:true}).filter({visible:true}).waitFor({state:'visible'});
  const shot=async name=>{
    if(process.env.LAB_SCREENSHOTS==='1') {
      await page.screenshot({path:path.join(process.env.TEMP,'lab-'+name+'.png'),fullPage:true});
    }
  };
  const numbers=async expected=>{
    const values=await loc('.models .num').allTextContents();
    assert.deepEqual(values,expected);
    assert.equal(await loc('.metric .dot[aria-label="预测投递"]').count(),8);
  };
  const checkLayout=async()=>{
    const overflow=await page.evaluate(()=>Array.from(document.querySelectorAll(
      'body,.shell,.layout,.scroll,.metric>div,.panel,.barRow,.tools,.pair,.route,.node,.choices,.family,.audit>div'
    )).filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+2).map(el=>el.className || el.tagName));
    assert.deepEqual(overflow,[],JSON.stringify(page.viewportSize())+' layout: '+JSON.stringify(overflow));
  };
  const checkFrame=async selector=>{
    const frame=await loc('#screen').boundingBox();
    const controls=await loc('.framing').boundingBox();
    const {width,height}=page.viewportSize();
    assert.ok(Math.abs(frame.width-frame.height*16/9)<1);
    assert.ok(frame.y>=100 && frame.y+frame.height<=height && frame.x>=0 && frame.x+frame.width<=width);
    assert.ok(controls.y+controls.height<frame.y);
    assert.equal((await loc('header').boundingBox()).y,frame.y);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollHeight-window.innerHeight),0);
    const viewport=await loc('#viewport').boundingBox();
    const items=await loc(selector).all();
    assert.ok(items.length,selector);
    for(const item of items) {
      const box=await item.boundingBox();
      assert.ok(box && box.y>=viewport.y-1 && box.y+box.height<=frame.y+frame.height+1,
                width+'x'+height+' clipped '+selector);
    }
  };
  t.diagnostic('Chrome '+browser.version());
  await page.goto(url);
  await visible('0.758582');
  assert.equal(await page.evaluate(()=>navigator.onLine),false);
  await shot('initial');
  await checkLayout();
  const original=['0.758582','0.684111','0.147866','0.147866','0.157892','0.174536','0.157148','0.169213'];
  await numbers(original);
  for(const [width,height] of [[1920,1080],[1840,1068],[1536,864],[1280,720],[1366,768]]) {
    await page.setViewportSize({width,height});
    await checkFrame('.inputs,.scores,.audit');
  }
  await page.keyboard.press('h');
  assert.equal(await loc('#pointer').getAttribute('aria-pressed'),'true');
  assert.equal(await page.evaluate(()=>document.activeElement.id),'pointer');
  const cursor=selector=>loc(selector).evaluate(el=>getComputedStyle(el).cursor);
  assert.equal(await cursor('#reset'),'none');
  assert.equal(await cursor('#pointer'),'pointer');
  await loc('#pointer').click();
  assert.equal(await cursor('#reset'),'pointer');
  await click('硕士');
  await visible('0.815779');
  await numbers(['0.815779','0.666873','0.147866','0.147866','0.208971','0.173416','0.210409','0.173170']);
  assert.deepEqual(await loc('.models .rank').allTextContents(),['A 优先','并列','B → A 优先','B → A 优先']);
  await click('贡献变化');
  await visible('+0.327042');
  await shot('master');
  await checkLayout();
  await click('查看全部 35 项');
  assert.equal(await loc('.barRow').count(),35);
  await click('35 维特征');
  assert.equal(await loc('.features tbody tr').count(),35);
  await click('只看变化');
  assert.deepEqual(await loc('.features tbody tr').evaluateAll(rows=>rows.map(row=>row.dataset.feature)),
                   ['degree_gap','degree_low']);
  await click('B 岗');
  assert.equal(await loc('.features tbody tr').count(),1);
  await click('A 岗');
  await click('决策路径');
  await visible('两次进入相同叶节点');
  assert.equal(await loc('.route .node').count(),8);
  await checkLayout();
  await shot('path');
  await click('森林响应');
  await checkFrame('.grove,.counts');
  assert.deepEqual(await loc('.counts b').allTextContents(),['80','62','18']);
  for(const [kind,n] of [['up',80],['same',62],['down',18]]) assert.equal(await loc('.grove .'+kind).count(),n);
  await shot('forest');
  await click('重置');
  await visible('0.758582');
  await numbers(original);
  await loc('#pay').selectOption('1000115000');
  await visible('0.733379');
  assert.equal(await loc('.models tr[data-code=DT02] .metric.A').getAttribute('data-positive'),'true');
  await click('35 维特征');
  assert.equal(await loc('.features tr.changed').count(),3);
  await click('B 岗');
  assert.equal(await loc('.features tr.changed').count(),0);
  await click('重置');
  await visible('0.758582');
  // Release one response late to test race handling during quick edits.
  slowNext=true;
  const delayed=page.waitForRequest(r=>r.url()===url+'api/compare');
  await click('大专');
  await delayed;
  await click('硕士');
  await visible('0.815779');
  assert.equal(typeof slowFinished,'function');
  const late=page.waitForResponse(r=>r.url()===url+'api/compare' && r.request().postDataJSON().degree==='大专');
  slowFinished();
  await (await late).finished();
  await page.waitForLoadState('networkidle');
  assert.equal(await loc('.models .num').first().innerText(),'0.815779');

  assert.equal(await loc('nav button').count(),6);
  await click('数据集概览');
  await visible('473,034');
  await checkFrame('.flow,.totals,.definitions');
  await checkLayout();
  await shot('overview');
  await click('特征工程');
  await visible('文本相似度 · 4 项');
  await checkFrame('.dictionary');
  const fields=[];
  for(let i=0;i<7;i++){
    await loc('[data-group]').nth(i).click();
    await checkLayout();
    fields.push(...await loc('.dictionary tbody tr').evaluateAll(rows=>rows.map(r=>r.dataset.feature)));
    assert.ok((await loc('.dictionary td,.dictionary th, .dictionary code').allTextContents())
      .every(v=>v.length && !/undefined|NaN/.test(v)));
    if(i===2) {
      await shot('education');
      assert.equal(await loc('.dictionary .hot').count(),3);
    }
  }
  assert.equal(fields.length,35);
  assert.equal(new Set(fields).size,35);
  await click('模型实验对照');
  assert.equal(await loc('.metricTable tbody tr').count(),4);
  await click('验证集选参');
  await loc('#study details summary').click();
  assert.equal(await loc('#study details tbody tr').count(),27);
  await click('负例权重对照');
  assert.equal(await loc('.metricTable tbody tr').count(),6);
  await click('独立测试汇总');
  await visible('+0.005056');
  await visible('-0.001867');
  assert.equal(await loc('.paired tbody tr').count(),10);
  assert.ok(await loc('.interval').evaluateAll(nodes=>nodes.every(n=>
    [...n.children].every(el=>el.getBBox().x>=0 && el.getBBox().x+el.getBBox().width<=200))));
  await shot('intervals');
  await loc('#study details summary').click();
  assert.equal(await loc('#study details tbody tr').count(),11);
  await checkLayout();
  await click('SHAP 解释');
  await visible('平均绝对 SHAP 值');
  await shot('global');
  await click('查看全部 35 项');
  assert.equal(await loc('.importance').count(),35);
  await click('GB10 虚构双岗');
  await visible('0.210409');
  await click('B 岗 · 运营分析师');
  await visible('0.173170');
  await click('RF02 历史个案');
  await click('开始历史回放');
  await visible('运行四个模型');
  const blind=async()=>{
    assert.equal(await loc('#reason').innerText(),'');
    assert.doesNotMatch(await loc('body').textContent(),/漏判|误报|已投递|个模型判断正确|第 9 名|第 38 名/);
    assert.equal(await loc('.caseScores,.outcome').count(),0);
  };
  const seen=new Set();
  let foundMiss=false;
  for(let n=1;n<=6;n++){
    if(n>1) await click(String(n).padStart(2,'0'));
    await blind();
    assert.equal(await loc('#reveal').count(),0);
    await click('运行四个模型');
    await visible('揭示真实投递记录');
    await blind();
    assert.equal(pages.filter(p=>p==='api/reveal').length,n-1);
    const scores=await loc('.historyTable tbody td:nth-child(2)').allTextContents();
    const models=['LR01','DT02','RF02','GB10'];
    assert.deepEqual(scores,models.map(k=>prediction[k].score.toFixed(6)));
    seen.add(scores[2]);
    assert.deepEqual(await loc('.historyTable tbody td:nth-child(3)').allTextContents(),
                    ['0.116056','0.121514','0.126175','0.119399']);
    await click('揭示真实投递记录');
    await loc('.outcome').waitFor();
    assert.equal(await loc('#reason .sum b').innerText(),scores[2]);
    const delivered=await loc('.outcome strong').innerText()==='已投递';
    const expected=models.map(k=>prediction[k].positive===delivered?'正确':delivered?'漏判':'误报');
    assert.deepEqual(await loc('.historyTable tbody td:last-child').allTextContents(),expected);
    if(expected.join(',')==='正确,漏判,漏判,漏判') foundMiss=true;
    await checkLayout();
  }
  assert.equal(foundMiss,true);
  assert.equal(seen.size,6);
  await click('查看全部 35 项');
  assert.equal(await loc('#reason .barRow').count(),35);
  await click('对照全局重要性 →');
  await visible('上次揭示的样本 06');
  await click('交互预测');
  await click('历史回放');
  await visible('运行四个模型');
  await click('重新回放');
  await visible('运行四个模型');
  await blind();
  await click('双岗对照');
  await visible('0.758582');
  await numbers(original);
  await click('硕士');
  await visible('0.815779');
  await click('贡献变化');
  for (const [width,height] of [[1600,900],[1024,768],[1280,720]]) {
    await page.setViewportSize({width,height});
    await checkLayout();
    await shot(String(width));
    await click('数据集概览');
    await checkLayout();
    await click('特征工程');
    await click('岗位属性 9');
    await checkLayout();
    await click('模型实验对照');
    await click('独立测试汇总');
    await checkLayout();
    await click('SHAP 解释');
    await click('RF02 全局重要性');
    await checkLayout();
    await click('交互预测');
    await visible('0.815779');
  }
  await page.setViewportSize({width:1024,height:768});
  assert.equal(await loc('.framing').isVisible(),false);
  await click('决策路径');
  await checkLayout();
  await click('历史回放');
  await visible('运行四个模型');
  await click('运行四个模型');
  await visible('揭示真实投递记录');
  await click('双岗对照');
  await visible('0.758582');
  await click('历史回放');
  await visible('运行四个模型');
  await blind();
  await click('错误案例');
  await visible('批量预测六例');
  await blind();
  await click('批量预测六例');
  await visible('揭示六条真实记录');
  await blind();
  assert.equal(await loc('.six tbody td b').count(),24);
  await page.setViewportSize({width:1840,height:1068});
  await checkFrame('.six');
  await click('揭示六条真实记录');
  await visible('第 9 名');
  await visible('第 38 名');
  const frame=await loc('#screen').boundingBox();
  await page.keyboard.press('End');
  assert.ok(await loc('#viewport').evaluate(el=>el.scrollTop>0));
  await checkFrame('.caseScores,.gapTable tbody tr:nth-child(2)');
  assert.deepEqual(await loc('#screen').boundingBox(),frame);
  await page.keyboard.press('Home');
  assert.equal(await loc('#viewport').evaluate(el=>el.scrollTop),0);
  await page.setViewportSize({width:1024,height:768});
  await shot('case');
  const [higher,lower]=comparison.codes.map(code=>batch[code].RF02.score);
  assert.ok(higher>lower);
  const difference='+'+(higher-lower).toFixed(6);
  assert.equal(await loc('.caseScore strong').last().innerText(),difference);
  assert.deepEqual(await loc('.caseScore b').allTextContents(),
                   [higher.toFixed(6),lower.toFixed(6),difference]);
  assert.equal(await loc('.six tbody em').count(),24);
  await checkLayout();
  await click('查看全部 35 项');
  assert.equal(await loc('.gapTable tbody tr').count(),35);
  for(let i=1;i<=6;i++){
    await click('样本 0'+i);
    assert.equal(await loc('#study .classDetail div').count(),4);
    assert.equal(await loc('#study .sum b').innerText(),
        await loc('.six tbody tr').nth(i-1).locator('td b').nth(2).innerText());
  }
  await click('同人错排');
  await click('重新打乱并回放');
  await visible('批量预测六例');
  await blind();
  await click('模型实验对照');
  await click('独立测试汇总');
  await checkLayout();
  await click('交互预测');
  await click('重置');
  await visible('0.758582');
  await numbers(original);
  await loc('#comparison[aria-busy="false"]').waitFor();
  await context.close();
  assert.deepEqual(errors,[]);
  assert.deepEqual(foreign,[]);
  assert.equal(pages.filter(p=>p==='api/reveal').length,7);
  t.diagnostic(`offline · ${pages.length} loopback requests · ${foreign.length} external requests · ${errors.length} page errors`);
});
