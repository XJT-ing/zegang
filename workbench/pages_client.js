// Runs only in the single-page build. No registration when opening the file directly.
;(() => {
  if (location.protocol==='file:' || !isSecureContext || !('serviceWorker' in navigator)) return;
  const home = new URL('./',location.href);
  let ready = false;
  function paint(){
    const hint = document.getElementById('offlineHint');
    if (!hint || !ready) return;
    hint.textContent = navigator.onLine ? '本浏览器已缓存岗位页，可离线再打开。' : '正在离线使用，核对原岗需要联网。';
  }
  navigator.serviceWorker.register(new URL('sw.js',home),{scope:home.href,updateViaCache:'none'})
    .then(()=>navigator.serviceWorker.ready).then(async registration=>{
      if (registration.scope !== home.href) return;
      const cache = await caches.open('zegang-public-'+home.pathname);
      ready = !!(await cache.match(home.href));
      if (ready) document.documentElement.dataset.offlineReady = 'yes';
      paint();
    }).catch(()=>{ /* Opening the page does not require storage permission. */ });
  window.addEventListener('online',paint);
  window.addEventListener('offline',paint);
})();
