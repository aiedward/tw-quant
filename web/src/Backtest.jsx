import React, { useEffect, useRef, useState } from 'react'
import { createChart } from 'lightweight-charts'
import { pct1, fmt } from './api.js'

const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim()
const dd = (curve) => { let pk = -Infinity; return curve.map(([t, v]) => { pk = Math.max(pk, v); return { time: t, value: (v / pk - 1) * 100 } }) }

function Charts({ s, bench }) {
  const eqRef = useRef(null), ddRef = useRef(null)
  useEffect(() => {
    const base = { autoSize: true, layout: { background: { color: 'transparent' }, textColor: css('--fg') },
      grid: { vertLines: { color: css('--line') }, horzLines: { color: css('--line') } },
      rightPriceScale: { borderColor: css('--line') }, timeScale: { borderColor: css('--line') } }
    const a = createChart(eqRef.current, base), b = createChart(ddRef.current, base)
    a.addLineSeries({ color: css('--accent'), lineWidth: 2, title: '策略' }).setData(s.curve.map(([t, v]) => ({ time: t, value: v })))
    if (bench) a.addLineSeries({ color: '#9ca3af', lineWidth: 1, title: '加權指數' }).setData(bench.curve.map(([t, v]) => ({ time: t, value: v })))
    b.addAreaSeries({ lineColor: '#dc2626', topColor: '#dc262655', bottomColor: '#dc262611', priceFormat: { type: 'custom', formatter: (x) => `${x.toFixed(0)}%` } }).setData(dd(s.curve))
    a.timeScale().fitContent(); b.timeScale().fitContent()
    a.timeScale().subscribeVisibleLogicalRangeChange((r) => r && b.timeScale().setVisibleLogicalRange(r))
    return () => { a.remove(); b.remove() }
  }, [s, bench])
  return (
    <>
      <p className="legend"><i style={{ background: 'var(--accent)' }} />策略淨值(起始=1)<i style={{ background: '#9ca3af' }} />加權指數</p>
      <div ref={eqRef} className="chart short" />
      <p className="muted small" style={{ margin: '6px 0 0' }}>回撤</p>
      <div ref={ddRef} className="chart xshort" />
    </>
  )
}

const Trades = ({ rows }) => (
  <div className="tablewrap"><table>
    <thead><tr><th>名稱</th><th>進場</th><th>出場</th><th>天數</th><th>出場原因</th><th>報酬</th></tr></thead>
    <tbody>{rows.map((t, i) => (
      <tr key={i}><td><b>{t.name}</b> <span className="muted">{t.code}</span></td><td>{t.entry}</td><td>{t.exit}</td><td>{t.hold}</td>
        <td>{{ stop: '停損', signal: '訊號', open: '未平倉' }[t.reason] || t.reason}</td>
        <td className={t.ret >= 0 ? 'up' : 'dn'}>{pct1(t.ret)}</td></tr>))}</tbody>
  </table></div>
)

export default function Backtest({ bt }) {
  const [key, setKey] = useState('ma_cross')
  if (!bt) return <p className="banner err">尚無回測資料(backtest.json)。請確認資料管線有產出。</p>
  const keys = Object.keys(bt.strategies)
  const s = bt.strategies[key] || bt.strategies[keys[0]]
  const m = bt.meta, b = bt.benchmark
  const years = [...new Set([...Object.keys(s.yearly), ...Object.keys(b?.yearly || {})])].sort()
  const row = (k, x, label, sel) => (
    <tr key={k} className={sel ? 'sel' : ''} onClick={() => k && setKey(k)}>
      <td><b>{label}</b></td><td className={x.metrics.total >= 0 ? 'up' : 'dn'}>{pct1(x.metrics.total)}</td><td>{pct1(x.metrics.cagr)}</td>
      <td>-{pct1(x.metrics.mdd)}</td><td>{fmt(x.metrics.sharpe)}</td>
      <td>{x.trades?.n ?? '—'}</td><td>{pct1(x.trades?.win, 0)}</td><td>{fmt(x.trades?.profit_factor)}</td><td>{x.exposure != null ? pct1(x.exposure, 0) : '—'}</td>
    </tr>)
  return (
    <section>
      <h2>策略回測</h2>
      <p className="muted small">
        {m.start} ~ {m.end},{m.stocks} 檔(流動性過濾後);最多同時持有 {m.max_positions} 檔、等權重;停損 進場價 − {m.atr_stop}×ATR;
        手續費 {(m.costs.commission * 100).toFixed(4)}%×{m.costs.discount} 折、證交稅 {(m.costs.tax * 100).toFixed(1)}%、單邊滑價 {(m.costs.slippage * 100).toFixed(1)}%。
      </p>
      <div className="banner">{m.notes.join(';')}。</div>
      <div className="tablewrap"><table className="bt">
        <thead><tr><th>策略(點選查看)</th><th>總報酬</th><th>年化</th><th>最大回撤</th><th>Sharpe</th><th>交易數</th><th>勝率</th><th>獲利因子</th><th>平均持股水位</th></tr></thead>
        <tbody>{keys.map((k) => row(k, bt.strategies[k], bt.strategies[k].label, k === key))}{b && row(null, { metrics: b.metrics }, '基準:加權指數買進持有', false)}</tbody>
      </table></div>

      <div className="panel" style={{ marginTop: 12 }}>
        <h3>{s.label}</h3>
        <p className="muted small" style={{ margin: '0 0 6px' }}>{s.desc}</p>
        <Charts s={s} bench={b} />
      </div>

      <div className="grid2">
        <div className="panel">
          <h3>逐年報酬</h3>
          <table className="compact"><thead><tr><th>年度</th><th>策略</th>{b && <th>加權指數</th>}</tr></thead>
            <tbody>{years.map((y) => <tr key={y}><td>{y}</td><td className={(s.yearly[y] ?? 0) >= 0 ? 'up' : 'dn'}>{pct1(s.yearly[y])}</td>{b && <td>{pct1(b.yearly[y])}</td>}</tr>)}</tbody></table>
        </div>
        <div className="panel">
          <h3>交易統計</h3>
          <dl className="plan">
            <dt>平均獲利</dt><dd className="up">{pct1(s.trades.avg_win)}</dd><dt>平均虧損</dt><dd className="dn">{pct1(s.trades.avg_loss)}</dd>
            <dt>平均持有</dt><dd>{fmt(s.trades.avg_hold, 1)} 個交易日</dd><dt>停損出場占比</dt><dd>{pct1(s.trades.stop_rate, 0)}</dd>
            <dt>Calmar</dt><dd>{fmt(s.metrics.calmar)}</dd><dt>年化波動</dt><dd>{pct1(s.metrics.vol)}</dd>
          </dl>
        </div>
      </div>
      <h3>最佳 8 筆</h3><Trades rows={s.best} />
      <h3>最差 8 筆</h3><Trades rows={s.worst} />
      <p className="muted small">回測結果受倖存者偏差與固定參數影響,實際成交價可能因流動性與漲跌停而不同;過去績效不代表未來。</p>
    </section>
  )
}
