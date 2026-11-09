/* IC mobile refresh: do not cache HTML navigation pages. */
const CACHE='ic-cms-20261107-v1';
self.addEventListener('install',event=>{
  event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(['/manifest.webmanifest','/assets/icon-192.png'])));
  self.skipWaiting();
});
self.addEventListener('activate',event=>{
  event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key!==CACHE).map(key=>caches.delete(key)))));
  self.clients.claim();
});
self.addEventListener('fetch',event=>{
  const url=new URL(event.request.url);
  if(url.origin!==self.location.origin || event.request.method!=='GET' || url.pathname.startsWith('/api/') || url.pathname.startsWith('/admin') || url.pathname.startsWith('/certificates/'))return;
  if(event.request.mode==='navigate'){
    event.respondWith(fetch(new Request(event.request,{cache:'no-store'})).catch(()=>new Response('<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Offline</title><body style="background:#101215;color:#f4f2ed;font:16px system-ui;padding:30px"><h1>You are offline</h1><p>Reconnect to open The Innovation Circuit website.</p></body></html>',{headers:{'Content-Type':'text/html; charset=utf-8'}})));
  }
});
