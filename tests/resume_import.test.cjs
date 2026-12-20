'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const {pathToFileURL}=require('node:url');

function reader(){
  const ctx=vm.createContext({window:{},Blob,TextDecoder,DecompressionStream});
  for(const name of ['documents','resume_import'])
    vm.runInContext(fs.readFileSync(path.join(__dirname,'../workbench',name+'.js'),'utf8'),ctx);
  return ctx.window.readLocalResume;
}

test('local reader normalizes TXT, refuses forged formats and bounds size before reading',async()=>{
  const read=reader();
  assert.equal((await read(new Blob(['\ufeff项目经历\r\n我用 Python 做分析。']),'txt')).text,'项目经历\n我用 Python 做分析。');
  await assert.rejects(read(new Blob(['\x00bad']),'txt'),/UTF-8/);
  await assert.rejects(read(new Blob(['X'.repeat(40001)]),'txt'),/4 万/);
  await assert.rejects(read(new Blob(['wrong']),'pdf'),/不符/);
  await assert.rejects(read(new Blob(['wrong']),'docx'),/DOCX/);
  await assert.rejects(read({size:8388609},'pdf'),/8 MB/);
  await assert.rejects(read({size:0},'docx'),/非空/);
});

// Optional integration check. Point ZEGANG_BROWSER to Chromium/Edge and install
// playwright-core in the test environment. No browser download or live site needed.
test('offline mobile file picker, PDF pages, Word tables, retry, drop and diagnosis',
  {skip:!process.env.ZEGANG_BROWSER,timeout:60000},async()=>{
    const {chromium}=require('playwright-core');
    const browser=await chromium.launch({executablePath:process.env.ZEGANG_BROWSER,headless:true});
    try{
      const context=await browser.newContext({viewport:{width:375,height:812},isMobile:true,hasTouch:true,offline:true});
      const page=await context.newPage();
      await page.setContent('<p>项目经历</p><p>我使用 Python 和 OpenCV 处理 120 组图像。</p><p style="break-before:page">我用 ROS2 标定相机。</p>');
      const pdf=await page.pdf();
      const requests=[];
      page.on('request',request=>{if(/^https?:/.test(request.url()))requests.push(request.method());});
      const url=pathToFileURL(path.resolve(__dirname,'../择岗.html')).href;
      await page.goto(url);
      await page.click('#resumeToggle');
      const picker=page.locator('#cvfile');
      assert.match(await picker.getAttribute('accept'),/\.pdf.*\.docx.*\.txt/);
      await picker.setInputFiles({name:'sample.PDF',mimeType:'application/pdf',buffer:pdf});
      await page.waitForFunction(()=>!document.getElementById('browse').disabled);
      const text=await page.inputValue('#cv');
      assert.match(text,/OpenCV[\s\S]*ROS2/);
      assert.match(await page.textContent('#filename'),/2 页/);
      for(const [name,hint] of [['old.doc','另存'],['bad.pdf','格式'],['bad.docx','DOCX']]){
        await picker.setInputFiles({name,mimeType:'application/octet-stream',buffer:Buffer.from('invalid')});
        await page.waitForFunction(t=>document.getElementById('cvfileStatus').textContent.includes(t),hint);
        assert.equal(await page.inputValue('#cv'),text);
      }
      const word=await page.evaluate(async()=>{
        const doc=exportDocuments([{company:'虚构公司',title:'视觉实习',confirmed:true,highlights:[],text:'项目经历\n我用 Python 和 OpenCV 训练模型。'}]);
        return Array.from(new Uint8Array(await doc.arrayBuffer()));
      });
      await page.reload();
      await page.click('#resumeToggle');
      await page.evaluate(data=>{
        const transfer=new DataTransfer();
        transfer.items.add(new File([Uint8Array.from(data)],'export.docx'));
        document.getElementById('drop').dispatchEvent(new DragEvent('drop',{dataTransfer:transfer}));
      },word);
      await page.waitForFunction(()=>document.getElementById('cv').value.includes('训练模型'));
      assert.match(await page.inputValue('#cv'),/虚构公司/);
      await page.reload();
      await page.click('#diagnoseHome');
      const docx=require('node:child_process').execFileSync('python',['-B','-c',[
        'import sys, io','from docx import Document','d=Document()','t=d.add_table(1,2)',
        't.cell(0,0).text="项目经历"','p=t.cell(0,1).paragraphs[0]',
        'p.add_run("我使用 Py").bold=True','p.add_run("thon 调试相机。")','buffer=io.BytesIO()','d.save(buffer)','sys.stdout.buffer.write(buffer.getvalue())'
      ].join('\n')]);
      await page.locator('#diagInput').setInputFiles({name:'sample.docx',mimeType:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',buffer:docx});
      await page.waitForFunction(()=>!document.getElementById('runDiag').disabled);
      assert.equal(await page.inputValue('#diagText'),'项目经历\n我使用 Python 调试相机。',await page.textContent('#diagInputStatus'));
      await page.click('#runDiag');
      await page.waitForSelector('.diagnostic');
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
      assert.deepEqual(requests,[]);
    }finally{await browser.close();}
  });
