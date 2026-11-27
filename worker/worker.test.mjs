import test from 'node:test'
import assert from 'node:assert/strict'
import worker, { authorized, runIntraday, runPostClose, CRON_INTRADAY, CRON_POSTCLOSE } from './quote-proxy.js'

const KEY = 'k'.repeat(24), TOKEN = '123456:SECRET-TOKEN'
class KV { constructor() { this.m = new Map() } async get(k, t) { const v = this.m.get(k); return v == null ? null : t === 'json' ? JSON.parse(v) : v } async put(k, v) { this.m.set(k, v) } }
const mkEnv = (o = {}) => ({ ALERTS: new KV(), SYNC_KEY: KEY, TELEGRAM_TOKEN: TOKEN, TELEGRAM_CHAT_ID: '42', SITE_URL: 'https://site.test/app', ALLOW_ORIGIN: 'https://me.github.io', ...o })

// 假的 fetch:回報 mis 報價、網站 JSON,並記錄 Telegram 呼叫
function stub({ quotes = [], risk, stocks, tgStatus = 200 } = {}) {
  const calls = { tg: [], mis: 0 }
  globalThis.fetch = async (url, init = {}) => {
    const u = String(url)
    if (u.includes('mis.twse.com.tw/stock/index.jsp')) return new Response('', { status: 200 })
    if (u.includes('getStockInfo.jsp')) { calls.mis++; return new Response(JSON.stringify({ msgArray: quotes }), { status: 200 }) }
    if (u.includes('api.telegram.org')) { calls.tg.push({ url: u, body: JSON.parse(init.body) }); return new Response(tgStatus === 200 ? '{"ok":true}' : '{"ok":false,"description":"Forbidden"}', { status: tgStatus }) }
    if (u.endsWith('/data/risk.json')) return risk ? new Response(JSON.stringify(risk)) : new Response('no', { status: 404 })
    if (u.endsWith('/data/screen.json')) return stocks ? new Response(JSON.stringify(stocks)) : new Response('no', { status: 404 })
    throw new Error('unexpected fetch ' + u)
  }
  return calls
}
const req = (method, path, body, key = KEY) => new Request('https://w.test' + path, { method, headers: { ...(key ? { Authorization: 'Bearer ' + key } : {}), 'Content-Type': 'application/json' }, body: body == null ? undefined : JSON.stringify(body) })
const RULES = { alerts: [{ id: 'a1', code: '2330', name: '台積電', dir: 'above', price: 1000 }], holdings: [{ code: '2317', name: '鴻海', shares: 1000, stop: 190 }], push: {} }
const OPEN = new Date('2026-11-27T02:30:00Z')   // 台灣 週五 10:30
const q = (c, z, extra = {}) => ({ c, n: c, z: String(z), y: '100', d: '20261127', t: '10:29:00', v: '100', ...extra })

test('授權:缺少/錯誤/過短的金鑰一律拒絕', async () => {
  const env = mkEnv()
  assert.equal((await worker.fetch(req('GET', '/rules', null, null), env)).status, 401)
  assert.equal((await worker.fetch(req('GET', '/rules', null, 'x'.repeat(24)), env)).status, 401)
  assert.equal((await worker.fetch(req('GET', '/rules', null, KEY.slice(0, 20)), env)).status, 401)      // 真實金鑰的前綴不可通過
  assert.equal((await worker.fetch(req('GET', '/rules', null, KEY + 'x'), env)).status, 401)             // 比真實金鑰更長也不行
  assert.equal(authorized(req('GET', '/rules'), mkEnv({ SYNC_KEY: 'short' })), false)
  assert.equal(authorized(req('GET', '/rules'), mkEnv({ SYNC_KEY: undefined })), false)
  assert.equal((await worker.fetch(req('GET', '/rules'), env)).status, 200)
})

