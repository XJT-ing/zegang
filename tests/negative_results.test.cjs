// Exercise the offline report without starting a server or reading per-pair data.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const run = process.env.HISTORY_V2_RUN;
test('offline validation summary and model selection', {skip: !run}, () => {
  assert.match(run, /^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$/);
  const root = path.resolve(__dirname, '../results/history-v2', run);
  const html = fs.readFileSync(path.join(root, '负样本实验结果.html'), 'utf8');
  const metrics = JSON.parse(fs.readFileSync(path.join(root, 'metrics.json'), 'utf8'));
  assert.doesNotMatch(html, /fetch\(|user_id|jd_no|<script[^>]+src=|https?:\/\//);
  const elements = new Map();
  for (const [, id] of html.matchAll(/\bid="([^"]+)"/g)) {
    assert(!elements.has(id));
    elements.set(id, {textContent:'', innerHTML:''});
  }
  const get = id => elements.get(id);
  const select = get('model');
  const options = [];
  select.add = item => options.push(item.value);
  select.addEventListener = (event, callback) => { select[event] = callback; };
  function Option(text, value) { this.text = text; this.value = value; }
  const script = html.match(/<script>([\s\S]+)<\/script>/)[1];
  vm.runInNewContext(script, {document: {getElementById:get}, Option}, {timeout:5000});
  assert.deepEqual(options, Object.keys(metrics.validation));
  assert.equal(select.value, 'N2');
  assert.equal((get('overview').innerHTML.match(/<tr class=/g)||[]).length, 7);
  assert.equal((get('runs').innerHTML.match(/<tr class=/g)||[]).length, 13);
  for (const k of options) {
    select.value = k;
    select.change();
    const m = metrics.validation[k], p = m.classification;
    assert(get('facts').innerHTML.includes(m.auc.toFixed(5)));
    assert(get('threshold').textContent.includes(p.threshold.toFixed(6)));
    for (const n of [p.tn,p.fp,p.fn,p.tp]) assert(get('conf').innerHTML.includes(n.toLocaleString('en-US')));
    for (const id of ['roc','pr']) {
      assert.equal(get(id).innerHTML.match(/<polyline/g).length, 2);
      assert.doesNotMatch(get(id).innerHTML, /NaN|undefined|Infinity/);
    }
  }
  for (const [name, el] of elements) {
    if (name !== 'model') assert(el.textContent || el.innerHTML, name);
  }
});
