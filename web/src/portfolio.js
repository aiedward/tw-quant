// 持股風險計算(純函式,無 DOM 依賴,可用 node --test 測試)

/** 集中度:rows=[{code,value}] → 權重、前一/前三大比重、HHI、有效持股數(1/HHI) */
export function concentration(rows) {
  const total = rows.reduce((a, r) => a + r.value, 0)
  if (!(total > 0)) return { weights: [], top1: 0, top3: 0, hhi: 0, effN: 0 }
  const weights = rows.map((r) => ({ code: r.code, w: r.value / total })).sort((a, b) => b.w - a.w)
  const hhi = weights.reduce((a, x) => a + x.w * x.w, 0)
  return { weights, top1: weights[0].w, top3: weights.slice(0, 3).reduce((a, x) => a + x.w, 0), hhi, effN: 1 / hhi }
}

/** 以「目前股數不變」回推歷史市值曲線;只取所有持股都有報價的日期。 */
export function equityCurve(positions, histMap) {
  const maps = positions.map((p) => ({ p, m: new Map((histMap[p.code]?.bars || []).map((b) => [b[0], b[4]])) }))
  if (!maps.length || maps.some((x) => x.m.size === 0)) return []
  let ts = [...maps[0].m.keys()]
  for (const x of maps.slice(1)) ts = ts.filter((t) => x.m.has(t))
  ts.sort((a, b) => a - b)
  return ts.map((t) => ({ t, v: maps.reduce((a, x) => a + x.p.shares * x.m.get(t), 0) }))
}

export const returns = (vals) => vals.slice(1).map((v, i) => v / vals[i] - 1)

/** 最大回撤(正數,0.23 = -23%) */
export function maxDrawdown(vals) {
  let peak = -Infinity, mdd = 0
  for (const v of vals) { peak = Math.max(peak, v); mdd = Math.max(mdd, 1 - v / peak) }
  return mdd
}

/** 歷史模擬法 1 日 VaR(正數損失比例) */
export function varHist(rets, conf = 0.95) {
  if (rets.length < 20) return null
  const s = [...rets].sort((a, b) => a - b)
  return Math.max(0, -s[Math.floor((1 - conf) * s.length)])
}

export const stdev = (xs) => {
  if (xs.length < 2) return null
  const m = xs.reduce((a, x) => a + x, 0) / xs.length
  return Math.sqrt(xs.reduce((a, x) => a + (x - m) ** 2, 0) / (xs.length - 1))
}

/** 對大盤 Beta:curve=[{t,v}], twii=[[t,close]];以相同日期對齊後做日報酬迴歸 */
export function beta(curve, twii) {
  const idx = new Map(twii.map(([t, c]) => [t, c]))
  const pairs = curve.filter((x) => idx.has(x.t))
  if (pairs.length < 30) return null
  const p = returns(pairs.map((x) => x.v)), m = returns(pairs.map((x) => idx.get(x.t)))
  const mp = p.reduce((a, x) => a + x, 0) / p.length, mm = m.reduce((a, x) => a + x, 0) / m.length
  let cov = 0, vm = 0
  for (let i = 0; i < p.length; i++) { cov += (p[i] - mp) * (m[i] - mm); vm += (m[i] - mm) ** 2 }
  return vm > 0 ? cov / vm : null
}

/** 所有持股都打到停損價時的總虧損(元);沒有停損價的持股以 notStopped 列出 */
export function stopRisk(items) {
  let loss = 0; const notStopped = []
  for (const it of items) {
    if (it.stop == null) { notStopped.push(it.code); continue }
    loss += Math.max(0, it.price - it.stop) * it.shares
  }
  return { loss, notStopped }
}
