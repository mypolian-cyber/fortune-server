// Public annual product stays on 2027 even before New Year's Day.
export const ANNUAL_FORTUNE_YEAR = 2027
export const ANNUAL_LABEL = `${ANNUAL_FORTUNE_YEAR}년 운세`
export const ANNUAL_FULL_LABEL = `${ANNUAL_LABEL} FULL`
export const isAnnualService = type => type === 'year' || type === 'year_full'
export function verifyAnnualResult(result) {
  if (!result?.success || result.target_year !== ANNUAL_FORTUNE_YEAR)
    throw new Error('2027년 운세 서버 응답을 확인하지 못했습니다.')
  return result
}
