// 把 App 內的警示/持股/自選股/選股條件組成要同步給 Worker 的規則(純函式,可測試)

export const DEFAULT_PUSH = { light: true, screen: true, holdings: true, limit: true, volume: true }

const mkt = (row) => (row?.market === '上櫃' ? 'otc' : 'tse')

export function buildRules({ alerts = [], watch = [], portfolio = { pos: [] }, filters = {}, push = DEFAULT_PUSH, byCode = {} }) {
  const row = (c) => byCode[c]
  return {
    v: 1,
    alerts: alerts.filter((a) => row(a.code)).map((a) => ({ id: String(a.id), code: a.code, m: mkt(row(a.code)), name: row(a.code).name, dir: a.dir, price: a.price })),
    holdings: (portfolio.pos || []).filter((p) => row(p.code)).map((p) => ({
      code: p.code, m: mkt(row(p.code)), name: row(p.code).name, shares: p.shares, cost: p.cost || null,
      stop: row(p.code).plan?.stop ?? null, target: row(p.code).plan?.target ?? null })),
    watch: watch.filter((w) => row(w.code)).map((w) => ({
      code: w.code, m: mkt(row(w.code)), name: row(w.code).name,
      avgVolLots: row(w.code).avg_vol20 ? Math.round(row(w.code).avg_vol20 / 1000) : null })),
    push: { ...DEFAULT_PUSH, ...push },
    screen: { maxPrice: filters.maxPrice ?? 2000, instMin: filters.instMin ?? 3, goldenD: !!filters.goldenD, goldenW: !!filters.goldenW,
      minScore: filters.minScore ?? 0, market: filters.market ?? '全部' },
  }
}
