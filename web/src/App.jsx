import React, { useEffect, useMemo, useState } from 'react'
import { loadStocks } from './api.js'
import Screener from './Screener.jsx'
import StockView from './StockView.jsx'
import Alerts from './Alerts.jsx'

function useHash() {
  const [h, setH] = useState(location.hash || '#/')
  useEffect(() => {
    const f = () => setH(location.hash || '#/')
    addEventListener('hashchange', f)
    return () => removeEventListener('hashchange', f)
  }, [])
  return h
}

export default function App() {
  const hash = useHash()
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { loadStocks().then(setData).catch((e) => setErr(e.message)) }, [])
  const byCode = useMemo(() => Object.fromEntries((data?.stocks || []).map((s) => [s.code, s])), [data])

  const m = hash.match(/^#\/s\/(\w+)/)
  const route = m ? 'stock' : hash.startsWith('#/alerts') ? 'alerts' : 'screener'

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">台股量化操盤</a>
        <nav>
          <a href="#/" className={route === 'screener' ? 'on' : ''}>選股器</a>
          <a href="#/alerts" className={route === 'alerts' ? 'on' : ''}>警示</a>
        </nav>
        {data && <span className="asof">資料日 {data.meta.asof || '—'}</span>}
      </header>
      {data?.meta.demo && <div className="banner">DEMO 合成資料:僅供測試介面,不是真實行情。</div>}
      {err && <div className="banner err">資料載入失敗:{err}。請先執行資料管線產生 data/stocks.json。</div>}
      <main>
        {!data && !err && <p className="muted pad">載入中…</p>}
        {data && route === 'screener' && <Screener data={data} />}
        {data && route === 'stock' && <StockView code={m[1]} row={byCode[m[1]]} />}
        {data && route === 'alerts' && <Alerts byCode={byCode} />}
      </main>
      <footer>量化模型輸出僅供研究參考,不構成投資建議;投資有風險,請自行判斷並承擔損益。</footer>
    </div>
  )
}
