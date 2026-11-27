// 純函式:不依賴 Cloudflare API,可用 node --test 測試。
// 規則(rules)由 App 同步而來;state 存在 KV,用來去重與偵測變化。

export const esc = (s) => String(s ?? '').replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))
const num = (x) => {
  if (x == null || x === '' || x === '-') return null
  const n = Number(typeof x === 'string' ? x.replace(/,/g, '') : x)   // 容忍千分位逗號
  return Number.isFinite(n) ? n : null
}
const fmt = (x, d = 2) => (x == null ? '—' : Number(x).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }))

/** 解析 TWSE MIS msgArray。v=累積成交量(張);u/w=漲停/跌停價;d=日期 YYYYMMDD */
export function parseMis(msgArray) {
  const out = {}
  for (const m of msgArray || []) {
    const z = num(m.z)
    const bid = num(String(m.b || '').split('_')[0])
    out[m.c] = { name: m.n, price: z ?? bid, prev: num(m.y), open: num(m.o), high: num(m.h), low: num(m.l),
      vol: num(m.v), up: num(m.u), down: num(m.w), time: m.t, date: m.d }
  }
  return out
}

/** 驗證並清理 App 傳來的規則(不信任輸入) */
export function sanitizeRules(raw) {
  const r = raw && typeof raw === 'object' ? raw : {}
  const code = (c) => (/^\d{4,6}[A-Z]?$/.test(String(c)) ? String(c) : null)
  const mk = (m) => (m === 'otc' ? 'otc' : 'tse')
  const name = (n) => String(n ?? '').slice(0, 20)
  const arr = (a, cap) => (Array.isArray(a) ? a.slice(0, cap) : [])
  const alerts = arr(r.alerts, 100).map((a) => ({ id: String(a.id ?? '').slice(0, 40), code: code(a.code), m: mk(a.m), name: name(a.name),
    dir: a.dir === 'below' ? 'below' : 'above', price: num(a.price) })).filter((a) => a.id && a.code && a.price > 0)
  const holdings = arr(r.holdings, 100).map((h) => ({ code: code(h.code), m: mk(h.m), name: name(h.name), shares: num(h.shares), cost: num(h.cost),
    stop: num(h.stop), target: num(h.target) })).filter((h) => h.code && h.shares > 0)
  const watch = arr(r.watch, 200).map((w) => ({ code: code(w.code), m: mk(w.m), name: name(w.name), avgVolLots: num(w.avgVolLots) })).filter((w) => w.code)
  const p = r.push || {}
  const s = r.screen || {}
  return {
    v: 1, alerts, holdings, watch,
    push: { light: p.light !== false, screen: p.screen !== false, holdings: p.holdings !== false, limit: p.limit !== false, volume: p.volume !== false },
    screen: { maxPrice: num(s.maxPrice) ?? 2000, instMin: num(s.instMin) ?? 0, goldenD: !!s.goldenD, goldenW: !!s.goldenW, minScore: num(s.minScore) ?? 0,
      market: ['上市', '上櫃'].includes(s.market) ? s.market : '全部' },
  }
}

/** 規則涉及的所有代號(含市場),供抓報價 */
export function watchedCodes(rules) {
  const m = new Map()
  for (const x of [...rules.alerts, ...rules.holdings, ...rules.watch]) m.set(x.code, x.m)
  return [...m].map(([code, mkt]) => ({ code, m: mkt }))
}

export function taipeiNow(d = new Date()) {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Taipei', hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', weekday: 'short' }).formatToParts(d).map((x) => [x.type, x.value]))
  const minutes = Number(p.hour) * 60 + Number(p.minute)
  return { date: `${p.year}${p.month}${p.day}`, minutes, weekday: p.weekday, open: !['Sat', 'Sun'].includes(p.weekday) && minutes >= 9 * 60 && minutes <= 13 * 60 + 35 }
}

const chg = (q) => (q.prev ? `${((q.price / q.prev - 1) * 100).toFixed(2)}%` : '')
const label = (x, q) => `<b>${esc(x.name || q?.name || x.code)}</b>(${x.code})`

/**
 * 盤中檢查。回傳 { messages, state }(state 為新狀態,不就地修改)。
 * 去重:同一規則同一天只通知一次;跨日自動重置。
 */
