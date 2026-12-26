import { ANNUAL_FORTUNE_YEAR, isAnnualService, verifyAnnualResult } from './fortuneYear.mjs'

export async function fetchPaidResult(serviceType, source, api, targetYear = new Date().getFullYear()) {
  const person = f => ({ year: Number(f.year), month: Number(f.month), day: Number(f.day),
    hour: f.hour ?? null, minute: 0, gender: f.gender, calendar: f.calendar || 'solar', is_leap: !!f.is_leap })
  let result, data
  if (serviceType === 'goonghap') {
    const formA = source?.formA || source?.form, formB = source?.formB
    if (!formA || !formB) throw new Error('Missing compatibility form')
    result = await api.calculateGoonghap({ person_a: person(formA), person_b: person(formB), target_year: targetYear })
    data = { type: 'goonghap', ...result, formA, formB, form: formA }
  } else if (serviceType === 'yukim') {
    const form = source?.form
    if (!form || !source?.question_type || !source?.question_items?.length) throw new Error('Missing question form')
    result = await api.calculateYukim({
      ...form, ...person(form),
      question_type: source.question_type, question_items: source.question_items, question_text: source.question_text,
    })
    data = { ...result, type: 'yukim', form, question_type: source.question_type,
      question_items: source.question_items, question_text: source.question_text }
  } else if (serviceType === 'year_full' || serviceType === 'life') {
    if (!source?.form) throw new Error('Missing fortune form')
    const form = source.form
    result = await api.calculateSaju({ ...form, ...person(form), service_type: serviceType, target_year: isAnnualService(serviceType) ? ANNUAL_FORTUNE_YEAR : targetYear })
    if (isAnnualService(serviceType)) verifyAnnualResult(result)
    data = { ...result, form: { ...form, service_type: serviceType } }
  } else throw new Error('Unknown paid service')
  if (!result?.success) throw new Error('Result not ready')
  return data
}
