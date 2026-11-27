import React from 'react'

const KEYS = [['tech', '技術'], ['chips', '籌碼'], ['fund', '基本面'], ['news', '消息'], ['risk', '風險']]

// 純 SVG 五角雷達圖;缺資料的維度畫成虛線標籤「—」,不當成 0 分
export default function Radar({ scores, size = 260 }) {
  const c = size / 2, R = size * 0.34
  const pt = (i, v) => {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / 5
    return [c + Math.cos(a) * R * (v / 100), c + Math.sin(a) * R * (v / 100)]
  }
  const poly = (v) => KEYS.map((_, i) => pt(i, v).join(',')).join(' ')
  const data = KEYS.map(([k], i) => pt(i, scores?.[k] ?? 0).join(',')).join(' ')
  return (
    <svg viewBox={`0 0 ${size} ${size}`} className="radar" role="img" aria-label="五維評分雷達圖">
      {[25, 50, 75, 100].map((v) => <polygon key={v} points={poly(v)} fill="none" stroke="var(--line)" />)}
      {KEYS.map((_, i) => { const [x, y] = pt(i, 100); return <line key={i} x1={c} y1={c} x2={x} y2={y} stroke="var(--line)" /> })}
      <polygon points={data} fill="var(--accent)" fillOpacity="0.28" stroke="var(--accent)" strokeWidth="2" />
      {KEYS.map(([k, l], i) => {
        const [x, y] = pt(i, 128); const v = scores?.[k]
        return (
          <text key={k} x={x} y={y} textAnchor="middle" dominantBaseline="middle" fontSize="12" fill={v == null ? 'var(--muted)' : 'var(--fg)'}>
            {l} {v == null ? '—' : Math.round(v)}
          </text>
        )
      })}
    </svg>
  )
}