export function evaluateIntraday(rules, quotes, prevState, now) {
  const st = { ...prevState }
  if (st.date !== now.date) { st.date = now.date; st.fired = {} }
  st.fired = { ...(st.fired || {}) }
  const msgs = []
  const once = (key, text) => { if (!st.fired[key]) { st.fired[key] = 1; msgs.push(text) } }
  const elapsed = now.minutes - 9 * 60

  for (const a of rules.alerts) {
    const q = quotes[a.code]
    if (!q || q.price == null) continue
    if ((a.dir === 'above' && q.price >= a.price) || (a.dir === 'below' && q.price <= a.price))
      once(`a:${a.id}`, `🔔 ${label(a, q)} ${fmt(q.price)} ${a.dir === 'above' ? '≥' : '≤'} ${fmt(a.price)}  ${chg(q)}`)
  }
  if (rules.push.holdings) {
    for (const h of rules.holdings) {
      const q = quotes[h.code]
      if (!q || q.price == null) continue
      const pnl = h.cost ? ` 損益 ${((q.price / h.cost - 1) * 100).toFixed(1)}%` : ''
      if (h.stop != null && q.price <= h.stop) once(`s:${h.code}`, `🛑 持股觸及停損 ${label(h, q)} ${fmt(q.price)} ≤ ${fmt(h.stop)}${pnl}`)
      if (h.target != null && q.price >= h.target) once(`t:${h.code}`, `🎯 持股觸及停利 ${label(h, q)} ${fmt(q.price)} ≥ ${fmt(h.target)}${pnl}`)
    }
  }
  const pool = new Map()
  for (const x of [...rules.watch, ...rules.holdings]) pool.set(x.code, { ...pool.get(x.code), ...x })
  for (const [code, x] of pool) {
    const q = quotes[code]
    if (!q || q.price == null) continue
    if (rules.push.limit) {
      if (q.up != null && q.price >= q.up) once(`lu:${code}`, `🔺 漲停 ${label(x, q)} ${fmt(q.price)}`)
      if (q.down != null && q.price <= q.down) once(`ld:${code}`, `🔻 跌停 ${label(x, q)} ${fmt(q.price)}`)
    }
    if (rules.push.volume && x.avgVolLots > 0 && q.vol != null && elapsed >= 30) {
      const ratio = q.vol / (x.avgVolLots * Math.min(1, elapsed / 270))   // 以時間比例估算「截至目前的預期量」
      if (ratio >= 3) once(`v:${code}`, `📈 爆量 ${label(x, q)} 成交 ${fmt(q.vol, 0)} 張,約為同時段均量 ${ratio.toFixed(1)} 倍  ${fmt(q.price)} ${chg(q)}`)
    }
  }
  return { messages: msgs, state: st }
}

const LIGHT = { green: '🟢 綠燈', yellow: '🟡 黃燈', red: '🔴 紅燈', unknown: '⚪ 未知' }

/** 大盤燈號變色。首次(無舊狀態)只記錄、不通知。 */
export function evaluateRisk(risk, prevState) {
  const st = { ...prevState }
  if (!risk || !risk.light || risk.light === 'unknown' || risk.asof === st.riskAsof) return { messages: [], state: st }
  const old = st.light
  st.light = risk.light
  st.riskAsof = risk.asof
  if (!old || old === risk.light) return { messages: [], state: st }
  return { messages: [`🚦 大盤風險燈號變色:${LIGHT[old]} → <b>${LIGHT[risk.light]}</b>(${risk.score ?? '—'}/100,${esc(risk.label)})\n參考持股水位 ${esc(risk.exposure || '—')}`], state: st }
}

/** 收盤後選股摘要:與 App 選股器相同的條件;資料日未更新則略過。 */
export function evaluateScreen(doc, screen, prevState) {
  const st = { ...prevState }
  const asof = doc?.meta?.asof
  if (!asof || asof === st.screenAsof || doc.meta.demo) return { messages: [], state: st }
  const s = screen
  const rows = (doc.stocks || []).filter((r) => (!s.maxPrice || r.close <= s.maxPrice) && (s.market === '全部' || r.market === s.market)
    && (!s.instMin || (r.inst_streak ?? 0) >= s.instMin) && (!s.goldenD || r.golden_d) && (!s.goldenW || r.golden_w)
    && (!s.minScore || (r.score ?? 0) >= s.minScore)).sort((a, b) => (b.score ?? -1) - (a.score ?? -1))
  const prev = new Set(st.screen || [])
  const fresh = rows.filter((r) => !prev.has(r.code))
  st.screenAsof = asof
  st.screen = rows.slice(0, 500).map((r) => r.code)
  const lines = rows.slice(0, 10).map((r) => `${prev.has(r.code) ? '　' : '🆕'} ${esc(r.name)}(${r.code}) ${fmt(r.close)} 綜合分 ${r.score ?? '—'}${r.plan ? ` 買進 ${fmt(r.plan.buy_low)}~${fmt(r.plan.buy_high)}` : ''}`)
  const cond = [s.maxPrice ? `股價≤${s.maxPrice}` : '', s.instMin ? `法人連買≥${s.instMin}天` : '', s.goldenD ? '日金叉' : '', s.goldenW ? '週金叉' : '', s.minScore ? `分數≥${s.minScore}` : '']
    .filter(Boolean).join('、') || '無額外條件'
  return { messages: [`📋 <b>${asof} 選股訊號</b>:符合 ${rows.length} 檔(新增 ${fresh.length})\n條件:${cond}\n${lines.join('\n') || '(無符合標的)'}`], state: st }
}

/** Telegram 單則上限 4096 字,依行切段 */
export function chunkMessages(msgs, limit = 3500) {
  const out = []
  let cur = ''
  for (const m of msgs) {
    if (cur && cur.length + m.length + 2 > limit) { out.push(cur); cur = '' }
    cur = cur ? `${cur}\n\n${m}` : m
    while (cur.length > limit) { out.push(cur.slice(0, limit)); cur = cur.slice(limit) }
  }
  if (cur) out.push(cur)
  return out
}
