"use strict";

const $ = id => document.getElementById(id);
const storageKey = "jobdesk.pinned.v1";
const cards = () => [...$("items").querySelectorAll("article")];
const selected = () => cards().filter(node => node.querySelector(".pick").checked);
function message(text, warn = false) {
  $("status").textContent = text;
  $("status").classList.toggle("warn", warn);
  $("fallback").hidden = true;
  $("fallback").value = "";
}
function read(node) {
  return normalize(Object.fromEntries([...node.querySelectorAll("[name]")].map(el => [el.name, el.value])));
}
function sync() {
  const n = selected().length, total = cards().length;
  $("tray").hidden = total === 0;
  $("all").checked = n === total;
  $("all").indeterminate = n > 0 && n < total;
  $("counter").textContent = `已选 ${n} / ${total} 岗`;
  $("fallback").hidden = true;
}
function add(job, edit = false, top = false) {
  const card = $("card").content.firstElementChild.cloneNode(true);
  const box = card.querySelector(".pick");
  const expand = card.querySelector(".expand");
  const button = card.querySelector(".edit");
  const fields = card.querySelector(".fields");
  box.checked = true;
  box.onchange = sync;
  const preview = () => {
    const {title, company, location, description, requirements} = read(card);
    const missing = (description + requirements).replace(/\s/g, "").length < 15;
    box.ariaLabel = "选择" + (title || "未命名岗位");
    card.querySelector("b").textContent = title || "请填写岗位名称";
    card.querySelector("small").textContent =
      [missing ? "待补正文" : "",company, location].filter(Boolean).join(" · ") || "请核对岗位正文";
    card.querySelector("small").classList.toggle("missing", missing);
    $("fallback").hidden = true;
  };
  for (const input of fields.querySelectorAll("[name]")) {
    input.maxLength = limits[input.name];
    input.value = normalize(job)[input.name];
    input.oninput = preview;
  }
  function show(open) {
    fields.hidden = !open;
    button.textContent = open ? "收起" : "编辑";
    expand.setAttribute("aria-expanded", String(open));
    if (open) fields.querySelector("input").focus();
  }
  button.onclick = expand.onclick = () => show(fields.hidden);
  if (top) $("items").prepend(card);
  else $("items").append(card);
  preview();
  if (edit) {
    sync();
    show(true);
  }
}

$("capture").onclick = async () => {
  $("capture").disabled = true;
  try {
    const [tab] = await chrome.tabs.query({active:true, currentWindow:true});
    if (!/^https?:\/\//i.test(tab?.url || "")) throw Error();
    const [{result}] = await chrome.scripting.executeScript({target:{tabId:tab.id}, func:readPage});
    const list = dedupe(result.jobs);
    if (!list.length) {
      message("未找到岗位。可选中网页上的岗位原文再读取，或手动填写。", true);
      return;
    }
    const current = cards().map(read);
    const jobs = dedupe(current.concat(list)).slice(dedupe(current).length);
    const room = Math.max(0, 50 - current.length);
    const accepted = jobs.slice(0, room);
    const kind = {selection:"所选文字", cards:"岗位卡片", detail:"职位详情"}[result.kind];
    accepted.forEach(job => add(job, !job.title));
    sync();
    const overflow = accepted.length < jobs.length || result.jobs.length === 50;
    message(`${kind}新增 ${accepted.length} 岗，跳过 ${list.length - jobs.length} 条重复。` +
      (overflow ? "最多读取或暂存 50 岗，请分批处理。" : "请核对名称、正文与来源。"), overflow);
  } catch {
    message("无法读取此页。请打开允许收录的普通招聘网页，或手动填写。", true);
  } finally { $("capture").disabled = false; }
};
$("manual").onclick = () => {
  if (cards().length >= 50) return message("已达 50 岗，请先导出并清空。", true);
  add({}, true, true);
  message("请粘贴岗位信息。请勿填写个人简历、联系方式或登录凭据。");
};
$("all").onchange = () => {
  for (const card of cards()) card.querySelector(".pick").checked = $("all").checked;
  sync();
};
$("clear").onclick = () => {
  if (cards().length && !confirm("清空当前岗位和本机暂存？")) return;
  $("items").replaceChildren();
  sync();
  try {
    localStorage.removeItem(storageKey);
    message("已清空岗位和暂存。");
  } catch { message("暂存不可用，未能确认本机暂存是否清空。", true); }
};

function onExport(id, action) {
  $(id).onclick = async () => {
    let text;
    try { text = bundle(selected().map(read)); }
    catch (err) { message(err.message, true); return; }
    try { await action(text, JSON.parse(text).jobs.length); }
    catch { message("操作未成功。请尝试下载 JSON 或复制。", true); }
  };
}
onExport("save", (text, n) => {
  localStorage.setItem(storageKey, JSON.stringify({time: Date.now(), jobs:JSON.parse(text).jobs}));
  message(`暂存已更新为这 ${n} 岗。可关闭弹窗，换页后继续读取。`);
});
onExport("download", (text, n) => {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], {type:"application/json;charset=utf-8"}));
  link.download = "jobdesk-jobs.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  message(`已请求下载 ${n} 岗。请在求职工作台导入 JSON。`);
});
onExport("copy", async (text, n) => {
  try {
    await navigator.clipboard.writeText(text);
    message(`已复制 ${n} 岗，可粘贴到求职工作台。`);
  } catch {
    message("请按 Ctrl+C 手动复制下方已选文字。", true);
    $("fallback").hidden = false;
    $("fallback").value = text;
    $("fallback").select();
  }
});

try {
  const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
  if (saved && Date.now() - saved.time < 86400000 && Array.isArray(saved.jobs)) {
    dedupe(saved.jobs.slice(0,50)).forEach(job => add(job));
    message("已恢复上次暂存。再次暂存将用当前勾选的岗位替换旧内容。");
  } else if (saved) localStorage.removeItem(storageKey);
} catch { message("无法恢复暂存，仍可读取或手动添加。", true); }
sync();
