import { useState, useEffect, useRef } from 'react'
import { getPrice, preparePayment } from '../services/api'
import { savePending } from '../services/paymentFlow.mjs'

const CHANNEL_KEY_CARD = import.meta.env.VITE_PORTONE_CHANNEL_KEY_CARD || ''

function loadPortOne() {
  return new Promise((resolve, reject) => {
    if (window.PortOne) return resolve(window.PortOne)
    const script = document.createElement('script')
    script.src = 'https://cdn.portone.io/v2/browser-sdk.js'
    script.onload = () => resolve(window.PortOne)
    script.onerror = reject
    document.head.appendChild(script)
  })
}

export default function PaymentModal({ serviceType, cacheKey, context, existingOrder = null, onConfirm, onClose }) {
  const [priceInfo, setPriceInfo] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const inFlight = useRef(false)

  useEffect(() => {
    let active = true
    if (existingOrder) {
      setPriceInfo({ service_name: existingOrder.order_name, amount: existingOrder.amount })
      return
    }
    getPrice(serviceType).then(data => { if (active) setPriceInfo(data) }).catch(() => {
      if (active) setError('가격 정보를 불러오지 못했어. 잠시 후 다시 시도해줘.')
    })
    return () => { active = false }
  }, [serviceType, existingOrder])

  const handlePay = async () => {
    if (inFlight.current || !priceInfo) return
    inFlight.current = true
    setLoading(true)
    setError('')
    let entry = null
    try {
      if (!CHANNEL_KEY_CARD) throw new Error('결제 채널 설정을 확인 중입니다.')
      const order = existingOrder || await preparePayment({ service_type: serviceType, cache_key: cacheKey })
      if (!order.store_id || !order.merchant_uid) throw new Error('결제 상점 설정을 확인 중입니다.')
      if (order.amount !== priceInfo.amount) {
        setPriceInfo({ service_name: order.order_name, amount: order.amount })
        setError('가격이 변경됐어. 새 결제 금액을 확인해줘.')
        return
      }
      const PortOne = await loadPortOne()
      // Store the complete context before calling the PG, for all four services
      // and result-page upgrades. Abort before checkout if persistence fails.
      entry = savePending(window.sessionStorage, order, serviceType, context, cacheKey)
      const response = await PortOne.requestPayment({
        storeId: order.store_id,
        channelKey: CHANNEL_KEY_CARD,
        paymentId: order.merchant_uid,
        orderName: order.order_name,
        totalAmount: order.amount,
        currency: 'CURRENCY_KRW',
        customer: { fullName: '고객', phoneNumber: '010-0000-0000', email: 'customer@huamo.com' },
        payMethod: 'CARD',
        redirectUrl: window.location.origin + '/payment/redirect',
      })
      // The mobile SDK may redirect instead of returning a value.
      // On any ambiguous response, query the *same* order; never make a new charge.
      if (response?.code === 'USER_CANCEL') {
        // Even cancellation is checked against the same order before retrying.
        onConfirm({ ...entry, userCancelled: true }, true, '결제창을 닫았습니다. 같은 주문의 상태를 확인해 주세요.')
      } else {
        onConfirm(entry, true, response?.code ? (response.message || '결제 상태를 확인합니다.') : '')
      }
    } catch (e) {
      if (entry) {
        onConfirm(entry, false, '결제 응답을 확인하지 못했습니다. 다시 결제하지 말고 기존 주문을 확인해 주세요.')
      } else {
        setError('결제 준비에 실패했어. 결제는 요청하지 않았어. 다시 시도해줘.')
      }
    } finally {
      inFlight.current = false
      setLoading(false)
    }
  }

  const SERVICE_EMOJI = {
    year_full: '📊',
    life:      '🌙',
    goonghap:  '💫',
    yukim:     '🔮',
  }

  return (
    <div style={{
      position: 'fixed', inset: 0,
      background: 'rgba(0,0,0,0.7)',
      display: 'flex', alignItems: 'flex-end',
      justifyContent: 'center', zIndex: 1000,
      backdropFilter: 'blur(4px)',
    }}
      onClick={e => !loading && e.target === e.currentTarget && onClose()}
    >
      <div style={{
        width: '100%', maxWidth: '420px',
        background: 'linear-gradient(160deg, #1a0a2e, #16213e)',
        borderRadius: '24px 24px 0 0',
        padding: '24px 20px 40px',
        border: '1px solid rgba(255,255,255,0.1)',
      }}>
        <div style={{
          width: '40px', height: '4px',
          background: 'rgba(255,255,255,0.2)',
          borderRadius: '99px', margin: '0 auto 20px',
        }} />

        <div style={{ textAlign: 'center', marginBottom: '20px' }}>
          <img src="/huamo2.png" alt="후아모"
            style={{ width: '60px', height: '60px', objectFit: 'contain' }} />
        </div>

        {priceInfo ? (
          <>
            <div style={{ textAlign: 'center', marginBottom: '24px' }}>
              <div style={{ fontSize: '24px', marginBottom: '8px' }}>
                {SERVICE_EMOJI[serviceType]}
              </div>
              <div style={{ color: '#fff', fontSize: '18px', fontWeight: '700',
                marginBottom: '4px' }}>
                {priceInfo.service_name}
              </div>
              <div style={{ color: 'rgba(255,255,255,0.4)', fontSize: '12px' }}>
                후아모가 자세히 읽어줄게 🤍
              </div>
            </div>

            <div style={{
              background: 'rgba(255,255,255,0.05)',
              borderRadius: '16px', padding: '16px',
              marginBottom: '20px',
              border: '1px solid rgba(255,255,255,0.08)',
            }}>
              <div style={{
                display: 'flex', justifyContent: 'space-between',
              }}>
                <span style={{ color: '#fff', fontSize: '15px', fontWeight: '700' }}>
                  결제 금액
                </span>
                <span style={{
                  fontSize: '20px', fontWeight: '800',
                  background: 'linear-gradient(135deg, #a78bfa, #ec4899)',
                  WebkitBackgroundClip: 'text',
                  WebkitTextFillColor: 'transparent',
                }}>
                  {priceInfo.amount.toLocaleString()}원
                </span>
              </div>
            </div>

            {error && (
              <div style={{ color: '#f87171', fontSize: '12px',
                textAlign: 'center', marginBottom: '12px' }}>
                {error}
              </div>
            )}

            <button onClick={handlePay} disabled={loading} style={{
              width: '100%', padding: '16px',
              borderRadius: '14px', border: 'none', cursor: 'pointer',
              background: loading
                ? 'rgba(167,139,250,0.3)'
                : 'linear-gradient(135deg, #a78bfa, #ec4899)',
              color: '#fff', fontSize: '16px', fontWeight: '700',
              boxShadow: loading ? 'none' : '0 4px 20px rgba(167,139,250,0.4)',
              marginBottom: '12px',
            }}>
              {loading ? '결제 중...' : `${priceInfo.amount.toLocaleString()}원 결제하기`}
            </button>

            <button onClick={onClose} disabled={loading} style={{
              width: '100%', padding: '12px',
              borderRadius: '14px', border: 'none', cursor: 'pointer',
              background: 'transparent',
              color: 'rgba(255,255,255,0.3)', fontSize: '13px',
            }}>
              다음에 할게
            </button>
          </>
        ) : (
          <div style={{ textAlign: 'center', color: 'rgba(255,255,255,0.4)',
            padding: '40px 0' }}>
            {error || '불러오는 중...'}
            {error && <button onClick={onClose} style={{ marginTop: 12, color: '#a78bfa' }}>닫기</button>}
          </div>
        )}
      </div>
    </div>
  )
}
