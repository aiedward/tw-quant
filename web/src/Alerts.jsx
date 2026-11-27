import React, { useCallback, useEffect, useRef, useState } from 'react'
import { loadQuotes, QUOTE_PROXY, fmt } from './api.js'

const KEY = 'alerts-v1'
const read = () => { try { return JSON.parse(localStorage.getItem(KEY) || '[]') } catch { return [] } }

export default function Alerts({ byCode }) {
  const [list, setList] = useState(read)
  const [code, setCode] = useState('')
  const [dir, setDir] = useState('above')
  const [price, setPrice] = useState('')
  const [quotes, setQuotes] = useState({})
  const [log, setLog] = useState([])
  const fired = useRef(new Set())

  const save = (l) => { setList(l); try { localStorage.setItem(KEY, JSON.stringify(l)) } catch {} }
  const add = () => {
    if (!byCode[code] || !(+price > 0)) return
    save([...list, { id: Date.now(), code, dir, price: +price }]); setCode(''); setPrice('')
  }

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
      <h2>價格警示</h2>
      {!QUOTE_PROXY && <p className="banner err">尚未設定即時報價代理(VITE_QUOTE_PROXY),警示不會觸發。部署 worker/quote-proxy.js 後設定即可。</p>}
      <div className="filters">
        <input placeholder="股票代號" value={code} onChange={(e) => setCode(e.target.value.trim())} />
        <select value={dir} onChange={(e) => setDir(e.target.value)}><option value="above">漲到 ≥</option><option value="below">跌到 ≤</option></select>
        <input type="number" placeholder="價格" value={price} onChange={(e) => setPrice(e.target.value)} />
        <button onClick={add} disabled={!byCode[code] || !(+price > 0)}>新增</button>
        {'Notification' in window && Notification.permission === 'default' && <button onClick={() => Notification.requestPermission()}>允許瀏覽器通知</button>}
      </div>
      <ul className="list">
        {list.map((a) => (
          <li key={a.id}>
            <b>{byCode[a.code]?.name || a.code}</b> {a.dir === 'above' ? '≥' : '≤'} {a.price}
            <span className="muted"> 現價 {fmt(quotes[a.code]?.price ?? byCode[a.code]?.close)}{fired.current.has(a.id) ? '(已觸發)' : ''}</span>
            <button onClick={() => save(list.filter((x) => x.id !== a.id))}>刪除</button>
          </li>
        ))}
        {!list.length && <li className="muted">尚無警示。Telegram 推播將在後續階段由 Worker 排程加入。</li>}
      </ul>
      {log.length > 0 && <><h3>紀錄</h3><ul className="list">{log.map((l, i) => <li key={i}>{l}</li>)}</ul></>}
    </section>
  )
}
