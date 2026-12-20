"use strict";

// Chrome serializes the function when injecting it. Keep dependencies inside
// this function. No access to anything outside the current main document.
function readPage() {
  if (!/^https?:$/.test(location.protocol)) return {kind:"blocked", jobs:[]};
  const clip = (value, n = 10000) => typeof value === "string" ? value.trim().slice(0, n) : "";
  const first = value => Array.isArray(value) ? value[0] : value;

  // Keep only HTTP(S) origin and path. Do not attach a single list URL to
  // unrelated job cards, since query strings may carry search/session data.
  function source(value) {
    try {
      const u = new URL(clip(value, 2000), location.href);
      const shortened = u.origin + u.pathname;
      return /^https?:$/.test(u.protocol) && !u.username && !u.password && shortened.length <= 2000 ? shortened : "";
    } catch { return ""; }
  }
  const selected = clip(window.getSelection()?.toString(), 14000);
  if (selected) {
    const lines = selected.split(/\n+/).map(line => line.trim()).filter(Boolean);
    const heading = lines[0].length <= 55 && !/[，。！？；：:]|^(任职要求|职位描述|岗位职责|工作内容|招聘要求)$/.test(lines[0]);
    return {kind:"selection", jobs:[{
      title:heading ? lines.shift() : "", description:lines.join("\n"),
      url:source(location.href)
    }]};
  }

  // Extract only job-specific fields, never the page's full text.
  const jobs = [];
  const visible = el => el.getClientRects().length > 0 &&
    (typeof el.checkVisibility !== "function" ||
      el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}));
  function field(card, selector, n = 180) {
    const el = card.querySelector(selector);
    return el && visible(el) ? clip(el.innerText, n) : "";
  }
  const cards = document.querySelectorAll(
    '[itemtype$="/JobPosting"], .job-card, .job-card-wrapper, .job-item, .job-list-item, .job-posting, [data-job-id], [data-job-card]'
  );
  const covered = new Set();
  for (const card of cards) {
    if (jobs.length >= 50) break;
    if ([...covered].some(parent => parent.contains(card))) continue;
    if (!visible(card)) continue;
    const title = field(card, '.job-title, .job-name, .position-name, [itemprop="title"], [data-job-title]') ||
      field(card, "h2, h3, h4");
    if (!title) continue;
    const link = card.matches("a[href]") ? card :
      card.querySelector('a.job-title[href], a.job-name[href], [itemprop="url"][href], a[href*="job"], a[href*="position"]');
    jobs.push({
      title, company:field(card, '.company-name, .company-title, [itemprop="hiringOrganization"], [data-company]'),
      location:field(card, '.job-area, .job-location, .job-city, [itemprop="jobLocation"], [data-location]'),
      description:field(card, '.job-description, .job-desc, [itemprop="description"], [data-job-description]', 10000),
      requirements:field(card, '.job-requirements, [itemprop="qualifications"], [data-requirements]', 5000),
      url:link?.href && source(link.href) !== source(location.href) ? source(link.href) : ""
    });
    covered.add(card);
  }

  // A single detail may include recommendation cards. Prefer the posting
  // itself over related roles. Do not inject markup or create a detached DOM.
  const entities = {amp:"&", lt:"<", gt:">", quot:'"', apos:"'", "#39":"'", nbsp:" "};
  function plain(value) {
    return clip(value, 30000).replace(/<\s*\/?(br|p|div|li|h[1-6])\b[^>]*>/gi,"\n")
      .replace(/<[^>]{0,500}>/g,"").replace(/&(amp|lt|gt|quot|apos|#39|nbsp);/gi,
        (_, key) => entities[key.toLowerCase()]).replace(/[ \t]+/g, " ").replace(/\n\s*\n/g,"\n").trim().slice(0,10000);
  }
  const structured = [];
  function inspect(obj, depth = 0) {
    if (depth > 5 || !obj || typeof obj !== "object" || structured.length >= 50) return;
    if (Array.isArray(obj)) {
      for (const child of obj.slice(0,100)) inspect(child, depth + 1);
      return;
    }
    if ([obj["@type"]].flat().includes("JobPosting") && clip(obj.title)) {
      const place = first(obj.jobLocation);
      const org = first(obj.hiringOrganization);
      const address = place?.address;
      structured.push({
        title:plain(obj.title), company:plain(org?.name || org),
        location:clip(address?.addressLocality || address?.addressRegion || place?.name || address || place, 180),
        description:plain(obj.description), requirements:plain(obj.qualifications || obj.skills),
        url:source(obj.url || location.href)
      });
    }
    for (const key of ["@graph","mainEntity"]) inspect(obj[key], depth + 1);
  }
  for (const script of Array.from(document.querySelectorAll('script[type="application/ld+json"]')).slice(0,12)) {
    const raw = script.textContent;
    if (!raw || raw.length > 350000) continue;
    try { inspect(JSON.parse(raw)); } catch { /* Malformed JSON-LD can be skipped. */ }
  }
  if (structured.length === 1 && structured[0].description) return {kind:"detail", jobs:structured};
  if (jobs.length) return {kind:"cards", jobs};
  return {kind:"detail", jobs:structured};
}

const limits = {title:180, company:180, location:180, description:10000, requirements:5000, url:2000};
function normalize(job) {
  const out = {};
  for (const [key, max] of Object.entries(limits)) {
    out[key] = typeof job?.[key] === "string"
      ? job[key].replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, " ").trim().slice(0,max) : "";
  }
  const raw = out.url;
  out.url = "";
  try {
    const u = new URL(raw);
    const shortened = u.origin + u.pathname;
    if (/^https?:$/.test(u.protocol) && !u.username && !u.password && shortened.length <= limits.url) out.url = shortened;
  } catch { /* A source URL is optional. */ }
  return out;
}

function dedupe(items) {
  const seen = new Set();
  return items.map(normalize).filter(item => {
    const key = JSON.stringify(Object.values(item).map(s => s.replace(/\s+/g," ").toLowerCase()));
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function bundle(items) {
  const jobs = dedupe(items);
  if (!jobs.length) throw Error("请勾选岗位。");
  if (jobs.length > 50) throw Error("单次最多 50 岗，请分批导出。");
  if (jobs.some(job => !job.title)) throw Error("请为每个已选岗位填写名称。");
  return JSON.stringify({schema:"jobdesk.jobs.v1", jobs}, null, 2);
}

if (typeof module !== "undefined") module.exports = {readPage, normalize, dedupe, bundle};
