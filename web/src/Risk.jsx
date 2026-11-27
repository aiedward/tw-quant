import React, { useEffect, useState } from 'react'
import { loadNewsCached } from './api.js'
import { MarketNews } from './News.jsx'

export const LIGHT = { green: ['綠燈', '#16a34a'], yellow: ['黃燈', '#d97706'], red: ['紅燈', '#dc2626'], unknown: ['未知', '#6b7280'] }

function Spark({ data }) {
  if (!data?.length) return null
  const v = data.map((d) => d[1]), lo = Math.min(...v), hi = Math.max(...v)
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * 300},${58 - ((x - lo) / (hi - lo || 1)) * 54}`).join(' ')
  return <svg viewBox="0 0 300 60" className="spark" preserveAspectRatio="none"><polyline points={pts} fill="none" stroke="var(--accent)" strokeWidth="1.6" /></svg>
}

export default function Risk({ risk }) {
  const [news, setNews] = useState(null)
  useEffect(() => { loadNewsCached().then(setNews) }, [])
  if (!risk) return <p className="banner err">尚無大盤風險資料(risk.json)。請確認資料管線有產出。</p>
  const [name, color] = LIGHT[risk.light] || LIGHT.unknown
  return (
    <section>
      <div className="panel lightbox">
        <div className="bulb" style={{ background: color, boxShadow: `0 0 28px ${color}88` }} aria-hidden />
        <div>
          <h2 style={{ margin: 0 }}>大盤系統性風險:<span style={{ color }}>{name}</span> <small className="muted">{risk.score ?? '—'} / 100(越高越危險)</small></h2>
          <p style={{ margin: '4px 0' }}>{risk.label}。<b>參考持股水位 {risk.exposure || '—'}</b></p>
          <p className="muted small">資料日 {risk.asof}。燈號:&lt;35 綠、35~60 黃、≥60 紅。持股水位為模型參考區間,不是投資建議。</p>
        </div>
      </div>
      <div className="panel" style={{ marginTop: 12 }}>
        <h3>加權指數近一年</h3>
        <Spark data={risk.twii} />
      </div>
      <div className="panel" style={{ marginTop: 12 }}>
        <h3>風險因子</h3>
        {risk.factors.map((f) => (
          <div key={f.key} className="factor">
            <div className="fhead"><b>{f.label}</b><span className="muted small">權重 {(f.weight * 100).toFixed(0)}%</span><span>{f.score.toFixed(0)}</span></div>
            <div className="bar"><i style={{ width: `${f.score}%`, background: f.score < 35 ? '#16a34a' : f.score < 60 ? '#d97706' : '#dc2626' }} /></div>
            <p className="muted small" style={{ margin: '2px 0 0' }}>{f.display}</p>
          </div>
        ))}
        {risk.missing?.length > 0 && <p className="banner">未取得:{risk.missing.join('、')}。其權重已按比例分配給其他因子。</p>}
      </div>
      <MarketNews m={news?.market} />
    </section>
  )
}
