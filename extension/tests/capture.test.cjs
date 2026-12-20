"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const {readPage, normalize, dedupe, bundle} = require("../capture.js");
const manifest = require("../manifest.json");

function fixture({selection = "", cards = [], scripts = [], protocol = "https:"} = {}) {
  globalThis.location = {protocol, href:"https://jobs.example/list?ref=42#top"};
  globalThis.window = {getSelection:() => selection};
  globalThis.document = {querySelectorAll: selector =>
    selector.includes("ld+json") ? scripts.map(textContent => ({textContent})) : cards};
  return readPage();
}

test("only activeTab and scripting", () => {
  assert.deepEqual(manifest.permissions, ["activeTab", "scripting"]);
  assert.equal(manifest.host_permissions, undefined);
  assert.equal(manifest.content_scripts, undefined);
  assert.equal(manifest.background, undefined);
});
test("block browser pages, prefer selected text to all other data", () => {
  assert.deepEqual(fixture({protocol:"chrome:",selection:"test"}).jobs, []);
  const output = fixture({selection:"视觉实习生\n使用 OpenCV 评估实验结果。",cards:[{}]});
  assert.equal(output.kind, "selection");
  assert.deepEqual(output.jobs, [{title:"视觉实习生", description:"使用 OpenCV 评估实验结果。",url:"https://jobs.example/list"}]);
  assert.equal(fixture({selection:"岗位职责\n实习三个月。"}).jobs[0].title, "");
});
test("read visible fields, skip hidden and nested cards, leave missing JD empty", () => {
  const item = {getClientRects:() => [1], matches:() => false,
    querySelector: s => s.includes(".job-title,") && {innerText:"图像实习生",getClientRects:() => [1]},
    contains:() => true};
  const list = fixture({cards:[{getClientRects:() => []},item,item]});
  assert.equal(list.jobs.length,1);
  assert.equal(list.jobs[0].title,"图像实习生");
  assert.equal(list.jobs[0].description,"");
});
test("JSON-LD detail, graph, invalid JSON, HTML and credentials", () => {
  const job = {"@type":["JobPosting"], title:"算法实习", description:"<b>CV</b><br />A &amp; B",
    hiringOrganization:{name:"示例组织"}, jobLocation:[{address:{addressLocality:"广州"}}],
    qualifications:"OpenCV",url:"/job/22?source=first#x"};
  const obj = {"@graph":[{"@type":"Article",title:"News"},{mainEntity:job}]};
  const output = fixture({scripts:["invalid", JSON.stringify(obj)]});
  assert.equal(output.kind,"detail");
  assert.deepEqual(output.jobs, [{title:"算法实习", company:"示例组织", location:"广州",
    description:"CV\nA & B", requirements:"OpenCV", url:"https://jobs.example/job/22"}]);
  for (const url of ["https://user:key@site.example/","file:///local","javascript:void(0)"]) {
    assert.equal(normalize({url}).url,"");
  }
});
test("only six fields are exported; exact repeats collapse, different cities and duties stay separate", () => {
  const job = {title:"图像算法实习生",description:"图像处理",location:"深圳",secret:"omit"};
  const output = JSON.parse(bundle([job,job,{...job, location:"上海"},{...job,description:"图像分割"}]));
  assert.equal(output.schema,"jobdesk.jobs.v1");
  assert.equal(output.jobs.length,3);
  assert.deepEqual(Object.keys(output.jobs[0]), ["title","company","location","description","requirements","url"]);
  assert.equal(dedupe([job,{...job, title:" 图像算法实习生 "}]).length,1);
  assert.throws(() => bundle([]), /请勾选/);
  assert.throws(() => bundle([{title:"  "}]),/岗位填写/);
  assert.throws(() => bundle(Array.from({length:51}, (_, i) => ({title:"实习"+i}))), /50/);
});
