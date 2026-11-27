import test from 'node:test'
import assert from 'node:assert/strict'
import { buildRules, DEFAULT_PUSH } from './rules.js'

const byCode = {
  2330: { code: '2330', name: '台積電', market: '上市', avg_vol20: 30_000_000, plan: { stop: 950, target: 1100 } },
  6488: { code: '6488', name: '環球晶', market: '上櫃', avg_vol20: 2_000_000, plan: null },
}

test('buildRules: 市場代碼、停損停利、均量(股→張)', () => {
  const r = buildRules({
    alerts: [{ id: 1, code: '2330', dir: 'above', price: 1000 }, { id: 2, code: '0000', dir: 'above', price: 1 }],
    watch: [{ code: '6488' }], portfolio: { pos: [{ code: '2330', shares: 1000, cost: 900 }, { code: '6488', shares: 500, cost: 0 }] }, byCode })
  assert.equal(r.alerts.length, 1); assert.equal(r.alerts[0].id, '1'); assert.equal(r.alerts[0].m, 'tse')
  assert.deepEqual(r.holdings[0], { code: '2330', m: 'tse', name: '台積電', shares: 1000, cost: 900, stop: 950, target: 1100 })
  assert.deepEqual([r.holdings[1].stop, r.holdings[1].target, r.holdings[1].cost, r.holdings[1].m], [null, null, null, 'otc'])
  assert.deepEqual(r.watch[0], { code: '6488', m: 'otc', name: '環球晶', avgVolLots: 2000 })
})

test('buildRules: 預設值與選股條件', () => {
  const r = buildRules({ byCode })
  assert.deepEqual(r.push, DEFAULT_PUSH); assert.equal(r.screen.maxPrice, 2000); assert.equal(r.screen.instMin, 3)
  const r2 = buildRules({ byCode, push: { volume: false }, filters: { maxPrice: 500, goldenD: true, market: '上櫃' } })
  assert.equal(r2.push.volume, false); assert.equal(r2.push.light, true); assert.equal(r2.screen.maxPrice, 500); assert.equal(r2.screen.goldenD, true)
})