test('PUT /rules 清理後存入 KV、可讀回;壞 JSON 回 400', async () => {
  const env = mkEnv()
  const r = await worker.fetch(req('PUT', '/rules', { ...RULES, alerts: [...RULES.alerts, { id: 'bad', code: 'xx', price: 1 }] }), env)
  assert.deepEqual((await r.json()).counts, { alerts: 1, holdings: 1, watch: 0 })
  assert.equal((await (await worker.fetch(req('GET', '/rules'), env)).json()).rules.alerts[0].code, '2330')
  assert.equal((await worker.fetch(new Request('https://w.test/rules', { method: 'PUT', headers: { Authorization: 'Bearer ' + KEY }, body: '{oops' }), env)).status, 400)
  assert.equal((await worker.fetch(req('OPTIONS', '/rules', null, null), env)).headers.get('access-control-allow-origin'), 'https://me.github.io')
})

test('POST /test 送出 Telegram;失敗時回 502 且錯誤訊息不含 token', async () => {
  const env = mkEnv(); let c = stub()
  assert.equal((await worker.fetch(req('POST', '/test'), env)).status, 200); assert.equal(c.tg.length, 1); assert.equal(c.tg[0].body.chat_id, '42'); assert.equal(c.tg[0].body.parse_mode, 'HTML')
  c = stub({ tgStatus: 403 })
  const r = await worker.fetch(req('POST', '/test'), env)
  assert.equal(r.status, 502); assert.ok(!(await r.text()).includes(TOKEN))
  const noTok = await worker.fetch(req('POST', '/test'), mkEnv({ TELEGRAM_TOKEN: undefined }))
  assert.equal(noTok.status, 502); assert.match((await noTok.json()).error, /未設定/)
})

test('盤中排程:觸發→送 Telegram→同日不重複;狀態先存', async () => {
  const env = mkEnv(); await worker.fetch(req('PUT', '/rules', RULES), env)
  let c = stub({ quotes: [q('2330', 1010), q('2317', 185)] })
  let res = await runIntraday(env, OPEN)
  assert.equal(res.sent, 2); assert.equal(c.tg.length, 1)
  assert.match(c.tg[0].body.text, /台積電/); assert.match(c.tg[0].body.text, /停損/)
  c = stub({ quotes: [q('2330', 1010), q('2317', 185)] })
  assert.equal((await runIntraday(env, new Date(OPEN.getTime() + 5 * 60000))).sent, 0); assert.equal(c.tg.length, 0)
})

test('盤中排程:休市、無規則、假日(報價日期不是今天)都不推播', async () => {
  const env = mkEnv(); await worker.fetch(req('PUT', '/rules', RULES), env)
  let c = stub({ quotes: [q('2330', 1010)] })
  assert.equal((await runIntraday(env, new Date('2026-11-27T07:00:00Z'))).skipped, 'market closed')
  assert.equal(c.mis, 0); assert.equal(c.tg.length, 0)                              // 休市時連報價都不抓
  const env2 = mkEnv(); await worker.fetch(req('PUT', '/rules', RULES), env2)
  c = stub({ quotes: [q('2330', 1010, { d: '20261126' })] })                          // 舊資料日 = 假日
  assert.match((await runIntraday(env2, OPEN)).skipped, /holiday/); assert.equal(c.tg.length, 0)
  c = stub(); assert.equal((await runIntraday(mkEnv(), OPEN)).skipped, 'no rules'); assert.equal(c.mis, 0)
})

test('Telegram 失敗時:狀態已存,下一輪不會重複轟炸', async () => {
  const env = mkEnv(); await worker.fetch(req('PUT', '/rules', RULES), env)
  stub({ quotes: [q('2330', 1010)], tgStatus: 403 })
  await assert.rejects(runIntraday(env, OPEN), /telegram 403/)
  const c = stub({ quotes: [q('2330', 1010)] })
  assert.equal((await runIntraday(env, OPEN)).sent, 0); assert.equal(c.tg.length, 0)
})

