import React from 'react'
import { fmt, pct1 } from './api.js'

const safe = (u) => (/^https?:\/\//i.test(u || '') ? u : null)   // 只允許 http(s) 連結
// 台股慣例:紅=利多、綠=利空
export const Chip = ({ s }) => (s > 0.25 ? <i className="tag">利多</i> : s < -0.25 ? <i className="tag neg">利空</i> : <i className="tag neu">中性</i>)

function List({ items }) {
  return (
    <ul className="newslist">
      {items.map((it, i) => (
        <li key={i}>
          <Chip s={it.s} />
          {safe(it.link) ? <a href={safe(it.link)} target="_blank" rel="noopener noreferrer">{it.title}</a> : <span>{it.title}</span>}
          <span className="muted small"> {it.src} · {it.t?.slice(5, 16)}{it.tp ? ` · 目標價 ${fmt(it.tp, 0)}` : ''}</span>
        </li>
      ))}
    </ul>
  )
}

export function NewsPanel({ row, entry, meta }) {
  const score = row?.news_score
  const tp = entry?.tp
  return (
    <div className="panel" style={{ marginTop: 12 }}>
      <h3>
        消息面 <b className="big">{score == null ? '—' : score}</b>
        <span className="muted"> / 100 · 近 {meta?.days ?? 7} 日 {entry?.n ?? 0} 則</span>
      </h3>
      {score == null && <p className="muted small">近期沒有比對到這檔的新聞,消息面不計入綜合分(權重已分配給其他維度),不是中性 50 分。</p>}
      {tp != null && row?.close > 0 && (
        <p className="banner">
          新聞提及的目標價(近 30 日 {entry.tp_n} 則,中位數):<b>{fmt(tp, 0)}</b>,相對收盤 <b className={tp >= row.close ? 'up' : 'dn'}>{pct1(tp / row.close - 1)}</b>。
          <span className="muted"> 由標題文字自動抽取,可能不準、也不是官方資料。</span>
        </p>
      )}
      {entry?.items?.length ? <List items={entry.items} /> : null}
      <p className="muted small">情緒由標題關鍵字詞典{meta?.method?.includes('llm') ? '與 LLM ' : ''}評分,只看標題、不懂反諷;分數向中性收縮,僅供參考。</p>
    </div>
  )
}

export function MarketNews({ m }) {
  if (!m) return null
  return (
    <div className="panel" style={{ marginTop: 12 }}>
      <h3>市場新聞情緒 <b className="big">{m.score}</b><span className="muted"> / 100 · {m.n} 則(50=中性)</span></h3>
      <List items={m.items} />
    </div>
  )
}
