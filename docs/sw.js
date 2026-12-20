'use strict';
// Cache a single public document at this site's scope. No user text, APIs or external links.
const home = self.registration.scope;
const index = new URL('index.html', home).href;
const store = 'zegang-public-' + new URL(home).pathname;

async function remember(res) {
  if (!res.ok || res.redirected || !res.headers.get('content-type')?.includes('text/html')) return;
  const check = await res.clone().text();
  if (!check.includes('globalThis.DEMO_FEED=') || !check.includes('id="jobsHome"')) return;
  const cache = await caches.open(store);
  await cache.put(home, res);
}

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const response = await fetch(index, {cache:'reload', credentials:'omit'});
    await remember(response);
    if (!await (await caches.open(store)).match(home)) throw Error('No verified page available');
    await self.skipWaiting();
  })());
});
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET' || req.mode !== 'navigate') return;
  const target = new URL(req.url);
  target.search = '';
  target.hash = '';
  if (target.href !== home && target.href !== index) return;
  event.respondWith((async () => {
    let res;
    try {
      res = await fetch(index, {cache:'no-cache', credentials:'omit'});
    } catch {
      return (await (await caches.open(store)).match(home)) || Response.error();
    }
    if (res.status === 404 || res.status === 410) {
      await caches.delete(store).catch(() => {});
    } else {
      await remember(res.clone()).catch(() => {});
    }
    return res;
  })());
});
