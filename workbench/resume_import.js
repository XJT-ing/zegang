// Browser-only résumé input. The static builder embeds a pinned, compressed
// PDF.js worker here. Do not store file contents or send them to a parser URL.
(() => {
  'use strict';
  const LIMIT=8*1024*1024, MAX_TEXT=40000;
  const PDF_READER='__ZEGANG_PDFJS_GZIP__';
  const upgrade='当前浏览器不支持本地解压。请用新版系统浏览器打开，或直接粘贴简历文字。';
  const invalidWord='无法打开这份 Word 文件，请确认文件完整，或另存为标准 DOCX。';
  const tooLong='正文超过 4 万字，请只保留简历相关内容。';
  class InputError extends Error {}
  function check(condition,message=invalidWord){
    if(!condition)throw new InputError(message);
  }
  function decode(bytes){
    const encoding=bytes[0]===255&&bytes[1]===254?'utf-16le':bytes[0]===254&&bytes[1]===255?'utf-16be':'utf-8';
    return new TextDecoder(encoding,{fatal:true}).decode(bytes);
  }
  async function inflate(bytes,format,expected){
    let decoder;
    try{decoder=new DecompressionStream(format);}catch{throw new InputError(upgrade);}
    const reader=new Blob([bytes]).stream().pipeThrough(decoder).getReader();
    const result=new Uint8Array(expected);
    let offset=0;
    try{
      for(;;){
        const {done,value}=await reader.read();
        if(done)break;
        check(offset+value.length<=expected);
        result.set(value,offset);
        offset+=value.length;
      }
      check(offset===expected);
    }finally{await reader.cancel().catch(()=>{});}
    return result;
  }
  // Only open word/document.xml. Never inflate media, macros or external links.
  async function mainPart(bytes){
    const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.length);
    const u16=i=>view.getUint16(i,true),u32=i=>view.getUint32(i,true);
    const nameAt=(i,n)=>n===17&&new TextDecoder().decode(bytes.subarray(i,i+n))==='word/document.xml';
    check(u32(0)===0x04034b50,'这份文件不是标准 DOCX 或已加密，请另存为无密码的 DOCX。');
    let end=bytes.length-22;
    const start=Math.max(0,end-65535);
    while(end>=start&&(u32(end)!==0x06054b50||end+22+u16(end+20)!==bytes.length))end--;
    check(end>=start&&u32(end+4)===0&&u16(end+8)===u16(end+10));
    const count=u16(end+10), directory=u32(end+16);
    check(count>0&&count<=600&&directory+u32(end+12)===end);
    let cursor=directory,total=0,part;
    for(let i=0;i<count;i++){
      check(cursor+46<=end&&u32(cursor)===0x02014b50);
      const length=u16(cursor+28), size=u32(cursor+24);
      total+=size;
      check(total<=32*1024*1024&&!(u16(cursor+8)&1),'Word 内容过大或已加密，请另存为精简的无密码 DOCX。');
      if(nameAt(cursor+46,length)){
        check(!part&&size>0&&size<=LIMIT);
        part={offset:u32(cursor+42),method:u16(cursor+10),compressed:u32(cursor+20),size,crc:u32(cursor+16)};
      }
      cursor+=46+length+u16(cursor+30)+u16(cursor+32);
    }
    check(cursor===end&&part,'未找到唯一的 Word 正文，请另存为标准 DOCX。');
    const {offset,method,compressed,size,crc}=part;
    check(u32(offset)===0x04034b50&&!(u16(offset+6)&1)&&u16(offset+8)===method&&[0,8].includes(method));
    check(nameAt(offset+30,u16(offset+26)));
    const body=offset+30+u16(offset+26)+u16(offset+28);
    check(body+compressed<=directory&&compressed>0);
    const data=bytes.subarray(body,body+compressed);
    const xml=method===8?await inflate(data,'deflate-raw',size):data;
    check(xml.length===size);
    check(wordCrc32(xml)===crc);
    return decode(xml);
  }
  function wordText(xml){
    check(!/<!DOCTYPE|<!ENTITY/i.test(xml),'该文件包含不支持的 XML 声明，请另存为标准 DOCX。');
    const doc=new DOMParser().parseFromString(xml,'application/xml');
    const root=doc.documentElement, ns=root.namespaceURI;
    check(root.localName==='document'&&!doc.getElementsByTagName('parsererror').length&&
      ['http://schemas.openxmlformats.org/wordprocessingml/2006/main','http://purl.oclc.org/ooxml/wordprocessingml/main'].includes(ns));
    const body=root.getElementsByTagNameNS(ns,'body')[0];
    check(body);
    const lines=[];
    let line='',bullet=false,length=0;
    function flush(){
      const text=line.trim();
      if(text)lines.push((bullet&&!/^(?:[•●▪◦◆➢]|[-*]\s)/.test(text)?'• ':'')+text);
      line='';bullet=false;
    }
    function visit(node,depth){
      check(depth<128);
      const tag=node.namespaceURI===ns?node.localName:'';
      if(['del','moveFrom','instrText','delText'].includes(tag)||node.localName==='Fallback')return;
      if(tag==='p')flush();
      if(tag==='pStyle'&&/^ListBullet/.test(node.getAttributeNS(ns,'val')||''))bullet=true;
      if(tag==='t'||tag==='tab'||tag==='br'||tag==='cr'){
        const value=tag==='t'?node.textContent:tag==='tab'?' ':'\n';
        length+=value.length;
        check(length<=MAX_TEXT*2,tooLong);
        line+=value;
      }else{
        for(let child=node.firstElementChild;child;child=child.nextElementSibling)visit(child,depth+1);
      }
      if(tag==='p')flush();
    }
    visit(body,0);
    return lines.join('\n');
  }

  // This function is serialized into the isolated PDF worker. Only the parser
  // and the bundled character maps are executable. The file arrives as data.
  function pdfWorker(){
    class LocalData {
      fetch = async ({kind,filename})=>{
        if(kind!=='cMapUrl'||!Object.hasOwn(self.localCMaps,filename))throw Error('Missing local resource');
        return Uint8Array.from(atob(self.localCMaps[filename]),c=>c.charCodeAt(0));
      };
    }
    // Keep independent bullets and sections, joining only likely soft wraps.
    function append(lines,text){
      const previous=lines.at(-1)||'';
      if(previous.length>=38&&(previous.length>=60||/^(?:[•●▪◦◆➢]|[-*]\s)/.test(previous)||/[、，,]$/.test(previous))
        && !/[。！？；：.!?;:]$/.test(previous)&&!previous.includes('://')
        && /[。！？；.!?;]$/.test(text)&&!/^(?:[•●▪◦◆➢]|[-*]\s|\d{1,4}[.、)]|https?:\/\/)/.test(text)){
        const gap=/[\x00-\x7f]$/.test(previous)&&/^[\x00-\x7f]/.test(text)?' ':'';
        lines[lines.length-1]+=gap+text;
      }else lines.push(text);
    }
    self.onmessage=async ({data})=>{
      const fail=error=>self.postMessage({error});
      const locked='请先将加密 PDF 另存为无密码版本，或粘贴简历文字。';
      try{
        const task=self.readPdf({
          data:new Uint8Array(data),BinaryDataFactory:LocalData,useWorkerFetch:false,
          useWasm:false,disableFontFace:true,useSystemFonts:true,isOffscreenCanvasSupported:false,
          isImageDecoderSupported:false,disableAutoFetch:true,disableWorkerRendering:true,verbosity:0
        });
        task.onPassword=()=>fail(locked);
        const pdf=await task.promise;
        if(pdf.numPages>15)return fail('PDF 最多支持 15 页，请只保留简历正文。');
        const pages=[],empty=[];
        let length=0,items=0;
        for(let n=1;n<=pdf.numPages;n++){
          const page=await pdf.getPage(n),reader=page.streamTextContent().getReader();
          const lines=[];
          let line='',last;
          function flush(){
            const text=line.replace(/\s+/g,' ').trim();
            if(text)append(lines,text);
            line='';last=null;
          }
          for(;;){
            const {done,value}=await reader.read();
            if(done)break;
            for(const item of value.items){
              if(typeof item.str!=='string')continue;
              length+=item.str.length;
              if(++items>90000||length>80000)return fail('PDF 内容过长，请只保留简历正文。');
              const [, , , ,x,y]=item.transform,h=Math.max(1,item.height);
              if(last&&Math.abs(last.y-y)>Math.max(2,h*0.55))flush();
              if(last&&x-last.right>h*0.24)line+=' ';
              line+=item.str;
              last={y,right:x+item.width};
              if(item.hasEOL)flush();
            }
          }
          flush();page.cleanup();
          if(lines.length)pages.push(lines.join('\n'));
          else empty.push(n);
        }
        self.postMessage({text:pages.join('\n'),pages:pdf.numPages,empty});
      }catch(e){
        fail(e.name==='PasswordException'?locked:'无法读取 PDF，请确认文件完整，或重新导出文字版 PDF。');
      }
    };
  }
  async function pdfText(bytes){
    check(new TextDecoder().decode(bytes.subarray(0,1024)).includes('%PDF-'),'文件内容与 PDF 格式不符，请重新选择。');
    const gzip=Uint8Array.from(atob(PDF_READER),c=>c.charCodeAt(0));
    const size=new DataView(gzip.buffer).getUint32(gzip.length-4,true);
    const source=await inflate(gzip,'gzip',size);
    const url=URL.createObjectURL(new Blob([source,'\n;(',pdfWorker.toString(),')();'],{type:'text/javascript'}));
    let worker,timer;
    try{
      const unsupported='当前浏览器无法启动本地 PDF 解析，请换用新版系统浏览器，或粘贴简历文字。';
      try{worker=new Worker(url);}catch{throw new InputError(unsupported);}
      return await new Promise((resolve,reject)=>{
        const fail=message=>reject(new InputError(message));
        timer=setTimeout(()=>fail('PDF 读取超时，请精简文件或直接粘贴简历文字。'),20000);
        worker.onerror=e=>{e.preventDefault();fail(unsupported);};
        worker.onmessage=({data})=>data.error?fail(data.error):resolve(data);
        worker.postMessage(bytes.buffer,[bytes.buffer]);
      });
    }finally{
      clearTimeout(timer);
      worker?.terminate();
      URL.revokeObjectURL(url);
    }
  }
  window.readLocalResume=async (file,ext)=>{
    check(file.size>0&&file.size<=LIMIT,'请选择非空文件，大小不超过 8 MB。');
    check(['pdf','docx','txt'].includes(ext),'请选择文字版 PDF、Word（.docx）或 TXT。');
    let result;
    try{
      const bytes=new Uint8Array(await file.arrayBuffer());
      if(ext==='pdf')result=await pdfText(bytes);
      else if(ext==='docx')result={text:wordText(await mainPart(bytes))};
      else{
        result={text:decode(bytes)};
        check(!result.text.includes('\0'),'请另存为 UTF-8 文本或直接粘贴文字。');
      }
    }catch(e){
      if(e instanceof InputError)throw e;
      throw new InputError({pdf:'无法读取 PDF，请重新导出或粘贴简历文字。',docx:invalidWord,txt:'文字编码无法识别，请另存为 UTF-8 文本。'}[ext]);
    }
    result.text=result.text.replace(/\r\n?/g,'\n').replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]/g,'').trim();
    check(result.text,'没有提取到正文。图片或扫描件请先识别文字，再粘贴到这里。');
    check(result.text.length<=MAX_TEXT,tooLong);
    if(result.empty?.length)result.warning='第 '+result.empty.join('、')+' 页未提取到文字，请核对并补充。';
    if(result.text.includes('�'))result.warning=(result.warning||'')+'部分字符无法识别，请核对正文。';
    return result;
  };
})();
