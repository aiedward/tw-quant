// 殼層 cache-first;資料 JSON network-first(離線時退回上次快取)
const SHELL = 'shell-v1', DATA = 'data-v1'
self.addEventListener('install', (e) => { self.skipWaiting() })
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => ![SHELL, DATA].includes(k)).map((k) => caches.delete(k)))).then(() => self.clients.claim()))
})
self.addEventListener('fetch', (e) => {
  const req = e.request
  if (req.method !== 'GET') return
  const url = new URL(req.url)
  if (url.origin !== location.origin) return // 報價代理等跨網域請求不快取
  const isData = url.pathname.includes('/data/')
  e.respondWith((async () => {
    const cache = await caches.open(isData ? DATA : SHELL)
    if (isData) {
      try { const r = await fetch(req); cache.put(req, r.clone()); return r } catch { return (await cache.match(req)) || Response.error() }
    }
    const hit = await cache.match(req)
    const net = fetch(req).then((r) => { if (r.ok) cache.put(req, r.clone()); return r }).catch(() => hit)
    return hit || net
  })())
})
