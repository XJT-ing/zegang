'use strict';
function wordCrc32(bytes){
  let crc=-1;
  for(const b of bytes){
    crc^=b;
    for(let k=0;k<8;k++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);
  }
  return (~crc)>>>0;
}
function resumeLayout(v){
  const lines=v.text.split(/\r?\n/).map(t=>t.trim()).filter(Boolean);
  const heading=t=>/^(?:基本信息|个人(?:简介|信息|总结|评价|优势)|自我评价|教育(?:背景|经历)|(?:工作|实习|实践|科研|项目|校园|竞赛|志愿|社团|科研与项目|实习与项目)(?:经历|经验|成果|实践)|(?:专业|技术|个人)?技能(?:特长|清单)?|奖励|荣誉奖项|证书|获奖情况|竞赛获奖|论文成果|education|work experience|projects|skills|awards)[：:]?$/i.test(t);
  const point=t=>/^(?:[•●▪◦◆➢]|[-*]\s)\s*/.test(t);
  const dates=t=>/^(?:20\d{2}(?:[.\/年-]\d{1,2}月?)?|至今)(?:\s*[-－至~—–].{1,17})?$/.test(t);
  const out=[],push=(type,text)=>out.push({type,text});
  if(lines[0]?.length<=22&&!heading(lines[0])&&!point(lines[0])&&!/[。，；@]|求职意向|负责|完成|参与|使用|项目描述/.test(lines[0]))push('Title',lines.shift());
  push('Target','应聘　'+[v.company,v.title].filter(Boolean).join(' · '));
  const first=lines.findIndex(heading);
  if(first>0&&first<=6&&lines.slice(0,first).every(t=>t.length<=92&&!point(t)))
    lines.splice(0,first).forEach(t=>push('Contact',t));
  const used=new Set(lines.map(t=>t.replace(/^[•●▪◦◆➢*-]\s*/,'')));
  const facts=[...new Set(v.highlights.map(t=>t.trim().replace(/^[•●▪◦◆➢*-]\s*/,'')))].filter(t=>t&&!used.has(t));
  if(facts.length){push('Heading1','岗位相关经历');for(const t of facts)push('Point','• '+t);}
  lines.forEach((t,i)=>{
    const next=lines[i+1]||'';
    if(heading(t))push('Heading1',t);
    else if(point(t))push('Point','• '+t.replace(/^(?:[•●▪◦◆➢]|[-*]\s)\s*/,''));
    else if(dates(t))push('Date',t);
    else if(t.length<=65&&!/[。，；]$/.test(t)&&(point(next)||dates(next)))push('Project',t);
    else push('Normal',t);
  });
  return out;
}
// OOXML text documents, no remote fonts, macros or external relationships.
// Use ZIP STORE for the small local documents, including the outer archive.
function exportDocuments(variants) {
  const encode=s=>new TextEncoder().encode(s);
  const wordType='application/vnd.openxmlformats-officedocument.wordprocessingml.document';
  function pack(files,type){
    const chunks=[],directory=[];
    let offset=0,size=0;
    for(const [name,content] of files){
      const filename=encode(name);
      const data=typeof content==='string'?encode(content):content;
      const crc=wordCrc32(data);
      const header=new DataView(new ArrayBuffer(30)),index=new DataView(new ArrayBuffer(46));
      header.setUint32(0,0x04034b50,true);
      header.setUint16(4,20,true);header.setUint16(6,0x800,true);
      header.setUint16(12,33,true);header.setUint32(14,crc,true);
      header.setUint32(18,data.length,true);header.setUint32(22,data.length,true);
      header.setUint16(26,filename.length,true);
      index.setUint32(0,0x02014b50,true); index.setUint16(4,20,true);
      new Uint8Array(index.buffer).set(new Uint8Array(header.buffer,4),6);
      index.setUint32(42,offset,true);
      directory.push(index,filename);chunks.push(header,filename,data);
      offset+=30+filename.length+data.length;size+=46+filename.length;
    }
    const tail=new DataView(new ArrayBuffer(22));
    tail.setUint32(0,0x06054b50,true);
    tail.setUint16(8,files.length,true);tail.setUint16(10,files.length,true);
    tail.setUint32(12,size,true);tail.setUint32(16,offset,true);
    return new Blob([...chunks,...directory,tail],{type});
  }
  const ct='<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>';
  const rel='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>';
  const ns='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
  const styleRel='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>';
  const presets=[
    ['Normal',22,'202F32',0,56,false,false],['Title',39,'103D38',0,96,true,true],
    ['Target',25,'076553',0,78,true,true],['Contact',20,'485C5B',0,52,false,true],
    ['Heading1',25,'096554',164,88,true,true],['Project',23,'1C3431',96,32,true,true],
    ['Date',19,'526664',0,38,false,true],['Point',22,'202F32',0,55,false,false]
  ];
  const styles='<w:styles xmlns:w="'+ns+'">'+presets.map(([id,size,color,before,after,bold,keep])=>
    `<w:style w:type="paragraph" w:styleId="${id}" ${id==='Normal'?'w:default="1"':''}>
    <w:name w:val="${id==='Heading1'?'heading 1':id}"/>${id==='Normal'?'':'<w:basedOn w:val="Normal"/>'}
    <w:next w:val="Normal"/><w:qFormat/><w:pPr>${keep?'<w:keepNext/>':''}<w:widowControl/>
    ${id==='Heading1'?'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="3" w:color="94BFB3"/></w:pBdr>':''}
    <w:spacing w:before="${before}" w:after="${after}" w:line="295" w:lineRule="auto"/>
    ${id==='Point'?'<w:ind w:left="305" w:hanging="305"/>':''}${id==='Heading1'?'<w:outlineLvl w:val="0"/>':''}
    </w:pPr><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="微软雅黑"/>
    ${bold?'<w:b/>':''}<w:color w:val="${color}"/><w:sz w:val="${size}"/><w:lang w:eastAsia="zh-CN"/></w:rPr></w:style>`).join('')+'</w:styles>';
  const para=({type,text})=>'<w:p><w:pPr><w:pStyle w:val="'+type+'"/></w:pPr><w:r><w:t xml:space="preserve">'+
    esc(text.replace(/[\u0000-\u0008\u000b-\u001f\ufffe\uffff]/g,''))+'</w:t></w:r></w:p>';
  if(!variants.length||variants.length>3||variants.some(v=>!v.confirmed||!v.text.trim()))throw Error('请先核对并确认每份简历。');
  const docs=variants.map((v,i)=>{
    const title=[v.company,v.title].filter(Boolean).join(' · ');
    const lines=resumeLayout(v).map(para);
    const xml='<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+lines.join('')+
      '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1050" w:bottom="1050" w:left="1150" w:right="1150"/></w:sectPr></w:body></w:document>';
    const doc=pack([['[Content_Types].xml',ct],['_rels/.rels',rel],['word/_rels/document.xml.rels',styleRel],['word/styles.xml',styles],['word/document.xml',xml]],wordType);
    return [String(i+1)+'_'+title.replace(/[^\p{L}\p{N}\-_]+/gu,'_').slice(0,65)+'.docx',doc];
  });
  return docs.length===1?docs[0][1]:Promise.all(docs.map(async ([name,b])=>[name,new Uint8Array(await b.arrayBuffer())])).then(parts=>pack(parts,'application/zip'));
}