test('收盤後排程:燈號變色 + 選股摘要;同資料日只推一次', async () => {
  const env = mkEnv(); await worker.fetch(req('PUT', '/rules', { ...RULES, screen: { instMin: 0, goldenD: true } }), env)
  const stocks = (asof) => ({ meta: { asof }, stocks: [{ code: '1111', name: '甲', market: '上市', close: 50, score: 70, golden_d: true }] })
  let c = stub({ risk: { light: 'green', asof: '2026-11-26', score: 10, label: '偏多', exposure: '80%' }, stocks: stocks('2026-11-26') })
  assert.equal((await runPostClose(env)).sent, 1)                  // 首次:燈號只記錄,只有選股摘要
  c = stub({ risk: { light: 'red', asof: '2026-11-27', score: 70, label: '防守', exposure: '0%~30%' }, stocks: stocks('2026-11-27') })
  assert.equal((await runPostClose(env)).sent, 2); assert.match(c.tg[0].body.text, /綠燈.*紅燈/); assert.match(c.tg[0].body.text, /選股訊號/)
  c = stub({ risk: { light: 'red', asof: '2026-11-27', score: 70, label: '防守', exposure: '0%' }, stocks: stocks('2026-11-27') })
  assert.equal((await runPostClose(env)).sent, 0)
  c = stub()                                                       // 網站取不到:不丟例外、不推播
  assert.equal((await runPostClose(env)).sent, 0)
})

test('scheduled() 依 cron 字串分派', async () => {
  const env = mkEnv(); const seen = []; const ctx = { waitUntil: (p) => seen.push(p) }
  stub({ quotes: [] })
  await worker.scheduled({ cron: CRON_INTRADAY }, env, ctx); await worker.scheduled({ cron: CRON_POSTCLOSE }, env, ctx)
  assert.equal(seen.length, 2); await Promise.all(seen)
})

test('金鑰前後有空白/換行(機密或標頭任一邊)仍可通過;前綴與錯誤金鑰仍被拒', async () => {
  for (const secret of [KEY + '\n', KEY + '\r\n', ' ' + KEY + ' ']) {
    const env = mkEnv({ SYNC_KEY: secret })
    assert.equal((await worker.fetch(req('GET', '/rules', null, KEY), env)).status, 200, JSON.stringify(secret))
  }
  const r = new Request('https://w.test/rules', { headers: { Authorization: 'Bearer ' + KEY + '   ' } })
  assert.equal((await worker.fetch(r, mkEnv())).status, 200)
  assert.equal((await worker.fetch(req('GET', '/rules', null, KEY.slice(0, 20)), mkEnv({ SYNC_KEY: KEY + '\n' }))).status, 401)
  assert.equal((await worker.fetch(req('GET', '/rules', null, 'z'.repeat(24)), mkEnv({ SYNC_KEY: KEY + '\n' }))).status, 401)
})

test('/health 不需授權、回報機密狀態,且絕不洩漏機密的值', async () => {
  const env = mkEnv({ SYNC_KEY: KEY + '\n' })
  const res = await worker.fetch(req('GET', '/health', null, null), env)
  const text = await res.text(); const j = JSON.parse(text)
  assert.equal(res.status, 200)
  assert.deepEqual(j.sync_key, { set: true, length: 24, long_enough: true, had_whitespace: true })
  assert.deepEqual([j.telegram_token_set, j.telegram_chat_id_set, j.kv_bound], [true, true, true])
  for (const secret of [KEY, TOKEN, '42']) assert.ok(!text.includes(secret.length > 2 ? secret : '"chat_id":'), '不可含機密值')
  const bare = JSON.parse(await (await worker.fetch(req('GET', '/health', null, null), mkEnv({ SYNC_KEY: undefined, TELEGRAM_TOKEN: undefined }))).text())
  assert.equal(bare.sync_key.set, false); assert.equal(bare.telegram_token_set, false)
  assert.equal(JSON.parse(await (await worker.fetch(req('GET', '/health', null, null), mkEnv({ SYNC_KEY: 'short' }))).text()).sync_key.long_enough, false)
})
