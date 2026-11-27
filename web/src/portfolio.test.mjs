import test from 'node:test'
import assert from 'node:assert/strict'
import { concentration, equityCurve, maxDrawdown, varHist, beta, stopRisk, returns } from './portfolio.js'

const close = (a, b, e = 1e-9) => assert.ok(Math.abs(a - b) < e, `${a} !≈ ${b}`)

test('concentration: HHI / top weights', () => {
  const c = concentration([{ code: 'A', value: 50 }, { code: 'B', value: 30 }, { code: 'C', value: 20 }])
  close(c.top1, 0.5); close(c.top3, 1); close(c.hhi, 0.25 + 0.09 + 0.04); close(c.effN, 1 / 0.38)
  assert.equal(concentration([]).effN, 0)
})

test('maxDrawdown', () => {
  close(maxDrawdown([100, 120, 90, 110, 80]), 1 - 80 / 120)
  assert.equal(maxDrawdown([1, 2, 3]), 0)
})

test('equityCurve intersects dates and uses fixed shares', () => {
  const h = { A: { bars: [[1, 0, 0, 0, 10, 0], [2, 0, 0, 0, 11, 0], [3, 0, 0, 0, 12, 0]] }, B: { bars: [[2, 0, 0, 0, 5, 0], [3, 0, 0, 0, 6, 0]] } }
  const c = equityCurve([{ code: 'A', shares: 2 }, { code: 'B', shares: 10 }], h)
  assert.deepEqual(c, [{ t: 2, v: 22 + 50 }, { t: 3, v: 24 + 60 }])
  assert.deepEqual(equityCurve([{ code: 'Z', shares: 1 }], h), [])
})

test('varHist 95% and short sample', () => {
  const r = Array.from({ length: 100 }, (_, i) => (i - 50) / 1000) // -5% .. +4.9%
  close(varHist(r), 0.045)
  assert.equal(varHist([0.01, -0.01]), null)
})

test('beta of 2x leveraged market ≈ 2', () => {
  const m = [100]; for (let i = 1; i < 60; i++) m.push(m[i - 1] * (1 + Math.sin(i) * 0.01))
  const mr = returns(m); const p = [1000]; mr.forEach((x) => p.push(p[p.length - 1] * (1 + 2 * x)))
  const b = beta(p.map((v, i) => ({ t: i, v })), m.map((c, i) => [i, c]))
  assert.ok(Math.abs(b - 2) < 0.01, String(b))
})

test('stopRisk', () => {
  const r = stopRisk([{ code: 'A', price: 100, stop: 90, shares: 1000 }, { code: 'B', price: 50, stop: null, shares: 10 }])
  assert.equal(r.loss, 10000); assert.deepEqual(r.notStopped, ['B'])
})
