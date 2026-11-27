import test from 'node:test'
import assert from 'node:assert/strict'
import { chunkMessages, esc, evaluateIntraday, evaluateRisk, evaluateScreen, parseMis, sanitizeRules, taipeiNow, watchedCodes } from './logic.js'

const NOW = { date: '20261127', minutes: 9 * 60 + 50, open: true }
const rules = (o = {}) => sanitizeRules({
  alerts: [{ id: 'a1', code: '2330', name: '台積電', dir: 'above', price: 1000 }],
  holdings: [{ code: '2317', name: '鴻海', shares: 1000, cost: 200, stop: 190, target: 230 }],
  watch: [{ code: '2454', name: '聯發科', avgVolLots: 10000 }], ...o })
const Q = (o) => ({ price: 100, prev: 100, ...o })

test('parseMis: 最新價、買一價退路、漲跌停價', () => {
  const q = parseMis([{ c: '2330', n: '台積電', z: '1,005', y: '990', v: '30000', u: '1089', w: '891', d: '20261127', t: '10:00:00' },
    { c: '2317', z: '-', b: '198.5_198_', y: '200' }])
  assert.equal(q['2330'].price, 1005); assert.equal(q['2330'].up, 1089); assert.equal(q['2330'].vol, 30000)
  assert.equal(q['2317'].price, 198.5)
})

test('sanitizeRules: 拒絕壞資料、限制長度', () => {
  const r = sanitizeRules({ alerts: [{ id: 'x', code: '2330; DROP', dir: 'above', price: 1 }, { id: 'ok', code: '2330', dir: 'x', price: 5 }, { id: 'neg', code: '2330', price: -1 }],
    holdings: [{ code: '2317', shares: 0 }], watch: Array.from({ length: 500 }, () => ({ code: '2330' })), push: { light: false } })
  assert.equal(r.alerts.length, 1); assert.equal(r.alerts[0].dir, 'above'); assert.equal(r.holdings.length, 0)
  assert.equal(r.watch.length, 200); assert.equal(r.push.light, false); assert.equal(r.push.screen, true)
  assert.deepEqual(sanitizeRules(null).alerts, [])
})

test('watchedCodes 去重並保留市場', () => {
  const r = sanitizeRules({ alerts: [{ id: '1', code: '6488', m: 'otc', dir: 'above', price: 1 }], watch: [{ code: '6488', m: 'otc' }, { code: '2330' }] })
  assert.deepEqual(watchedCodes(r).sort((a, b) => a.code.localeCompare(b.code)), [{ code: '2330', m: 'tse' }, { code: '6488', m: 'otc' }])
})

test('價格警示觸發一次,同日不重複,跨日重置', () => {
  const quotes = { 2330: Q({ price: 1010, prev: 990 }) }
  let r = evaluateIntraday(rules(), quotes, {}, NOW)
  assert.equal(r.messages.length, 1); assert.match(r.messages[0], /台積電/)
  r = evaluateIntraday(rules(), quotes, r.state, NOW); assert.equal(r.messages.length, 0)
  r = evaluateIntraday(rules(), quotes, r.state, { ...NOW, date: '20261130' }); assert.equal(r.messages.length, 1)
  assert.equal(evaluateIntraday(rules(), { 2330: Q({ price: 999 }) }, {}, NOW).messages.length, 0)
})

test('持股停損/停利,且可由推播開關關閉', () => {
  assert.match(evaluateIntraday(rules(), { 2317: Q({ price: 189 }) }, {}, NOW).messages[0], /停損/)
  assert.match(evaluateIntraday(rules(), { 2317: Q({ price: 231 }) }, {}, NOW).messages[0], /停利/)
  assert.equal(evaluateIntraday(rules(), { 2317: Q({ price: 200 }) }, {}, NOW).messages.length, 0)
  assert.equal(evaluateIntraday(rules({ push: { holdings: false } }), { 2317: Q({ price: 189 }) }, {}, NOW).messages.length, 0)
})

test('漲停/跌停', () => {
  const m = (q) => evaluateIntraday(rules(), { 2454: Q({ price: 110, up: 110, down: 90, ...q }) }, {}, NOW).messages
  assert.match(m({})[0], /漲停/)
  assert.match(m({ price: 90 })[0], /跌停/)
  assert.equal(m({ price: 100 }).length, 0)
})

