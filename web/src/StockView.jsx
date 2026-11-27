import React, { useEffect, useRef, useState } from 'react'
import { createChart, CrosshairMode } from 'lightweight-charts'
import { loadHist, loadBtStocks, loadNewsCached, fmt, lots, pct1 } from './api.js'
import { NewsPanel } from './News.jsx'
import Radar from './Radar.jsx'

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

export default function StockView({ code, row, bt }) {
  const [btStocks, setBtStocks] = useState(null)
  useEffect(() => { loadBtStocks().then(setBtStocks) }, [])
  const [news, setNews] = useState(null)
  useEffect(() => { loadNewsCached().then(setNews) }, [])
  const mine = btStocks?.[code]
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

  const pl = row?.plan
  const W = { tech: '技術', chips: '籌碼', fund: '基本面', news: '消息', risk: '風險' }
  return (
    <section className="stock">
      <a href="#/" className="back">← 返回選股器</a>
      <h2>{row ? `${row.name} ${row.code}` : code}{row && <span className={row.chg_pct >= 0 ? 'up' : 'dn'}> {fmt(row.close)}({row.chg_pct > 0 ? '+' : ''}{fmt(row.chg_pct)}%)</span>}</h2>
      <p className="legend"><i style={{ background: '#f59e0b' }} />MA5 <i style={{ background: '#3b82f6' }} />MA20 <i style={{ background: '#a855f7' }} />MA60</p>
      {err && <p className="banner err">K 線載入失敗:{err}</p>}
      <div ref={box} className="chart" />
      {row && (
        <>
          <div className="grid2">
            <div className="panel">
              <h3>五維量化評分 <b className="big">{row.score ?? '—'}</b><span className="muted"> / 100</span></h3>
              <Radar scores={row.scores} />
              <p className="muted small">
                權重:{Object.entries(row.weights_used || {}).map(([k, v]) => `${W[k]} ${(v * 100).toFixed(0)}%`).join('、')}
                。{row.scores?.news == null && '這檔近期無新聞,消息面不計分,其權重已按比例分配給其他維度。'}
              </p>
            </div>
            <div className="panel">
              <h3>操盤計畫(ATR 機械式)</h3>
              {pl ? (
                <dl className="plan">
                  <dt>建議買進區間</dt><dd>{fmt(pl.buy_low)} ~ {fmt(pl.buy_high)} {pl.in_zone ? <i className="tag">現價在區間內</i> : <i className="tag w">{row.close > pl.buy_high ? '等回檔' : '低於區間'}</i>}</dd>
                  <dt>波段停利價</dt><dd className="up">{fmt(pl.target)} <span className="muted">(+{fmt((pl.target / pl.entry - 1) * 100, 1)}%)</span></dd>
                  <dt>停損價</dt><dd className="dn">{fmt(pl.stop)} <span className="muted">({fmt((pl.stop / pl.entry - 1) * 100, 1)}%)</span></dd>
                  <dt>風險報酬比</dt><dd><b>1 : {fmt(pl.rr, 1)}</b></dd>
                </dl>
              ) : <p className="muted">資料不足,無法計算。</p>}
              <p className="muted small">進場價取區間中點;停損 = 進場 − 2×ATR(近 20 日低點有支撐時收斂,風險至少 1×ATR);停利 = 60 日高點,限制在進場 +2~+6×ATR。</p>
            </div>
          </div>
          <div className="cards">
            <div><span>RSI(14)</span><b>{fmt(row.rsi, 1)}</b></div>
            <div><span>K / D</span><b>{fmt(row.k, 1)} / {fmt(row.d, 1)}</b></div>
            <div><span>ATR(14)</span><b>{fmt(row.atr)}</b></div>
            <div><span>近一年最大回撤</span><b>{fmt(row.mdd, 1)}%</b></div>
            <div><span>法人連買天數</span><b>{row.inst_streak ?? '—'}</b></div>
            <div><span>法人近 3 日合計(張)</span><b>{lots(row.inst_net_3d)}</b></div>
            <div><span>本益比 / 淨值比</span><b>{fmt(row.pe, 1)} / {fmt(row.pb, 2)}</b></div>
            <div><span>殖利率 / 營收年增</span><b>{fmt(row.dy, 2)}% / {fmt(row.rev_yoy, 1)}%</b></div>
          </div>
        </>
      )}
      {row && <NewsPanel row={row} entry={news?.stocks?.[code]} meta={news?.meta} />}
      {bt && (
        <div className="panel" style={{ marginTop: 12 }}>
          <h3>本檔歷史回測(單檔、不含組合限制)</h3>
          {mine ? (
            <div className="tablewrap"><table>
              <thead><tr><th>策略</th><th>交易數</th><th>勝率</th><th>平均報酬</th><th>累積報酬</th></tr></thead>
              <tbody>{Object.entries(bt.strategies).map(([k, st]) => { const r = mine[k]; return (
                <tr key={k}><td>{st.label}</td><td>{r?.[0] ?? '—'}</td><td>{pct1(r?.[1], 0)}</td><td className={r?.[2] >= 0 ? 'up' : 'dn'}>{pct1(r?.[2])}</td><td className={r?.[3] >= 0 ? 'up' : 'dn'}>{pct1(r?.[3])}</td></tr>) })}
                <tr><td><b>買進持有(同期間)</b></td><td colSpan="3"></td><td>{pct1(Object.values(mine)[0]?.[4])}</td></tr></tbody>
            </table></div>
          ) : <p className="muted small">此檔未納入回測(歷史不足一年或流動性過低)。</p>}
          <p className="muted small">{bt.meta.start} ~ {bt.meta.end};單檔結果樣本小、雜訊大,請以組合回測頁為主。</p>
        </div>
      )}
      <p className="muted pad small">評分與價位為量化模型輸出,僅供研究參考,不構成投資建議。</p>
    </section>
  )
}
