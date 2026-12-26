import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fetchPaidResult } from '../src/services/paidResult.mjs'

const form = { year: '1995', month: '5', day: '1', hour: 0, gender: 'M', calendar: 'lunar', is_leap: 1 }
test('year and lifetime restored data call the selected service, not stale state', async () => {
  for (const type of ['year_full', 'life']) {
    const result = await fetchPaidResult(type, { form }, { calculateSaju: async data => {
      assert.equal(data.service_type, type)
      assert.equal(data.hour, 0)
      assert.equal(data.year, 1995)
      assert.equal(data.calendar, 'lunar')
      assert.equal(data.is_leap, true)
      assert.equal(data.target_year, type === 'year_full' ? 2027 : 2026)
      return { success: true, reading: 'test', target_year: data.target_year }
    } }, 2026)
    assert.equal(result.form.service_type, type)
    assert.equal(result.reading, 'test')
  }
})
test('compatibility restores both people', async () => {
  const result = await fetchPaidResult('goonghap', { formA: form, formB: { ...form, gender: 'F' } },
    { calculateGoonghap: async data => {
      assert.equal(data.person_a.gender, 'M')
      assert.equal(data.person_b.gender, 'F')
      return { success: true }
    } }, 2026)
  assert.equal(result.type, 'goonghap')
})
test('question reading restores question and date, never invents a replacement', async () => {
  const source = { form, question_type: '재물', question_items: ['투자'], question_text: 'test' }
  const result = await fetchPaidResult('yukim', source, { calculateYukim: async data => {
    assert.equal(data.year, 1995)
    assert.equal(data.question_type, source.question_type)
    assert.deepEqual(data.question_items, source.question_items)
    assert.equal(data.question_text, 'test')
    return { success: true }
  } })
  assert.equal(result.type, 'yukim')
  await assert.rejects(fetchPaidResult('yukim', {}, {}), /Missing question form/)
})
test('failed content response is not treated as successfully delivered', async () => {
  await assert.rejects(fetchPaidResult('life', { form }, { calculateSaju: async () => ({ success: false }) }), /Result not ready/)
})

test('annual checkout recovery rejects a successful response with stale or missing year', async () => {
  for (const result of [{ success: true, target_year: 2026 }, { success: true }]) {
    await assert.rejects(fetchPaidResult('year_full', { form }, { calculateSaju: async () => result }), /2027년/)
  }
})
test('annual result labels and request are fixed to the 2027 product', async () => {
  const { ANNUAL_FORTUNE_YEAR, ANNUAL_LABEL, ANNUAL_FULL_LABEL, verifyAnnualResult } = await import('../src/services/fortuneYear.mjs')
  assert.equal(ANNUAL_FORTUNE_YEAR, 2027)
  assert.equal(ANNUAL_LABEL, '2027년 운세')
  assert.equal(ANNUAL_FULL_LABEL, '2027년 운세 FULL')
  assert.throws(() => verifyAnnualResult({ success: true, target_year: 2026 }), /2027년/)
  const data = await fetchPaidResult('year_full', { form }, { calculateSaju: async request => {
    assert.equal(request.target_year, 2027)
    assert.equal(request.year, 1995)
    return { success: true, target_year: 2027 }
  } })
  assert.equal(data.target_year, 2027)
})