test('爆量:時間比例估算、開盤 30 分鐘內不判斷、門檻 3 倍', () => {
  // avg 10000 張;已過 60 分鐘 → 預期 10000*60/270≈2222 張;成交 8000 張=3.6 倍
  const at = (minutes, vol) => evaluateIntraday(rules(), { 2454: Q({ vol }) }, {}, { ...NOW, minutes: 9 * 60 + minutes }).messages
  assert.match(at(60, 8000)[0], /爆量/)
  assert.equal(at(60, 5000).length, 0)      // 2.25 倍
  assert.equal(at(20, 99999).length, 0)     // 太早
})

test('evaluateIntraday 不修改傳入 state', () => {
  const s = { date: '20261127', fired: { x: 1 } }
  evaluateIntraday(rules(), { 2330: Q({ price: 1010 }) }, s, NOW)
  assert.deepEqual(s, { date: '20261127', fired: { x: 1 } })
})

test('風險燈號:首次靜默、變色通知、同日不重複', () => {
  const risk = (light, asof) => ({ light, asof, score: 66, label: '防守', exposure: '0%~30%' })
  let r = evaluateRisk(risk('green', '2026-11-26'), {}); assert.equal(r.messages.length, 0); assert.equal(r.state.light, 'green')
  r = evaluateRisk(risk('yellow', '2026-11-27'), r.state); assert.match(r.messages[0], /綠燈.*黃燈/)
  r = evaluateRisk(risk('red', '2026-11-27'), r.state); assert.equal(r.messages.length, 0)    // 同一資料日不重複
  assert.equal(evaluateRisk({ light: 'unknown', asof: 'x' }, r.state).messages.length, 0)
})

const DOC = (asof, rows, demo = false) => ({ meta: { asof, demo }, stocks: rows })
const S = (code, o) => ({ code, name: 'N' + code, market: '上市', close: 100, score: 60, inst_streak: 3, golden_d: true, golden_w: false, ...o })
const SCREEN = { maxPrice: 2000, instMin: 3, goldenD: true, goldenW: false, minScore: 0, market: '全部' }

test('選股摘要:篩選、標示新增、同資料日不重複、DEMO 不推', () => {
  let r = evaluateScreen(DOC('2026-11-26', [S('1111'), S('2222', { golden_d: false }), S('3333', { close: 5000 })]), SCREEN, {})
  assert.match(r.messages[0], /符合 1 檔\(新增 1\)/)
  r = evaluateScreen(DOC('2026-11-27', [S('1111'), S('4444', { score: 80 })]), SCREEN, r.state)
  assert.match(r.messages[0], /符合 2 檔\(新增 1\)/); assert.ok(r.messages[0].indexOf('4444') < r.messages[0].indexOf('1111'))   // 依分數排序
  assert.equal(evaluateScreen(DOC('2026-11-27', [S('1111')]), SCREEN, r.state).messages.length, 0)
  assert.equal(evaluateScreen(DOC('2026-11-28', [S('1111')], true), SCREEN, {}).messages.length, 0)
})

test('HTML 跳脫與訊息切段', () => {
  assert.equal(esc('<b>&'), '&lt;b&gt;&amp;')
  const parts = chunkMessages(['a'.repeat(2000), 'b'.repeat(2000), 'c'.repeat(100)])
  assert.equal(parts.length, 2); assert.ok(parts.every((p) => p.length <= 3500))
  assert.equal(chunkMessages(['x'.repeat(8000)]).length, 3)
})

test('taipeiNow:UTC 轉台灣時間與盤中判斷', () => {
  assert.deepEqual(taipeiNow(new Date('2026-11-27T02:30:00Z')), { date: '20261127', minutes: 630, weekday: 'Fri', open: true })
  assert.equal(taipeiNow(new Date('2026-11-27T06:00:00Z')).open, false)        // 14:00 已收盤
  assert.equal(taipeiNow(new Date('2026-11-28T02:30:00Z')).open, false)        // 週六
  assert.equal(taipeiNow(new Date('2026-11-26T16:30:00Z')).date, '20261127')   // UTC 前一天 16:30 = 台灣隔天 00:30
})
