// Order-scoped, same-tab recovery; do not store card details or question content on the server.
export const PENDING_KEY = 'huamo:payment:pending:v2'
const SERVICES = new Set(['year_full', 'life', 'goonghap', 'yukim'])
const VALID_ID = /^[A-Za-z0-9_-]{1,100}$/

export function readRedirect(location) {
  if (location.pathname !== '/payment/redirect') return null
  const params = new URLSearchParams(location.search)
  const paymentId = params.get('paymentId') || params.get('payment_id')
  return { paymentId: VALID_ID.test(paymentId || '') ? paymentId : null,
    code: params.get('code') || null }
}

function validContext(serviceType, data) {
  if (!SERVICES.has(serviceType) || !data || typeof data !== 'object') return false
  const validForm = f => !!(f?.year && f?.month && f?.day && f?.gender)
  if (serviceType === 'goonghap') return validForm(data.formA || data.form) && validForm(data.formB)
  if (serviceType === 'yukim') return validForm(data.form) && !!data.question_type &&
    Array.isArray(data.question_items) && data.question_items.length > 0
  return validForm(data.form)
}

export function cacheKeyFor(serviceType, data) {
  const key = form => [form?.year, form?.month, form?.day, form?.hour ?? 'null',
    form?.gender, form?.calendar || 'solar', form?.is_leap ? 1 : 0].join('_')
  if (serviceType === 'goonghap') return key(data?.formA || data?.form) + '__' + key(data?.formB)
  return key(data?.form)
}

export function savePending(storage, order, serviceType, data, cacheKey) {
  if (!VALID_ID.test(order?.merchant_uid || '') || !validContext(serviceType, data))
    throw new Error('Invalid payment context')
  const input = serviceType === 'goonghap'
    ? { type: 'goonghap', formA: data.formA || data.form, formB: data.formB, form: data.formA || data.form }
    : serviceType === 'yukim'
      ? { type: 'yukim', form: data.form, question_type: data.question_type, question_items: data.question_items, question_text: data.question_text }
      : { form: data.form }
  const entry = { paymentId: order.merchant_uid, serviceType, cacheKey, order, data: input }
  storage.setItem(PENDING_KEY, JSON.stringify(entry))
  // Do not allow a payment if browser persistence is unavailable.
  if (readPending(storage, entry.paymentId)?.paymentId !== entry.paymentId)
    throw new Error('Payment context could not be saved')
  return entry
}

export function readPending(storage, paymentId = null) {
  try {
    const entry = JSON.parse(storage.getItem(PENDING_KEY) || 'null')
    if (!entry || !VALID_ID.test(entry.paymentId || '') ||
        (paymentId && entry.paymentId !== paymentId) ||
        entry.order?.merchant_uid !== entry.paymentId ||
        !validContext(entry.serviceType, entry.data)) return null
    return entry
  } catch { return null }
}

export function clearPending(storage, paymentId) {
  // A stale redirect must never erase another active order.
  if (readPending(storage, paymentId)?.paymentId === paymentId)
    storage.removeItem(PENDING_KEY)
}

function koreaDay(date) {
  return new Date(date.getTime() + 9 * 60 * 60 * 1000).toISOString().slice(0, 10)
}

async function receiptKey(serviceType, cacheKey, now = new Date()) {
  if (!['year_full', 'life'].includes(serviceType) || !globalThis.crypto?.subtle) return null
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(serviceType + ':' + cacheKey))
  return 'huamo:receipt:' + koreaDay(now) + ':' + Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, '0')).join('')
}

export async function saveReceipt(storage, serviceType, cacheKey, paymentId, now = new Date()) {
  try {
    const key = await receiptKey(serviceType, cacheKey, now)
    if (!key || !VALID_ID.test(paymentId)) return
    // Expire earlier-day receipt references without storing raw birth information.
    const prefix = 'huamo:receipt:'
    const today = prefix + koreaDay(now) + ':'
    for (let i = storage.length - 1; i >= 0; i--) {
      const name = storage.key(i)
      if (name?.startsWith(prefix) && !name.startsWith(today)) storage.removeItem(name)
    }
    storage.setItem(key, paymentId)
  } catch { /* the paid result still works if optional receipt persistence is unavailable */ }
}

export async function readReceipt(storage, serviceType, cacheKey, now = new Date()) {
  try {
    const key = await receiptKey(serviceType, cacheKey, now)
    const id = key && storage.getItem(key)
    return VALID_ID.test(id || '') ? id : null
  } catch { return null }
}

export function confirmationPayload(paymentId, entry) {
  return entry ? { payment_id: paymentId, service_type: entry.serviceType, cache_key: entry.cacheKey }
    : { payment_id: paymentId }
}

export async function removeReceipt(storage, serviceType, cacheKey, paymentId, now = new Date()) {
  try {
    const key = await receiptKey(serviceType, cacheKey, now)
    if (key && storage.getItem(key) === paymentId) storage.removeItem(key)
  } catch {}
}
