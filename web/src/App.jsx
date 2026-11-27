import React, { useEffect, useMemo, useState } from 'react'
import { loadStocks, loadRisk, loadBacktest } from './api.js'
import Screener from './Screener.jsx'
import StockView from './StockView.jsx'
import Alerts from './Alerts.jsx'
import Risk, { LIGHT } from './Risk.jsx'
import Portfolio from './Portfolio.jsx'
import Backtest from './Backtest.jsx'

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
  const [risk, setRisk] = useState(null)
  const [bt, setBt] = useState(null)
  useEffect(() => { loadStocks().then(setData).catch((e) => setErr(e.message)); loadRisk().then(setRisk); loadBacktest().then(setBt) }, [])
  const byCode = useMemo(() => Object.fromEntries((data?.stocks || []).map((s) => [s.code, s])), [data])

  const m = hash.match(/^#\/s\/(\w+)/)
  const route = m ? 'stock' : hash.startsWith('#/alerts') ? 'alerts' : hash.startsWith('#/risk') ? 'risk' : hash.startsWith('#/backtest') ? 'backtest' : hash.startsWith('#/portfolio') ? 'portfolio' : 'screener'

  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="#/">台股量化操盤</a>
        <nav>
          <a href="#/" className={route === 'screener' ? 'on' : ''}>選股器</a>
          <a href="#/backtest" className={route === 'backtest' ? 'on' : ''}>回測</a>
          <a href="#/risk" className={route === 'risk' ? 'on' : ''}>風險</a>
          <a href="#/portfolio" className={route === 'portfolio' ? 'on' : ''}>持股</a>
          <a href="#/alerts" className={route === 'alerts' ? 'on' : ''}>警示</a>
        </nav>
        {risk && <a href="#/risk" className="chip" title="大盤系統性風險燈號"><i style={{ background: LIGHT[risk.light]?.[1] }} />{LIGHT[risk.light]?.[0]}</a>}
        {data && <span className="asof">資料日 {data.meta.asof || '—'}</span>}
      </header>
      {data?.meta.demo && <div className="banner">DEMO 合成資料:僅供測試介面,不是真實行情。</div>}
      {err && <div className="banner err">資料載入失敗:{err}。請先執行資料管線產生 data/stocks.json。</div>}
      <main>
        {!data && !err && <p className="muted pad">載入中…</p>}
        {data && route === 'screener' && <Screener data={data} />}
        {data && route === 'stock' && <StockView code={m[1]} row={byCode[m[1]]} bt={bt} />}
        {route === 'risk' && <Risk risk={risk} />}
        {route === 'backtest' && <Backtest bt={bt} />}
        {data && route === 'portfolio' && <Portfolio byCode={byCode} risk={risk} />}
        {data && route === 'alerts' && <Alerts byCode={byCode} />}
      </main>
      <footer>量化模型輸出僅供研究參考,不構成投資建議;投資有風險,請自行判斷並承擔損益。</footer>
    </div>
  )
}
