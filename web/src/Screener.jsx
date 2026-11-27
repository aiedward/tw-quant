import React, { useMemo, useState } from 'react'
import { fmt, lots } from './api.js'

const DEFAULT = { maxPrice: 2000, instMin: 3, goldenD: false, goldenW: false, market: '全部', minVol: 0, minScore: 0, q: '' }
const COLS = [
  ['code', '代號'], ['close', '收盤'], ['chg_pct', '漲跌%'], ['volume', '量(張)'],
  ['score', '綜合分'], ['news_score', '消息'], ['inst_streak', '法人連買'], ['rsi', 'RSI'], ['k', 'K'],
]

export default function Screener({ data }) {
  const [f, setF] = useState(() => {
    try { return { ...DEFAULT, ...JSON.parse(localStorage.getItem('filters') || '{}') } } catch { return DEFAULT }
  })
  const [sort, setSort] = useState(['chg_pct', -1])
  const set = (k, v) => setF((o) => { const n = { ...o, [k]: v }; try { localStorage.setItem('filters', JSON.stringify(n)) } catch {} ; return n })

  const rows = useMemo(() => {
    const q = f.q.trim().toLowerCase()
    const out = data.stocks.filter((s) =>
      (!f.maxPrice || s.close <= f.maxPrice) &&
      (f.market === '全部' || s.market === f.market) &&
      (!f.instMin || (s.inst_streak ?? 0) >= f.instMin) &&
      (!f.goldenD || s.golden_d) && (!f.goldenW || s.golden_w) &&
      (!f.minScore || (s.score ?? 0) >= f.minScore) &&
      (!f.minVol || (s.avg_vol20 ?? 0) / 1000 >= f.minVol) &&
      (!q || s.code.includes(q) || s.name.toLowerCase().includes(q)))
    const [k, dir] = sort
    return out.sort((a, b) => ((a[k] ?? -Infinity) > (b[k] ?? -Infinity) ? 1 : -1) * dir)
  }, [data, f, sort])

  const th = (k) => () => setSort(([ok, od]) => [k, ok === k ? -od : -1])
  return (
    <section>
      <div className="filters">
        <label>股價 ≤<input type="number" value={f.maxPrice} onChange={(e) => set('maxPrice', +e.target.value)} /></label>
        <label>法人連買 ≥ 天<input type="number" min="0" value={f.instMin} onChange={(e) => set('instMin', +e.target.value)} /></label>
        <label>20日均量 ≥ 張<input type="number" min="0" value={f.minVol} onChange={(e) => set('minVol', +e.target.value)} /></label>
        <label>綜合分 ≥<input type="number" min="0" max="100" value={f.minScore} onChange={(e) => set('minScore', +e.target.value)} /></label>
        <label>市場<select value={f.market} onChange={(e) => set('market', e.target.value)}><option>全部</option><option>上市</option><option>上櫃</option></select></label>
        <label className="chk"><input type="checkbox" checked={f.goldenD} onChange={(e) => set('goldenD', e.target.checked)} />日線黃金交叉</label>
        <label className="chk"><input type="checkbox" checked={f.goldenW} onChange={(e) => set('goldenW', e.target.checked)} />週線黃金交叉</label>
        <input className="search" placeholder="搜尋代號/名稱" value={f.q} onChange={(e) => set('q', e.target.value)} />
        <button onClick={() => { setF(DEFAULT); try { localStorage.removeItem('filters') } catch {} }}>重設</button>
      </div>
      {!data.meta.inst_available && f.instMin > 0 && <p className="banner err">本次未取得法人資料,「法人連買」條件會排除所有個股;請把條件設為 0。</p>}
      <p className="muted pad">符合 {rows.length} / {data.stocks.length} 檔(日線 MA5×MA20、週線 MA5×MA10,近 5 根內交叉)</p>
      <div className="tablewrap">
        <table>
          <thead><tr>
            <th onClick={th('name')}>名稱</th>
            {COLS.map(([k, l]) => <th key={k} onClick={th(k)} className={sort[0] === k ? 'sorted' : ''}>{l}{sort[0] === k ? (sort[1] > 0 ? ' ▲' : ' ▼') : ''}</th>)}
            <th>訊號</th>
          </tr></thead>
          <tbody>
            {rows.slice(0, 300).map((s) => (
              <tr key={s.code} onClick={() => (location.hash = `#/s/${s.code}`)}>
                <td><b>{s.name}</b> <span className="muted">{s.market}</span></td>
                <td>{s.code}</td>
                <td>{fmt(s.close)}</td>
                <td className={s.chg_pct > 0 ? 'up' : s.chg_pct < 0 ? 'dn' : ''}>{s.chg_pct > 0 ? '+' : ''}{fmt(s.chg_pct)}%</td>
                <td>{lots(s.volume)}</td>
                <td><b className={s.score >= 65 ? 'up' : ''}>{s.score ?? '—'}</b></td>
                <td className={s.news_score >= 60 ? 'up' : s.news_score <= 40 ? 'dn' : ''}>{s.news_score ?? '—'}</td>
                <td>{s.inst_streak ?? '—'}</td>
                <td>{fmt(s.rsi, 1)}</td>
                <td>{fmt(s.k, 1)}</td>
                <td>{s.golden_d && <i className="tag">日金叉</i>}{s.golden_w && <i className="tag w">週金叉</i>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length > 300 && <p className="muted pad">僅顯示前 300 筆,請再收斂條件。</p>}
      </div>
    </section>
  )
}
