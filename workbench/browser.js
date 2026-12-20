'use strict';
// Standalone sampler for the public build. No account, persistence or network API.
(()=>{
  const feed=globalThis.DEMO_FEED;
  const current=feed?.scope==='public-listings-v1'||feed?.scope==='practice-v2';
  if(!current&&feed?.scope!=='self-authored-demo')throw Error('体验岗位源异常');
  const dictionary=Object.fromEntries(['STM32','串口通信','Python','OpenCV','PyTorch','Excel','SQL','C++','JavaScript','Java',
    'Linux','Git','ROS','PCB','示波器','硬件联调','单片机','传感器','图像处理','目标检测','图像分割','用户研究',
    '数据清洗','可视化','活动策划','用户访谈','自动化测试','PWM','定时器','中断','机器学习','深度学习','Matlab',
    'Vue','React','Docker','SolidWorks','Verilog','剪辑','文案','财务分析','会计'].map(t=>[t,[norm(t)]]));
  Object.assign(dictionary,{'串口通信':['串口','uart','usart'],'C++':['c++','cpp'],'JavaScript':['javascript','js'],'可视化':['可视化','tableau','power bi']});
  if(current)Object.assign(dictionary,feed.dictionary);
  const degrees=['','大专','本科','硕士','博士'],digit=x=>Number(x)||'零一二三四五六七'.indexOf(x==='两'?'二':x);
  const dayRE=/(?:每周|一周|周出勤|周到岗)\D{0,7}?([一二两三四五六七1-7])\s*[天日]/;
  function intent(input){
    const text=input.normalize('NFKC').trim(),out={};
    const cities=text.match(/深圳|广州|上海|北京|东莞|杭州|成都|南京|苏州|武汉|佛山|珠海|长沙|惠州|西安|厦门|重庆|天津|远程/g);
    const year=text.match(/(?:20)?(\d{2})\s*(?:年毕业|届)/),days=text.match(dayRE);
    const degree=text.match(/大专|本科|硕士|博士|研究生|专科/)?.[0];
    if(cities)out.city=[...new Set(cities)].join('、');
    if(degree)out.degree=degree==='研究生'?'硕士':degree==='专科'?'大专':degree;
    if(year)out.year=2000+Number(year[1]);
    if(days)out.days=digit(days[1]);
    const rest=text.replace(year?.[0]||'','').replace(days?.[0]||'','').replace(degree||'','')
      .replace(/我想找|希望|想做|想找|想要|正在找|实习生?|工作|岗位|方向|最多|到岗|可以去|在校|就读|找个|找一份/g,'');
    const parts=rest.split(/[，。,\s、/；;]+/).map(x=>{for(const city of cities||[])x=x.replace(city,'');return x.replace(/^(?:我|是|在|市|的|找)+|的$/g,'');}).filter(Boolean);
    if(parts.length)out.direction=parts.join('、').slice(0,120);
    return out;
  }
  function imported(j){
    const lines=bodyOf(j).split(/[\n。；;]/).map(x=>x.trim()).filter(Boolean);
    const role=/实习/.test(j.title)?'实习':/全职|兼职/.exec(j.title)?.[0]||lines[0]?.match(/^(全职|实习|兼职)(?:，|$)/)?.[1]||'待核实';
    const info={items:[],unknown:[],role,role_quote:role==='待核实'?'':(j.title.includes(role)?j.title:lines[0])};
    const result={...j,source:'import',info,years:[],days:0,degree:0};
    const rules=[
      ['degree','学历',/(?:学历要求[：:]?\s*|最低学历[：:]?\s*|^|[，,\s])(大专|本科|硕士|博士|专科)(?:及以上|以上|学历|[，,]|$)/,x=>x],
      ['year','毕业届别',/(20\d\d)\s*届/,x=>x+' 届'],
      ['days','每周出勤',dayRE,x=>digit(x)+' 天']
    ];
    for(const [field,label,re,show] of rules){
      const hard=new Set();
      for(const quote of lines){
        const m=quote.match(re);
        if(!m)continue;
        const context=quote.slice(0,m.index+m[0].length).split(/[，,]/).at(-1);
        const suffix=quote.slice(m.index+m[0].length).split(/[，,]/)[0];
        const soft=/优先|更佳|加分|不限|不要求|可协商|最好|不限制/.test(context+suffix);
        const uncertain=field==='year'&&/(?:至|[-~、或])\s*(?:20)?\d\d/.test(quote)||field==='degree'&&/或|、|不限/.test(quote);
        const kind=soft?'偏好':uncertain?'待核实':'要求';
        info.items.push({field,label,summary:show(m[1]),kind,source:'自行导入',quote:clip(quote,220)});
        if(kind==='要求')hard.add(m[1]);
      }
      if(hard.size!==1){info.unknown.push(label);continue;}
      const x=[...hard][0];
      if(field==='year')result.years=[+x];
      if(field==='days')result.days=digit(x);
      if(field==='degree')result.degree=degrees.indexOf(x==='专科'?'大专':x);
    }
    return result;
  }
  const terms=t=>norm(t||'').split(/[、,，/;\s]+/).filter(Boolean);
  function rank({preferences:p,resume,imported:own}){
    const jobs=[],date=new Date(Date.now()+8*3600e3).toISOString().slice(0,10);
    const dirs=terms(p.direction),cities=terms(p.city),lines=resume.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    let conflicts=0,expired=0;
    const active=current?datedPool(feed,date).map(x=>x.job):feed.jobs;
    const candidates=[...(p.source==='import'?[]:active),...(['campus','market'].includes(p.source)?[]:own.map(imported))];
    const evidenceFor=(line,w)=>{
      const idx=mentionAt(line,w);
      return idx>=0&&!/(?:没有|未曾|不会|没用过|未用过|不熟悉|没有接触|未使用|未掌握|没做过).{0,8}$/.test(norm(line).slice(0,idx));
    };
    for(const j of candidates){
      if(j.end&&j.end<date){expired++;continue;}
      const title=norm(j.title),body=norm(bodyOf(j)),location=norm(j.location),warnings=[],reasons=[];
      const related={'计算机视觉':['目标检测','图像','视觉算法','视觉感知','重建','画质','分割','多模态视觉'],'嵌入式':['固件','电路','单片机','驱动开发','pcb','mcu','硬件'],'机器人':['具身','运控','机械臂','感知','slam'],'数据分析':['可视化','sql','数据科学','指标体系'],'产品运营':['用户运营','内容运营','用户研究','产品经理']};
      const head=dirs.some(x=>title.includes(x)),direction=head||dirs.some(x=>body.includes(x));
      const near=dirs.some(x=>related[x]?.some(t=>(title+' '+body).includes(t)));
      const city=cities.some(x=>location.includes(x));
      if(p.degree&&degrees.indexOf(p.degree)<j.degree)warnings.push('最低学历为'+degrees[j.degree]);
      if(p.days&&p.days<j.days)warnings.push('每周要求 '+j.days+' 天，超过可到岗时间');
      if(p.months&&p.months<j.months)warnings.push('实习需 '+j.months+' 个月，超过可实习时间');
      if(p.year&&j.years.length&&!j.years.includes(p.year))warnings.push('要求 '+j.years.join('、')+' 届');
      if(j.info.role==='全职')warnings.push('职位标注为全职，请确认是否接受实习');
      const conflict=!!warnings.length;
      if(conflict)conflicts++;
      if(p.mode==='strict'&&(conflict||(dirs.length&&!direction)||(cities.length&&!city)))continue;
      const skills=j.source==='market'?j.skills:Object.keys(dictionary).filter(x=>mentionAt(title+' '+body,x)>=0);
      const facts=(p.facts||[]).filter(x=>x.id===j.id).map(x=>x.text);
      const evidence=[],matched=[],missing=[];
      for(const w of skills){
        const line=lines.find(x=>evidenceFor(x,w))||facts.find(x=>evidenceFor(x,w));
        if(line){matched.push(w);if(!evidence.includes(line))evidence.push(line);}
        else missing.push(w);
      }
      if(direction)reasons.push(head?'职位名称符合方向':'岗位摘要提到意向词');else if(near)reasons.push('相关方向，需核对任务');
      if(city)reasons.push('城市符合');
      if(matched.length)reasons.push('经历提到 '+matched.join('、'));
      if(cities.length&&!city)warnings.push(location?'城市与意向不同':'城市待核实');
      if(dirs.length&&!direction&&!near)warnings.push('方向未直接命中');
      const check=j.info.unknown.length||!p.degree||!p.days||!p.year||(current&&!p.months)||j.info.role==='待核实';
      const conditions={...j.info,status:conflict?'条件冲突':check?'待核实':'已知条件符合'};
      const score=(head?36:direction?22:near?16:0)+(city?10:0)+Math.min(6,matched.length)*4+(p.days&&j.days&&p.days>=j.days?2:0);
      jobs.push({...j,conditions,score,baseScore:score-Math.min(6,matched.length)*4,matched,missing,reasons,warnings,evidence:evidence.slice(0,4).map(x=>clip(x,360)),conflict});
    }
    jobs.sort((a,b)=>Number(a.conflict)-Number(b.conflict)||b.score-a.score);
    return {jobs,total:jobs.length,conflicts,expired,policy:'browser-v1'};
  }
  window.ZeGangDemo=async (path,body,ext)=>{
    if(path==='catalog')return {date:feed.as_of,groups:feed.jobs.length,aliases:dictionary,market:current?feed:null,
      example:'示例同学  ·  2027 届本科\n项目经历\n智能小车\n- 用 Python 记录传感器数据，复现设备异常。\n图像处理课程设计\n- 用 OpenCV 处理图像，整理误检样本。',model_message:'本页按方向、城市、已知门槛和技能词排序。缺失条件需向招聘方确认。'};
    if(path==='intent')return intent(body.text);
    if(path==='search')return rank(body);
    if(path==='resume'){
      if(ext!=='txt'||body.size>8388608)throw Error('体验版支持 8 MB 内的 TXT，其他格式请粘贴文字。');
      const text=(await body.text()).trim();
      if(!text||text.length>40000||/[\x00�]/.test(text))throw Error('请上传 UTF-8 纯文本，或直接粘贴 1 至 40000 字。');
      return {text};
    }
    if(path==='export')return exportDocuments(body.variants);
    throw Error('该功能仅限本机版。');
  };
})();
