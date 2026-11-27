// Cloudflare Worker:
//   GET  /quote?ex=tse_2330.tw|otc_6488.tw   TWSE 即時報價代理(CORS)
//   GET  /rules      (Bearer SYNC_KEY)       讀取已同步的規則
//   PUT  /rules      (Bearer SYNC_KEY)       App 同步警示/持股/自選股/推播設定
//   POST /test       (Bearer SYNC_KEY)       送出測試 Telegram 訊息
//   GET  /health                             診斷:機密是否已設定(不含機密的值)
//   排程  盤中每 5 分鐘:價格警示、持股停損停利、漲跌停、爆量
//   排程  收盤後:大盤燈號變色、選股訊號摘要
// 機密(wrangler secret put):TELEGRAM_TOKEN、TELEGRAM_CHAT_ID、SYNC_KEY。KV 綁定:ALERTS。
import { chunkMessages, evaluateIntraday, evaluateRisk, evaluateScreen, parseMis, sanitizeRules, taipeiNow, watchedCodes } from './logic.js'

export const CRON_INTRADAY = '*/5 1-5 * * 1-5'   // UTC 01:00~05:55 = 台灣 09:00~13:55(程式內再限制到 13:35)
export const CRON_POSTCLOSE = '*/20 9-14 * * 1-5' // UTC 09:00~14:59 = 台灣 17:00~22:59

const MIS = 'https://mis.twse.com.tw/stock'

// ───────── 共用 ─────────
function corsHeaders(env) {
  return { 'Access-Control-Allow-Origin': env.ALLOW_ORIGIN || '*', 'Vary': 'Origin', 'Access-Control-Allow-Methods': 'GET,PUT,POST,OPTIONS',
    'Access-Control-Allow-Headers': 'Authorization, Content-Type' }
}
const json = (obj, env, status = 200) => new Response(JSON.stringify(obj), { status, headers: { ...corsHeaders(env), 'Content-Type': 'application/json' } })

function safeEqual(a, b) {   // 常數時間比較
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false
  let d = 0
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i)
  return d === 0
}
const syncKey = (env) => String(env.SYNC_KEY ?? '').trim()   // 容忍機密前後的空白/換行(貼上時常見)
export function authorized(req, env) {
  const key = syncKey(env)
  if (key.length < 16) return false                  // 未設定或太短一律拒絕
  const m = /^Bearer\s+(.+?)\s*$/.exec(req.headers.get('Authorization') || '')
  return !!m && safeEqual(m[1], key)
}

async function misFetch(items) {
  const h = { 'User-Agent': 'Mozilla/5.0', Referer: `${MIS}/index.jsp` }
  const home = await fetch(`${MIS}/index.jsp`, { headers: h })
  const cookie = (home.headers.get('set-cookie') || '').split(';')[0]
  const quotes = {}
  for (let i = 0; i < items.length; i += 40) {
    const ex = items.slice(i, i + 40).map((x) => `${x.m}_${x.code}.tw`).join('|')
    const r = await fetch(`${MIS}/api/getStockInfo.jsp?ex_ch=${encodeURIComponent(ex)}&json=1&delay=0`, { headers: { ...h, Cookie: cookie } })
    if (!r.ok) throw new Error('mis ' + r.status)
    Object.assign(quotes, parseMis((await r.json()).msgArray))
  }
  return quotes
}

export async function sendTelegram(env, messages) {
  if (!env.TELEGRAM_TOKEN || !env.TELEGRAM_CHAT_ID) throw new Error('TELEGRAM_TOKEN / TELEGRAM_CHAT_ID 未設定')
  for (const text of chunkMessages(messages)) {
    const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT_ID, text, parse_mode: 'HTML', disable_web_page_preview: true }) })
    if (!r.ok) throw new Error(`telegram ${r.status}: ${(await r.text()).slice(0, 200)}`)   // 不把 token 寫進錯誤訊息
  }
}

const getRules = async (env) => sanitizeRules(await env.ALERTS.get('rules', 'json'))
const getState = async (env) => (await env.ALERTS.get('state', 'json')) || {}
const putState = (env, st) => env.ALERTS.put('state', JSON.stringify(st))

// ───────── 排程 ─────────
export async function runIntraday(env, date = new Date()) {
  const now = taipeiNow(date)
  if (!now.open) return { skipped: 'market closed' }
  const rules = await getRules(env)
  const codes = watchedCodes(rules)
  if (!codes.length) return { skipped: 'no rules' }
  const quotes = await misFetch(codes)
  if (!Object.values(quotes).some((q) => q.date === now.date)) return { skipped: 'no quotes for today (holiday?)' }
  const prev = await getState(env)
  const { messages, state } = evaluateIntraday(rules, quotes, prev, now)
  await putState(env, state)           // 先存狀態再送訊息:送失敗最多漏一次,不會每 5 分鐘重複轟炸
  if (messages.length) await sendTelegram(env, messages)
  return { sent: messages.length }
}

