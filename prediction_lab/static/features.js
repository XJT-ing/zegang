import {names,amount} from './views.js';

const title='jd_title + jd_sub_type', body='job_description';
const pay='desired_salary_code · min_salary · max_salary';
const years='start_date · work_start_year';
const demand=years+' · min_years_code';
const edu='degree · min_edu_level';
const missingText='任一向量为空时相似度为 0';
const missingEdu='任一编码缺失，置 0 并标学历未知';
const missingYear='任一方年限无效，置 0 并标年限未知';
const missingPay='任一区间无效，置 0 并标薪资未知';
const validPay='期望薪资可解码且 0 < 岗位下限 ≤ 岗位上限';
const fields = {
  intent_title:['desired_roles · '+title,'cos(意向方向集合, 标题与岗位子类)',missingText],
  exp_title:['experience · '+title,'cos(个人经历, 标题与岗位子类)',missingText],
  intent_body96:['desired_roles · '+body,'cos(意向方向集合, 职责前 96 字)',missingText],
  exp_body96:['experience · '+body,'cos(个人经历, 职责前 96 字)',missingText],
  city_match:['desired_cities · city','岗位城市 ∈ 意向城市列表','列表为空记 0'],
  live_match:['live_city_id · city','居住城市 = 岗位城市','没有匹配到相同城市记 0'],
  first_city:['desired_cities · city','首个意向城市 = 岗位城市','空列表用空串作首项'],
  role_match:['desired_roles · jd_sub_type','岗位子类 ∈ 意向方向列表','列表为空记 0'],
  current_role_match:['current_role · jd_sub_type','当前方向 = 非空岗位子类','岗位子类缺失记 0'],
  role_unknown:['jd_sub_type','岗位子类缺失','缺失记 1，否则记 0'],
  degree_gap:[edu,'个人学历编码 − 岗位最低学历编码',missingEdu],
  degree_low:[edu,'学历差 < 0',missingEdu],
  degree_unknown:[edu,'任一学历未能映射','缺失或无法编码记 1'],
  years_gap:[demand,'工龄 − 岗位最低年限',missingYear],
  years_low:[demand,'工龄差 < 0',missingYear],
  years_unknown:[demand,'工龄或岗位最低年限无效','任一无效记 1'],
  pay_overlap:[pay,'岗位下限 ≤ 期望上限 且 岗位上限 ≥ 期望下限',missingPay],
  pay_low:[pay,'岗位上限 < 期望下限',missingPay],
  pay_shortfall:[pay,'max(0, 期望下限 − 岗位上限) ÷ max(期望下限, 1)',missingPay],
  pay_unknown:[pay,'区间有效条件不成立','有效记 0，否则记 1'],
  n_cities:['desired_cities','意向城市列表长度','空列表记 0'],
  n_roles:['desired_roles','意向方向列表长度','空列表记 0'],
  exp_chars_log:['experience','ln(1 + 经历原文字符数)','空文本按长度 0 计算'],
  exp_missing:['experience','经历原文长度 = 0','缺失或空文本记 1'],
  career_years:[years,'发布年份 − 开始工作年份','缺失或超出 0–60 年记 0'],
  career_unknown:[years,'无法计算工龄或工龄超出 0–60 年','无效记 1，否则记 0'],
  body_chars_log:[body,'ln(1 + 职责全文字符数)','空文本按长度 0 计算'],
  body_missing:[body,'职责原文长度 = 0','缺失或空文本记 1'],
  title_chars:['jd_title','岗位标题原文字符数','不含岗位子类，缺失填 0'],
  positions_log:['require_nums','ln(1 + 招聘人数)','非有限值或人数 ≥ 999 时按 0 计算'],
  positions_unknown:['require_nums','人数非有限或 ≥ 999','无效记 1，否则记 0'],
  salary_min_log:['min_salary · max_salary','ln(1 + 岗位薪资下限)','下限非正、上限低于下限或缺失记 0'],
  salary_spread:['min_salary · max_salary','ln(岗位上限 ÷ 岗位下限)','岗位薪资区间无效时记 0'],
  min_degree:['min_edu_level','最低学历映射为等级编码','未映射记 0，另查学历未知'],
  required_years:['min_years_code','103、305、510、1099 分别映射至 1、3、5、10 年','未映射记 0，另查年限未知']
};
const groups=[
  ['文本相似度',4,'使用训练集固定的字符 2–3 元 TF-IDF 词表。文本经 NFKC 归一化、转小写、空白与竖线合并，再截取职责前 96 字。cos 为余弦相似度。'],
  ['意向偏好',6,'城市和岗位方向使用原有编码比较。集合命中与首选城市分别计算。'],
  ['学历匹配',3,'学历按有序等级计算。大专为 3，本科为 4，硕士为 5，博士为 6。请结合未知标记区分零差距与无数据。'],
  ['年限匹配',3,'工龄取岗位发布年份减开始工作年份。只有 0–60 年有效，本例按 2019 − 2017 计算。'],
  ['薪资匹配',4,'有效区间要求'+validPay+'。边界相等计作重叠。'],
  ['求职者属性',6,'长度类特征取原文字数。ln 为自然对数，加 1 后再取对数，空文本可取 0。'],
  ['岗位属性',9,'标题和职责长度使用全文，区别于相似度截断长度。岗位薪资上限必须不低于正的下限。']
];
const num=v=>Number(v.toFixed(6));
export function contextLine(s,c) {
  const range=c.salaries.find(v=>v.code===s.pay).range;
  return `虚构求职者 · ${s.degree==='未知'?'学历未知':s.degree} · ${range?range.map(amount).join('–')+' 元 / 月':'期望月薪未知'}`;
}
export function dictionary(s,c) {
  const index=s.group;
  const start=groups.slice(0,index).reduce((n,g)=>n+g[1],0);
  const [name,count,notes]=groups[index];
  const jobs=s.data.current.jobs;
  const rows=c.columns.slice(start,start+count).map((key,i)=>{
    const [source,formula,missing]=fields[key];
    const values=jobs.map((job,j)=>{
      const v=job.features[start+i],base=s.data.original.jobs[j].features[start+i];
      return `<td class="number ${v!==base?'hot':''}">${v===base?'':`<small>原值 ${num(base)}</small>`}${num(v)}</td>`;
    });
    return `<tr data-feature="${key}"><th>${names[key]}<code>${key}</code></th><td>${formula}<code>${source}</code></td>
      <td>${missing}</td>${values.join('')}</tr>`;
  }).join('');
  return `<div class="line sectionTitle"><h2>35 项特征从哪里来？</h2><button class="link" data-open="predict">修改双岗条件 →</button></div>
    <div class="panel sheet">
      <div class="filters">${groups.map(([group,n],i)=>`<button data-group="${i}" aria-pressed="${index===i}">${group} <b>${n}</b></button>`).join('')}</div>
      <div class="line topic"><strong>${name} · ${count} 项</strong><small>${contextLine(s,c)}</small></div>
      <p class="method">${notes}</p>
      <div class="scroll"><table class="research dictionary"><thead><tr>
        <th>特征与列名</th><th>计算方式与来源字段</th><th>缺失处理</th><th>A 数据分析</th><th>B 运营分析</th>
      </tr></thead><tbody>${rows}</tbody></table></div>
      <p class="note">条件成立记 1，否则记 0。最终按冻结顺序转为 35 列 float32，剩余空值填 0。绿色数值表示相对默认档案发生变化。</p>
    </div>`;
}
