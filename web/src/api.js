const BASE = import.meta.env.BASE_URL
export const QUOTE_PROXY = import.meta.env.VITE_QUOTE_PROXY || ''

export async function loadStocks() {
  const r = await fetch(`${BASE}data/stocks.json`, { cache: 'no-cache' })
  if (!r.ok) throw new Error(`stocks.json ${r.status}`)
  return r.json()
}

export async function loadHist(code) {
  const r = await fetch(`${BASE}data/hist/${code}.json`)
  if (!r.ok) throw new Error(`hist ${code} ${r.status}`)
  return r.json()
}

// Cloudflare Worker 代理 TWSE 即時報價。codes: [{code, market}]
export async function loadQuotes(items) {
  if (!QUOTE_PROXY || !items.length) return {}
  const ex = items.map((i) => `${i.market === '上櫃' ? 'otc' : 'tse'}_${i.code}.tw`).join('|')
  const r = await fetch(`${QUOTE_PROXY}/quote?ex=${encodeURIComponent(ex)}`)
  if (!r.ok) throw new Error(`quote ${r.status}`)
  return (await r.json()).quotes || {}
}

export const fmt = (n, d = 2) => (n == null ? '—' : Number(n).toLocaleString('zh-TW', { minimumFractionDigits: d, maximumFractionDigits: d }))
export const lots = (shares) => (shares == null ? '—' : Math.round(shares / 1000).toLocaleString('zh-TW'))

export async function loadRisk() {
  try {
    const r = await fetch(`${BASE}data/risk.json`, { cache: 'no-cache' })
    return r.ok ? await r.json() : null
  } catch { return null }
}

const optional = async (name) => {
  try { const r = await fetch(`${BASE}data/${name}`, { cache: 'no-cache' }); return r.ok ? await r.json() : null } catch { return null }
}
export const loadBacktest = () => optional('backtest.json')
export const loadBtStocks = () => optional('backtest_stocks.json')
export const pct1 = (x, d = 1) => (x == null ? '—' : `${(x * 100).toFixed(d)}%`)

let _news
export const loadNewsCached = () => (_news ||= optional('news.json'))

// Worker 規則同步(需 SYNC_KEY)。金鑰只放在 Authorization 標頭,不放網址
async function worker(path, key, method, body) {
  if (!QUOTE_PROXY) throw new Error('尚未設定 VITE_QUOTE_PROXY')
  const r = await fetch(`${QUOTE_PROXY}${path}`, { method, headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(r.status === 401 ? `同步金鑰錯誤,或 Worker 的 SYNC_KEY 未設定/少於 16 字元(可開 ${QUOTE_PROXY}/health 檢查)` : j.error || `HTTP ${r.status}`)
  return j
}
export const syncRules = (key, rules) => worker('/rules', key, 'PUT', rules)
export const testPush = (key) => worker('/test', key, 'POST')
