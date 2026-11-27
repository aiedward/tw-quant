import React, { useEffect, useRef, useState } from 'react'
import { createChart, CrosshairMode } from 'lightweight-charts'
import { loadHist, fmt, lots } from './api.js'

const sma = (bars, n) => {
  const out = []
  let sum = 0
  bars.forEach((b, i) => {
    sum += b[4]
    if (i >= n) sum -= bars[i - n][4]
    if (i >= n - 1) out.push({ time: b[0], value: +(sum / n).toFixed(2) })
  })
  return out
}
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim()

export default function StockView({ code, row }) {
  const box = useRef(null)
  const [hist, setHist] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { setHist(null); setErr(null); loadHist(code).then(setHist).catch((e) => setErr(e.message)) }, [code])

  useEffect(() => {
    if (!hist || !box.current) return
    const up = css('--up'), dn = css('--dn'), fg = css('--fg'), grid = css('--line')
    const chart = createChart(box.current, {
      autoSize: true,
      layout: { background: { color: 'transparent' }, textColor: fg },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: grid },
      timeScale: { borderColor: grid, timeVisible: false },
    })
    const k = chart.addCandlestickSeries({ upColor: up, downColor: dn, borderUpColor: up, borderDownColor: dn, wickUpColor: up, wickDownColor: dn })
    k.setData(hist.bars.map(([t, o, h, l, c]) => ({ time: t, open: o, high: h, low: l, close: c })))
    const v = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'vol' })
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } })
    v.setData(hist.bars.map(([t, o, , , c, vol]) => ({ time: t, value: vol, color: (c >= o ? up : dn) + '99' })))
    ;[[5, '#f59e0b'], [20, '#3b82f6'], [60, '#a855f7']].forEach(([n, color]) => {
      chart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false }).setData(sma(hist.bars, n))
    })
    chart.timeScale().fitContent()
    return () => chart.remove()
  }, [hist])

  const stop = row?.atr ? row.close - 2 * row.atr : null
  return (
    <section className="stock">
      <a href="#/" className="back">← 返回選股器</a>
      <h2>{row ? `${row.name} ${row.code}` : code}{row && <span className={row.chg_pct >= 0 ? 'up' : 'dn'}> {fmt(row.close)}({row.chg_pct > 0 ? '+' : ''}{fmt(row.chg_pct)}%)</span>}</h2>
      <p className="legend"><i style={{ background: '#f59e0b' }} />MA5 <i style={{ background: '#3b82f6' }} />MA20 <i style={{ background: '#a855f7' }} />MA60</p>
      {err && <p className="banner err">K 線載入失敗:{err}</p>}
      <div ref={box} className="chart" />
      {row && (
        <div className="cards">
          <div><span>RSI(14)</span><b>{fmt(row.rsi, 1)}</b></div>
          <div><span>K / D</span><b>{fmt(row.k, 1)} / {fmt(row.d, 1)}</b></div>
          <div><span>ATR(14)</span><b>{fmt(row.atr)}</b></div>
          <div><span>ATR 2× 參考停損</span><b>{fmt(stop)}</b></div>
          <div><span>法人連買天數</span><b>{row.inst_streak ?? '—'}</b></div>
          <div><span>法人近 3 日合計(張)</span><b>{lots(row.inst_net_3d)}</b></div>
        </div>
      )}
      <p className="muted pad">五維評分、買進區間、停利停損與風險報酬比將在第二階段加入;目前停損僅為 ATR 機械式參考。</p>
    </section>
  )
}
