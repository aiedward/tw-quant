import React, { useEffect, useMemo, useState } from 'react'
import { loadHist, fmt } from './api.js'
import { concentration, equityCurve, maxDrawdown, returns, varHist, stdev, beta, stopRisk } from './portfolio.js'

const KEY = 'portfolio-v1'
const read = () => { try { return JSON.parse(localStorage.getItem(KEY) || '{"pos":[],"cash":0}') } catch { return { pos: [], cash: 0 } } }
const pct = (x, d = 1) => (x == null ? '—' : `${(x * 100).toFixed(d)}%`)
const money = (x) => Math.round(x).toLocaleString('zh-TW')

function Metric({ label, value, level, hint }) {
  return <div className={`metric ${level || ''}`}><span>{label}</span><b>{value}</b>{hint && <small>{hint}</small>}</div>
}

export default function Portfolio({ byCode, risk }) {
  const [st, setSt] = useState(read)
  const [code, setCode] = useState(''); const [shares, setShares] = useState(''); const [cost, setCost] = useState('')
  const [hist, setHist] = useState({})
  const save = (n) => { setSt(n); try { localStorage.setItem(KEY, JSON.stringify(n)) } catch {} }

  useEffect(() => {
    st.pos.filter((p) => !hist[p.code]).forEach((p) => loadHist(p.code).then((h) => setHist((o) => ({ ...o, [p.code]: h }))).catch(() => {}))
  }, [st.pos]) // eslint-disable-line

  const items = useMemo(() => st.pos.map((p) => {
    const r = byCode[p.code]
    return { ...p, name: r?.name || p.code, price: r?.close ?? 0, stop: r?.plan?.stop ?? null, value: (r?.close ?? 0) * p.shares }
  }), [st.pos, byCode])

  const m = useMemo(() => {
    if (!items.length) return null
    const stockValue = items.reduce((a, i) => a + i.value, 0)
    const equity = stockValue + (st.cash || 0)
    const conc = concentration(items.map((i) => ({ code: i.code, value: i.value })))
    const curve = equityCurve(items.map((i) => ({ code: i.code, shares: i.shares })), hist)
    const vals = curve.map((x) => x.v), rets = returns(vals)
    const sd = stdev(rets)
    return {
      stockValue, equity, conc, exposure: equity ? stockValue / equity : 0,
      pnl: items.reduce((a, i) => a + (i.price - (i.cost || i.price)) * i.shares, 0),
      mdd: vals.length > 60 ? maxDrawdown(vals) : null, days: vals.length,
      var95: varHist(rets), vol: sd == null ? null : sd * Math.sqrt(252),
      beta: risk?.twii ? beta(curve, risk.twii) : null,
      stops: stopRisk(items), loaded: items.every((i) => hist[i.code]),
    }
  }, [items, hist, st.cash, risk])

  const add = () => {
    if (!byCode[code] || !(+shares > 0)) return
    save({ ...st, pos: [...st.pos.filter((p) => p.code !== code), { code, shares: +shares, cost: +cost || 0 }] })
    setCode(''); setShares(''); setCost('')
  }
  const lv = (x, a, b) => (x == null ? '' : x >= b ? 'bad' : x >= a ? 'warn' : 'ok')
  const mktCap = { green: 1, yellow: 0.7, red: 0.3 }[risk?.light]

  return (
    <section>
      <h2>持股風險</h2>
      <p className="muted small">持股只存在你這台裝置的瀏覽器(localStorage),不會上傳。價格使用最近收盤價。</p>
      <div className="filters">
        <input placeholder="代號" value={code} onChange={(e) => setCode(e.target.value.trim())} style={{ width: 90 }} />
        <input type="number" placeholder="股數" value={shares} onChange={(e) => setShares(e.target.value)} />
        <input type="number" placeholder="成本價(選填)" style={{ width: 130 }} value={cost} onChange={(e) => setCost(e.target.value)} />
        <button onClick={add} disabled={!byCode[code] || !(+shares > 0)}>新增 / 更新</button>
        <label>現金(元)<input type="number" min="0" value={st.cash || ''} onChange={(e) => save({ ...st, cash: +e.target.value || 0 })} /></label>
      </div>
      {!items.length && <p className="muted pad">尚無持股。輸入代號與股數(例如 DEMO 資料可用 9001)。</p>}
      {items.length > 0 && (
        <>
          <div className="tablewrap"><table>
            <thead><tr><th>名稱</th><th>股數</th><th>現價</th><th>市值</th><th>比重</th><th>損益%</th><th>停損價</th><th></th></tr></thead>
            <tbody>{items.map((i) => (
              <tr key={i.code}>
                <td><b>{i.name}</b> <span className="muted">{i.code}</span></td><td>{money(i.shares)}</td><td>{fmt(i.price)}</td>
                <td>{money(i.value)}</td><td>{pct(m.stockValue ? i.value / m.stockValue : 0)}</td>
                <td className={i.cost && i.price >= i.cost ? 'up' : i.cost ? 'dn' : ''}>{i.cost ? pct(i.price / i.cost - 1) : '—'}</td>
                <td>{fmt(i.stop)}</td>
                <td><button onClick={() => save({ ...st, pos: st.pos.filter((p) => p.code !== i.code) })}>刪除</button></td>
              </tr>))}</tbody>
          </table></div>

          {m && (
            <div className="metrics">
              <Metric label="股票市值 / 總資產" value={`${money(m.stockValue)} / ${money(m.equity)}`} hint={`持股水位 ${pct(m.exposure, 0)}`}
                level={mktCap != null ? (m.exposure > mktCap + 0.2 ? 'bad' : m.exposure > mktCap ? 'warn' : 'ok') : ''} />
              <Metric label="第一大持股比重" value={pct(m.conc.top1)} level={lv(m.conc.top1, 0.3, 0.45)} hint="≥30% 偏集中、≥45% 高度集中" />
              <Metric label="前三大持股比重" value={pct(m.conc.top3)} level={lv(m.conc.top3, 0.6, 0.8)} />
              <Metric label="有效持股數(1/HHI)" value={fmt(m.conc.effN, 1)} level={m.conc.effN < 3 ? 'bad' : m.conc.effN < 5 ? 'warn' : 'ok'} hint={`實際 ${items.length} 檔`} />
              <Metric label="近一年歷史最大回撤" value={m.mdd == null ? (m.loaded ? '資料不足' : '計算中…') : `-${pct(m.mdd)}`} level={lv(m.mdd, 0.15, 0.25)} hint={`以目前持股回推 ${m.days} 個交易日`} />
              <Metric label="1 日 VaR(95%)" value={pct(m.var95, 2)} hint={m.var95 != null ? `約 ${money(m.var95 * m.equity)} 元` : ''} />
              <Metric label="年化波動 / Beta" value={`${pct(m.vol)} / ${m.beta == null ? '—' : fmt(m.beta, 2)}`} hint="Beta 相對加權指數" />
              <Metric label="全數觸及停損總虧損" value={`${money(m.stops.loss)}(${pct(m.equity ? m.stops.loss / m.equity : 0)})`} level={lv(m.equity ? m.stops.loss / m.equity : 0, 0.05, 0.1)}
                hint={m.stops.notStopped.length ? `${m.stops.notStopped.join('、')} 無停損價` : '停損 = 各股 ATR 計畫'} />
            </div>
          )}
          {risk && mktCap != null && m && <p className="banner">大盤{risk.light === 'green' ? '綠' : risk.light === 'yellow' ? '黃' : '紅'}燈,參考持股水位 {risk.exposure};你目前 {pct(m.exposure, 0)}。</p>}
          <p className="muted small">最大回撤與 VaR 是以「目前股數不變」對過去走勢的回推,不代表未來;未含手續費、除權息與流動性衝擊。</p>
        </>
      )}
    </section>
  )
}
