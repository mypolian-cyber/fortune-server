import { useState, useEffect, useRef } from 'react'
import Home from './pages/Home'
import Goonghap from './pages/Goonghap'
import Yukim from './pages/Yukim'
import Result from './pages/Result'
import Privacy from './pages/Privacy'
import PaymentModal from './components/Payment'
import ContactModal from './components/Contact'
import { calculateSaju, calculateGoonghap, calculateYukim, confirmPayment } from './services/api'
import { fetchPaidResult } from './services/paidResult.mjs'
import { readRedirect, readPending, clearPending, cacheKeyFor, confirmationPayload, saveReceipt, readReceipt, removeReceipt } from './services/paymentFlow.mjs'

export default function App() {
  const [page, setPage] = useState('home')
  const [goonghapData, setGoonghapData] = useState(null)
  const [goonghapPreFill, setGoonghapPreFill] = useState(null)
  const [yukimPreFill, setYukimPreFill] = useState(null)
  const [privacyTab, setPrivacyTab] = useState('privacy')
  const [sajuData, setSajuData] = useState(null)
  const [showPayment, setShowPayment] = useState(false)
  const [pendingService, setPendingService] = useState(null)
  const [showContact, setShowContact] = useState(false)
  const [loadingResult, setLoadingResult] = useState(false)
  const [recovery, setRecovery] = useState(null)
  const [retryOrder, setRetryOrder] = useState(null)
  const recovering = useRef(false)
  const initialized = useRef(false)
  const starting = useRef(false)
  const TEST_MODE = import.meta.env.DEV && import.meta.env.VITE_TEST_MODE === 'true'

  // Never rely on a React state update after a redirect: pass the saved form explicitly.
  const loadPaidResult = async (serviceType, source) => {
    const data = await fetchPaidResult(serviceType, source, { calculateSaju, calculateGoonghap, calculateYukim })
    if (serviceType === 'goonghap') setGoonghapData(data)
    setSajuData(data)
    setPage('result')
  }

  const resumePayment = async (paymentId, entry, { auto = true, message = '' } = {}) => {
    if (!paymentId || recovering.current) return
    setShowPayment(false)
    setRetryOrder(null)
    setRecovery({ paymentId, entry, message: message || '기존 결제의 상태를 확인해 주세요.', stage: 'unknown' })
    setPage('payment-recovery')
    if (!auto) return
    recovering.current = true
    setLoadingResult(true)
    let paid = false
    try {
      const confirmed = await confirmPayment(confirmationPayload(paymentId, entry))
      if (!confirmed?.success || confirmed.order_id !== paymentId) throw new Error('Confirmation mismatch')
      paid = true
      if (!entry?.data || confirmed.service_type !== entry.serviceType) {
        setRecovery({ paymentId, entry: null, stage: 'paid-no-context',
          message: '결제는 확인됐지만 운세 입력정보를 복구하지 못했어. 이 주문번호로 고객센터에 문의해줘. 다시 결제하지 마세요.' })
        return
      }
      setPendingService(entry.serviceType)
      setSajuData(entry.data)
      await loadPaidResult(entry.serviceType, entry.data)
      // Delete the order context only after the result was actually loaded.
      try { clearPending(window.sessionStorage, paymentId) } catch {}
      if (entry.serviceType === 'year_full' || entry.serviceType === 'life') {
        try { await saveReceipt(window.localStorage, entry.serviceType, entry.cacheKey, paymentId) } catch {}
      }
      if (window.location.pathname === '/payment/redirect') window.history.replaceState({}, '', '/')
      setRecovery(null)
    } catch (e) {
      const detail = e?.response?.data?.detail
      const status = detail?.payment_status
      const retryable = !paid && detail?.code === 'NOT_PAID' && ['FAILED', 'READY', 'NOT_FOUND'].includes(status)
      const canDiscard = !paid && detail?.code === 'NOT_PAID' &&
        (['FAILED', 'CANCELLED'].includes(status) || (entry?.userCancelled && ['READY', 'NOT_FOUND'].includes(status)))
      if (canDiscard && entry && !entry.order) {
        try { await removeReceipt(window.localStorage, entry.serviceType, entry.cacheKey, paymentId) } catch {}
      }
      setRecovery({ paymentId, entry, stage: paid ? 'paid-result-failed' : (retryable ? 'not-paid' : 'unknown'), canDiscard,
        message: paid ? '결제는 완료됐지만 운세를 불러오지 못했어. 다시 결제하지 말고 아래에서 결과를 다시 확인해줘.'
          : retryable ? '현재 미결제로 확인됐어. 같은 주문의 결제창을 다시 열거나 상태를 확인할 수 있어.'
          : '결제 상태를 확인하지 못했어. 다시 결제하지 말고 기존 주문의 상태를 확인해줘.' })
    } finally {
      recovering.current = false
      setLoadingResult(false)
    }
  }

  useEffect(() => {
    // StrictMode invokes effects twice in development.
    if (initialized.current) return
    initialized.current = true
    const redirect = readRedirect(window.location)
    let active = null
    try { active = readPending(window.sessionStorage) } catch {}
    if (redirect) {
      const id = redirect.paymentId || active?.paymentId
      if (id) {
        const match = active?.paymentId === id ? { ...active, userCancelled: redirect.code === 'USER_CANCEL' } : null
        // A failed redirect is still checked against the PG; never accept the URL as proof.
        void resumePayment(id, match)
      } else {
        setPage('payment-recovery')
        setRecovery({ paymentId: null, entry: null, stage: 'unknown',
          message: '결제 주문번호를 확인할 수 없어. 결제되었다면 고객센터에 문의해줘.' })
      }
    } else if (active) {
      void resumePayment(active.paymentId, active, { auto: false })
    }
  }, [])

  const devLoad = async (type, data) => {
    setLoadingResult(true)
    try { await loadPaidResult(type, data) }
    catch { alert('운세를 불러오지 못했어. 잠시 후 다시 시도해줘.') }
    finally { setLoadingResult(false) }
  }

  const beginPayment = async (type, data) => {
    if (loadingResult || recovering.current || starting.current) return
    starting.current = true
    try {
    let active = null
    try { active = readPending(window.sessionStorage) } catch {}
    if (active) {
      void resumePayment(active.paymentId, active, { auto: false })
      return
    }
    setSajuData(data)
    setPendingService(type)
    if (TEST_MODE) { await devLoad(type, data); return }
    const key = cacheKeyFor(type, data)
    let receipt = null
    try { receipt = await readReceipt(window.localStorage, type, key) } catch {}
    if (receipt) {
      // A prior same-day purchase must be reverified by the server.
      // Preserve context when generating the result again.
      const entry = { paymentId: receipt, serviceType: type, cacheKey: key, data, order: null }
      void resumePayment(receipt, entry)
      return
    }
    setRetryOrder(null)
    setShowPayment(true)
    } finally { starting.current = false }
  }

  const goResult = (data) => {
    const type = data.form?.service_type
    if (type === 'year') { setSajuData(data); setPage('result') }
    else void beginPayment(type, data)
  }
  const goYukim = (formData = null) => { setPage('yukim'); setYukimPreFill(formData) }
  const goGoonghap = (formData = null) => { setPage('goonghap'); setGoonghapPreFill(formData) }
  const handleGoonghapResult = data => {
    setGoonghapData(data)
    void beginPayment('goonghap', { ...data, form: data.formA })
  }
  const handleUpgrade = type => { void beginPayment(type, sajuData) }
  const goHome = () => {
    setPage('home')
    setSajuData(null)
    setShowPayment(false)
    setPendingService(null)
    setYukimPreFill(null)
  }

  const retrySameOrder = () => {
    if (!recovery?.entry?.order || recovery.stage !== 'not-paid') return
    setPendingService(recovery.entry.serviceType)
    setSajuData(recovery.entry.data)
    setRetryOrder(recovery.entry.order)
    setShowPayment(true)
  }

  return (
    <div className="min-h-screen">
      {page === 'home' && <Home onResult={goResult} onGoonghap={goGoonghap} onYukim={goYukim} onGoPrivacy={(tab) => { setPrivacyTab(tab || 'privacy'); setPage('privacy') }} onGoContact={() => setShowContact(true)} />}
      {page === 'privacy' && <Privacy onBack={() => setPage('home')} initialTab={privacyTab} />}
      {page === 'yukim' && <Yukim onResult={data => { void beginPayment('yukim', data) }} onBack={goHome} preFill={yukimPreFill} />}
      {page === 'goonghap' && <Goonghap onResult={handleGoonghapResult} onBack={goHome} preFill={goonghapPreFill} />}
      {page === 'result' && <Result data={sajuData} goonghapData={goonghapData} onBack={goHome} onGoonghap={goGoonghap} onUpgrade={handleUpgrade}
        loadingNext={loadingResult}
        onServiceChange={type => {
          if (type === 'goonghap') goGoonghap(sajuData?.form || sajuData?.formA)
          else if (type === 'yukim') goYukim(sajuData?.form || sajuData?.formA)
          else handleUpgrade(type)
        }} />}
      {page === 'payment-recovery' && recovery && (
        <main style={{ minHeight: '100vh', maxWidth: 480, margin: '0 auto', padding: '36px 22px', color: '#fff', background: '#170b2e' }}>
          <h2 style={{ fontSize: 23, fontWeight: 700, marginBottom: 18 }}>결제 및 운세 확인</h2>
          <p role="status" style={{ lineHeight: 1.7 }}>{loadingResult ? '결제 내역과 운세를 확인 중이야. 잠시만 기다려줘.' : recovery.message}</p>
          {recovery.paymentId && <p style={{ fontSize: 13, marginTop: 14, overflowWrap: 'anywhere' }}>주문번호: {recovery.paymentId}</p>}
          <div style={{ display: 'grid', gap: 12, marginTop: 24 }}>
            {recovery.paymentId && <button type="button" disabled={loadingResult} onClick={() => resumePayment(recovery.paymentId, recovery.entry)}
              style={{ padding: 14, borderRadius: 12, background: '#7c3aed', fontWeight: 700 }}>{loadingResult ? '확인 중…' : '기존 결제 및 결과 다시 확인'}</button>}
            {recovery.stage === 'not-paid' && recovery.entry?.order && <button type="button" disabled={loadingResult} onClick={retrySameOrder}
              style={{ padding: 14, borderRadius: 12, background: '#49316a' }}>같은 주문으로 결제창 다시 열기</button>}
            <button type="button" disabled={loadingResult} onClick={() => setShowContact(true)} style={{ border: '1px solid #a78bfa', padding: 12, borderRadius: 12 }}>고객센터 문의</button>
            <button type="button" disabled={loadingResult} onClick={() => {
              window.history.replaceState({}, '', '/')
              goHome()
            }} style={{ padding: 10, color: '#d8b4fe' }}>나중에 확인하기</button>
            {recovery.canDiscard && recovery.entry && <button type="button" disabled={loadingResult} onClick={() => {
              // Return to the original input only after an explicit server-confirmed failed / uncharged state.
              clearPending(window.sessionStorage, recovery.paymentId)
              setRecovery(null)
              window.history.replaceState({}, '', '/')
              goHome()
            }} style={{ padding: 10, color: '#d8b4fe' }}>미결제 주문 닫기</button>}
          </div>
        </main>
      )}
      {showContact && <ContactModal onClose={() => setShowContact(false)} />}
      {showPayment && pendingService && <PaymentModal
        serviceType={pendingService} context={sajuData}
        cacheKey={retryOrder && recovery?.entry ? recovery.entry.cacheKey : cacheKeyFor(pendingService, sajuData)}
        existingOrder={retryOrder}
        onConfirm={(entry, auto, message) => { void resumePayment(entry.paymentId, entry, { auto, message }) }}
        onClose={() => { setShowPayment(false); setRetryOrder(null); if (page !== 'result' && page !== 'payment-recovery') goHome() }}
      />}
      {page === 'home' && recovery && <button onClick={() => setPage('payment-recovery')}
        style={{ position: 'fixed', bottom: 14, left: 14, right: 14, zIndex: 50, padding: 12, color: '#fff', background: '#55328c', borderRadius: 12 }}>이전 결제 확인하기</button>}
    </div>
  )
}