export async function runPostClose(env) {
  const rules = await getRules(env)
  const site = (env.SITE_URL || '').replace(/\/$/, '')
  if (!site) return { skipped: 'SITE_URL not set' }
  let state = await getState(env)
  const out = []
  const grab = async (name) => { const r = await fetch(`${site}/data/${name}`, { cf: { cacheTtl: 0 } }); if (!r.ok) throw new Error(`${name} ${r.status}`); return r.json() }
  if (rules.push.light) {
    try { const r = evaluateRisk(await grab('risk.json'), state); state = r.state; out.push(...r.messages) } catch (e) { console.error('risk', e.message) }
  }
  if (rules.push.screen) {
    try { const r = evaluateScreen(await grab('screen.json'), rules.screen, state); state = r.state; out.push(...r.messages) } catch (e) { console.error('screen', e.message) }
  }
  await putState(env, state)
  if (out.length) await sendTelegram(env, out)
  return { sent: out.length }
}

// ───────── HTTP ─────────
async function handleFetch(req, env) {
  if (req.method === 'OPTIONS') return new Response(null, { headers: corsHeaders(env) })
  const url = new URL(req.url)

  if (url.pathname === '/quote' && req.method === 'GET') {
    const ex = url.searchParams.get('ex') || ''
    if (!/^[a-z]{3}_\d{4,6}[A-Z]?\.tw(\|[a-z]{3}_\d{4,6}[A-Z]?\.tw){0,49}$/.test(ex)) return new Response('bad ex', { status: 400, headers: corsHeaders(env) })
    const cache = typeof caches !== 'undefined' ? caches.default : null
    const key = new Request(`https://cache.local/quote?ex=${ex}`)
    const hit = cache && (await cache.match(key))
    if (hit) return new Response(hit.body, { headers: { ...corsHeaders(env), 'Content-Type': 'application/json' } })
    const items = ex.split('|').map((s) => ({ m: s.slice(0, 3), code: s.slice(4, -3) }))
    let quotes
    try { quotes = await misFetch(items) } catch (e) { return new Response('upstream ' + e.message, { status: 502, headers: corsHeaders(env) }) }
    const body = JSON.stringify({ quotes })
    if (cache) await cache.put(key, new Response(body, { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'public, max-age=5' } }))
    return new Response(body, { headers: { ...corsHeaders(env), 'Content-Type': 'application/json' } })
  }

  // 診斷用(不需授權):只回報「有沒有設定、長度、是否帶空白」,絕不回傳機密的值
  if (url.pathname === '/health' && req.method === 'GET') {
    const raw = env.SYNC_KEY, k = syncKey(env)
    return json({ ok: true, sync_key: { set: !!raw, length: k.length, long_enough: k.length >= 16, had_whitespace: !!raw && String(raw) !== k },
      telegram_token_set: !!env.TELEGRAM_TOKEN, telegram_chat_id_set: !!env.TELEGRAM_CHAT_ID, kv_bound: !!env.ALERTS, site_url: env.SITE_URL || null }, env)
  }

  if (['/rules', '/test'].includes(url.pathname)) {
    if (!authorized(req, env)) return json({ error: 'unauthorized' }, env, 401)
    if (url.pathname === '/rules' && req.method === 'GET') return json({ rules: await getRules(env) }, env)
    if (url.pathname === '/rules' && req.method === 'PUT') {
      const text = await req.text()
      if (text.length > 200_000) return json({ error: 'too large' }, env, 413)
      let raw
      try { raw = JSON.parse(text) } catch { return json({ error: 'bad json' }, env, 400) }
      const rules = sanitizeRules(raw)
      await env.ALERTS.put('rules', JSON.stringify(rules))
      return json({ ok: true, counts: { alerts: rules.alerts.length, holdings: rules.holdings.length, watch: rules.watch.length } }, env)
    }
    if (url.pathname === '/test' && req.method === 'POST') {
      try { await sendTelegram(env, ['✅ <b>測試推播成功</b>\n台股量化操盤儀表的 Telegram 通知已連通。']); return json({ ok: true }, env) }
      catch (e) { return json({ error: e.message }, env, 502) }
    }
  }
  return new Response('not found', { status: 404, headers: corsHeaders(env) })
}

export default {
  fetch: handleFetch,
  async scheduled(event, env, ctx) {
    const job = event.cron === CRON_POSTCLOSE ? runPostClose(env) : runIntraday(env)
    ctx.waitUntil(job.then((r) => console.log(event.cron, JSON.stringify(r))).catch((e) => console.error(event.cron, e.message)))
  },
}
