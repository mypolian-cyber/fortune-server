import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readRedirect, savePending, readPending, clearPending, cacheKeyFor, confirmationPayload, saveReceipt, readReceipt, removeReceipt } from '../src/services/paymentFlow.mjs'

const form = { year: '1995', month: '5', day: '1', hour: 0, gender: 'M', calendar: 'solar' }
const order = { merchant_uid: 'fortune-year-full-test', amount: 1100, order_name: 'test', store_id: 'store-test' }
function storage() {
  const map = new Map()
  return { getItem: key => map.get(key) ?? null, setItem: (key, value) => map.set(key, value),
    removeItem: key => map.delete(key), get length() { return map.size }, key: i => [...map.keys()][i] }
}

test('PortOne V2 mobile callback camelCase and legacy compatibility', () => {
  assert.deepEqual(readRedirect({ pathname: '/payment/redirect', search: '?paymentId=fortune-1' }), { paymentId: 'fortune-1', code: null })
  assert.equal(readRedirect({ pathname: '/payment/redirect', search: '?payment_id=fortune-2' }).paymentId, 'fortune-2')
  assert.equal(readRedirect({ pathname: '/payment/redirect', search: '?paymentId=wrong%20id&code=FAIL' }).paymentId, null)
  assert.equal(readRedirect({ pathname: '/', search: '?paymentId=fortune-1' }), null)
})
test('all four services preserve context before PG', () => {
  for (const [type, data] of [
    ['year_full', { form, reading: 'old result' }], ['life', { form }],
    ['goonghap', { formA: form, formB: { ...form, gender: 'F' } }],
    ['yukim', { form, question_type: '재물', question_items: ['투자'], question_text: 'test' }],
  ]) {
    const s = storage(), key = cacheKeyFor(type, data)
    const saved = savePending(s, order, type, data, key)
    assert.deepEqual(readPending(s, order.merchant_uid), saved)
    assert.equal(saved.data.reading, undefined)
    assert.equal(readPending(s, 'different'), null)
    assert.deepEqual(confirmationPayload(saved.paymentId, saved), { payment_id: saved.paymentId, service_type: type, cache_key: key })
  }
})
test('storage failures prevent opening PG', () => {
  assert.throws(() => savePending({ setItem() { throw new Error('blocked') } }, order, 'year_full', { form }, 'test'))
  assert.throws(() => savePending(storage(), order, 'goonghap', { form }, 'test'))
})
test('wrong order cannot remove current pending; exact ID can', () => {
  const s = storage()
  savePending(s, order, 'year_full', { form }, 'test')
  clearPending(s, 'different')
  assert.ok(readPending(s, order.merchant_uid))
  clearPending(s, order.merchant_uid)
  assert.equal(readPending(s), null)
})
test('missing browser state still sends order ID for server verification', () => {
  assert.deepEqual(confirmationPayload(order.merchant_uid, null), { payment_id: order.merchant_uid })
})
test('cache key distinguishes zero hour, unknown hour, calendar and compatibility partners', () => {
  assert.notEqual(cacheKeyFor('life', { form }), cacheKeyFor('life', { form: { ...form, hour: null } }))
  assert.notEqual(cacheKeyFor('life', { form }), cacheKeyFor('life', { form: { ...form, calendar: 'lunar' } }))
  assert.notEqual(cacheKeyFor('goonghap', { formA: form, formB: form }), cacheKeyFor('goonghap', { formA: form, formB: { ...form, gender: 'F' } }))
})
test('same-day receipt has order reference, not a payment flag; expires on next Korean day', async () => {
  const s = storage(), key = cacheKeyFor('life', { form }), before = new Date('2026-12-26T14:59:59Z')
  await saveReceipt(s, 'life', key, order.merchant_uid, before)
  assert.equal(await readReceipt(s, 'life', key, before), order.merchant_uid)
  assert.equal(await readReceipt(s, 'life', key, new Date('2026-12-26T15:00:01Z')), null)
  assert.equal(await readReceipt(s, 'life', 'different', before), null)
  await removeReceipt(s, 'life', key, order.merchant_uid, before)
  assert.equal(await readReceipt(s, 'life', key, before), null)
})
