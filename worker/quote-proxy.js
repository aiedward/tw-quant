// Cloudflare Worker:代理 TWSE MIS 即時報價,解決瀏覽器 CORS。
// 部署:wrangler deploy;變數 ALLOW_ORIGIN = https://<你的帳號>.github.io
// GET /quote?ex=tse_2330.tw|otc_6488.tw  →  { quotes: { "2330": { price, prev, open, high, low, vol, time } } }
export default {
  async fetch(req, env) {
    const origin = env.ALLOW_ORIGIN || '*'
    const cors = { 'Access-Control-Allow-Origin': origin, 'Vary': 'Origin' }
    if (req.method === 'OPTIONS') return new Response(null, { headers: { ...cors, 'Access-Control-Allow-Methods': 'GET' } })
    const url = new URL(req.url)
    if (url.pathname !== '/quote') return new Response('not found', { status: 404, headers: cors })
    const ex = url.searchParams.get('ex') || ''
    if (!/^[a-z]{3}_\d{4,6}[A-Z]?\.tw(\|[a-z]{3}_\d{4,6}[A-Z]?\.tw){0,49}$/.test(ex)) return new Response('bad ex', { status: 400, headers: cors })

    const cache = caches.default
    const key = new Request(`https://cache.local/quote?ex=${ex}`)
    let hit = await cache.match(key)
    if (hit) return new Response(hit.body, { headers: { ...cors, 'Content-Type': 'application/json' } })

    const base = 'https://mis.twse.com.tw/stock'
    const h = { 'User-Agent': 'Mozilla/5.0', Referer: `${base}/index.jsp` }
    const home = await fetch(`${base}/index.jsp`, { headers: h })       // 取得 session cookie
    const cookie = (home.headers.get('set-cookie') || '').split(';')[0]
    const r = await fetch(`${base}/api/getStockInfo.jsp?ex_ch=${encodeURIComponent(ex)}&json=1&delay=0`, { headers: { ...h, Cookie: cookie } })
    if (!r.ok) return new Response('upstream ' + r.status, { status: 502, headers: cors })
    const js = await r.json()
    const n = (x) => (x && x !== '-' ? Number(x) : null)
    const quotes = {}
    for (const m of js.msgArray || []) {
      // z=最新成交價(尚無成交為 "-"),退而求其次用買一價 b 的第一檔
      const price = n(m.z) ?? n((m.b || '').split('_')[0])
      quotes[m.c] = { price, prev: n(m.y), open: n(m.o), high: n(m.h), low: n(m.l), vol: n(m.v), time: m.t }
    }
    const res = new Response(JSON.stringify({ quotes }), { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'public, max-age=5' } })
    await cache.put(key, res.clone())
    return new Response(res.body, { headers: { ...cors, 'Content-Type': 'application/json' } })
  },
}
