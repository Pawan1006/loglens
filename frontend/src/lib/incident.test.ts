import { describe, expect, it } from 'vitest'
import { barPercent, shortTitle } from './incident'

describe('shortTitle', () => {
  it('drops the time range in brackets at the end', () => {
    const title = 'Anomalies in api-gateway, orders-api (2026-03-01 10:05 to 2026-03-01 10:07 UTC)'
    expect(shortTitle(title)).toBe('Anomalies in api-gateway, orders-api')
  })

  it('keeps a title that has no time range', () => {
    expect(shortTitle('Anomalies in orders-api')).toBe('Anomalies in orders-api')
  })

  it('keeps brackets that are not a time range', () => {
    expect(shortTitle('Errors in cache (primary)')).toBe('Errors in cache (primary)')
  })
})

describe('barPercent', () => {
  it('turns a score from 0 to 1 into a whole percent', () => {
    expect(barPercent(0.88)).toBe(88)
    expect(barPercent(0)).toBe(0)
  })

  it('stays between 0 and 100 and survives bad numbers', () => {
    expect(barPercent(1.4)).toBe(100)
    expect(barPercent(-0.2)).toBe(0)
    expect(barPercent(Number.NaN)).toBe(0)
  })
})