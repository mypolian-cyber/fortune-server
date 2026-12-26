import { useEffect, useState } from 'react'
import { getPrice } from './api'

const SERVICES = ['year_full', 'life', 'goonghap', 'yukim']

export default function usePaymentPrices() {
  const [prices, setPrices] = useState({})
  useEffect(() => {
    let active = true
    Promise.allSettled(SERVICES.map(async type => [type, await getPrice(type)]))
      .then(results => {
        if (!active) return
        const next = {}
        for (const result of results) {
          if (result.status === 'fulfilled') {
            const [type, price] = result.value
            if (Number.isInteger(price.amount) && price.amount > 0) next[type] = price.amount
          }
        }
        setPrices(next)
      })
    return () => { active = false }
  }, [])
  return type => type === 'year' ? '무료' : prices[type] ? prices[type].toLocaleString('ko-KR') + '원' : '결제 시 확인'
}
