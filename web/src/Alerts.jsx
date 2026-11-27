import React, { useCallback, useEffect, useRef, useState } from 'react'
import { loadQuotes, QUOTE_PROXY, fmt, syncRules, testPush } from './api.js'
import { buildRules, DEFAULT_PUSH } from './rules.js'

const KEY = 'alerts-v1', WKEY = 'watch-v1', TKEY = 'tg-v1'
const rd = (k, d) => { try { return JSON.parse(localStorage.getItem(k) || 'null') ?? d } catch { return d } }
const wr = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch {} }
const PUSH_LABELS = { light: '大盤風險燈號變色', screen: '收盤後選股訊號摘要', holdings: '持股觸及停損/停利', limit: '個股漲停/跌停', volume: '個股爆量' }

export default function Alerts({ byCode }) {
  const [list, setList] = useState(() => rd(KEY, []))
  const [watch, setWatch] = useState(() => rd(WKEY, []))
  const [tg, setTg] = useState(() => ({ key: '', push: DEFAULT_PUSH, ...rd(TKEY, {}) }))
  const [code, setCode] = useState(''); const [dir, setDir] = useState('above'); const [price, setPrice] = useState('')
  const [wcode, setWcode] = useState('')
  const [quotes, setQuotes] = useState({}); const [log, setLog] = useState([])
  const [status, setStatus] = useState(null)   // {ok, text}
  const fired = useRef(new Set())

  const saveList = (l) => { setList(l); wr(KEY, l) }
  const saveWatch = (w) => { setWatch(w); wr(WKEY, w) }
  const saveTg = (t) => { setTg(t); wr(TKEY, t) }
  const addAlert = () => { if (!byCode[code] || !(+price > 0)) return; saveList([...list, { id: Date.now(), code, dir, price: +price }]); setCode(''); setPrice('') }
  const addWatch = () => { if (!byCode[wcode] || watch.some((w) => w.code === wcode)) return; saveWatch([...watch, { code: wcode }]); setWcode('') }

  // ── 同步到 Worker:規則一變就自動同步(debounce),也可手動 ──
  const doSync = useCallback(async () => {
    if (!tg.key) return
    try {
      const rules = buildRules({ alerts: list, watch, portfolio: rd('portfolio-v1', { pos: [] }), filters: rd('filters', {}), push: tg.push, byCode })
      const r = await syncRules(tg.key, rules)
      setStatus({ ok: true, text: `已同步:警示 ${r.counts.alerts}、持股 ${r.counts.holdings}、自選 ${r.counts.watch}(${new Date().toLocaleTimeString()})` })
    } catch (e) { setStatus({ ok: false, text: `同步失敗:${e.message}` }) }
  }, [tg.key, tg.push, list, watch, byCode])
  useEffect(() => { if (!QUOTE_PROXY || !tg.key) return; const t = setTimeout(doSync, 1500); return () => clearTimeout(t) }, [doSync])

  // ── App 內即時警示(App 開著時) ──
  const tick = useCallback(async () => {
    if (!QUOTE_PROXY || !list.length) return
    try {
      const q = await loadQuotes([...new Set(list.map((a) => a.code))].map((c) => ({ code: c, market: byCode[c]?.market })))
      setQuotes(q)
      list.forEach((a) => {
        const p = q[a.code]?.price
        if (p == null || fired.current.has(a.id)) return
        if ((a.dir === 'above' && p >= a.price) || (a.dir === 'below' && p <= a.price)) {
          fired.current.add(a.id)
          const msg = `${byCode[a.code]?.name || a.code} ${fmt(p)} ${a.dir === 'above' ? '≥' : '≤'} ${a.price}`
          setLog((l) => [`${new Date().toLocaleTimeString()} ${msg}`, ...l])
          if ('Notification' in window && Notification.permission === 'granted') new Notification('台股警示', { body: msg })
        }
      })
    } catch (e) { setLog((l) => [`報價失敗:${e.message}`, ...l.slice(0, 20)]) }
  }, [list, byCode])
  useEffect(() => { tick(); const t = setInterval(tick, 10000); return () => clearInterval(t) }, [tick])

  return (
    <section className="alerts">
      <h2>警示與推播</h2>
      {!QUOTE_PROXY && <p className="banner err">尚未設定即時報價代理(VITE_QUOTE_PROXY)。部署 worker 並在 repo Variables 設定 QUOTE_PROXY_URL 後才有警示與 Telegram 推播。</p>}

      <div className="panel">
        <h3>Telegram 推播(App 關閉也會通知)</h3>
        <p className="muted small">規則會同步到你自己的 Cloudflare Worker,盤中每 5 分鐘、收盤後檢查。同步金鑰只存在這台裝置的瀏覽器,請使用 16 字元以上的隨機字串(與 Worker 的 SYNC_KEY 相同)。</p>
        <div className="filters">
          <label>同步金鑰<input type="password" autoComplete="off" value={tg.key} onChange={(e) => saveTg({ ...tg, key: e.target.value.trim() })} style={{ width: 220 }} /></label>
          <button onClick={doSync} disabled={!tg.key || !QUOTE_PROXY}>立即同步</button>
          <button disabled={!tg.key || !QUOTE_PROXY} onClick={async () => { try { await testPush(tg.key); setStatus({ ok: true, text: '測試訊息已送出,請看 Telegram' }) } catch (e) { setStatus({ ok: false, text: `測試失敗:${e.message}` }) } }}>測試推播</button>
        </div>
        <div className="pushopts">
          {Object.entries(PUSH_LABELS).map(([k, l]) => (
            <label key={k} className="chk"><input type="checkbox" checked={tg.push[k] !== false} onChange={(e) => saveTg({ ...tg, push: { ...tg.push, [k]: e.target.checked } })} />{l}</label>
          ))}
        </div>
        {status && <p className={`banner ${status.ok ? '' : 'err'}`} role="status">{status.text}</p>}
        <p className="muted small">持股停損/停利取自各股的 ATR 計畫;選股摘要使用「選股器」目前的條件;持股來自「持股」頁。同一規則同一天只通知一次。</p>
      </div>

      <div className="panel" style={{ marginTop: 12 }}>
        <h3>自選股(漲停/跌停、爆量監控)</h3>
        <div className="filters">
          <input placeholder="股票代號" value={wcode} onChange={(e) => setWcode(e.target.value.trim())} style={{ width: 110 }} />
          <button onClick={addWatch} disabled={!byCode[wcode] || watch.some((w) => w.code === wcode)}>加入</button>
        </div>
        <ul className="list">
          {watch.map((w) => <li key={w.code}><b>{byCode[w.code]?.name || w.code}</b> <span className="muted">{w.code}</span><button onClick={() => saveWatch(watch.filter((x) => x.code !== w.code))}>移除</button></li>)}
          {!watch.length && <li className="muted">尚無自選股。持股也會自動納入監控。</li>}
        </ul>
      </div>

      <div className="panel" style={{ marginTop: 12 }}>
        <h3>價格警示</h3>
        <div className="filters">
          <input placeholder="股票代號" value={code} onChange={(e) => setCode(e.target.value.trim())} style={{ width: 110 }} />
          <select value={dir} onChange={(e) => setDir(e.target.value)}><option value="above">漲到 ≥</option><option value="below">跌到 ≤</option></select>
          <input type="number" placeholder="價格" value={price} onChange={(e) => setPrice(e.target.value)} />
          <button onClick={addAlert} disabled={!byCode[code] || !(+price > 0)}>新增</button>
          {'Notification' in window && Notification.permission === 'default' && <button onClick={() => Notification.requestPermission()}>允許瀏覽器通知</button>}
        </div>
        <ul className="list">
          {list.map((a) => (
            <li key={a.id}>
              <b>{byCode[a.code]?.name || a.code}</b> {a.dir === 'above' ? '≥' : '≤'} {a.price}
              <span className="muted"> 現價 {fmt(quotes[a.code]?.price ?? byCode[a.code]?.close)}{fired.current.has(a.id) ? '(已觸發)' : ''}</span>
              <button onClick={() => saveList(list.filter((x) => x.id !== a.id))}>刪除</button>
            </li>
          ))}
          {!list.length && <li className="muted">尚無價格警示。</li>}
        </ul>
        {log.length > 0 && <><h4>App 內紀錄</h4><ul className="list">{log.map((l, i) => <li key={i}>{l}</li>)}</ul></>}
      </div>
    </section>
  )
}
