import { describe, expect, it } from 'vitest'
import {
  formatBudget,
  formatDate,
  formatDateTime,
  formatHours,
  formatMoney,
  formatRelative,
  formatSpan,
  zoneOffset,
} from './format'

describe('currency formatting', () => {
  it.each([
    [{ min: 500, max: 1000, currency: 'INR' }, '₹500–₹1,000'],
    [{ min: 25, max: 40, currency: 'USD' }, '$25–$40 USD'],
    [{ min: 15, max: 25, currency: 'GBP' }, '£15–£25 GBP'],
    [{ min: 20, max: 35, currency: 'EUR' }, '€20–€35 EUR'],
    [{ min: 30, max: 50, currency: 'AUD' }, 'A$30–A$50 AUD'],
    [{ min: 10.5, max: 20, currency: 'USD' }, '$10.50–$20 USD'],
    [{ min: 500, max: 500, currency: 'INR' }, '₹500'],
    [{ min: null, max: 1000, currency: 'INR' }, 'Up to ₹1,000'],
    [{ min: 200, max: null, currency: 'USD' }, 'From $200 USD'],
    [{ min: null, max: null, currency: 'INR' }, 'No budget set'],
  ])('%j -> %s', (budget, text) => {
    expect(formatBudget(budget)).toBe(text)
  })

  it('uses the invite page separator', () => {
    expect(formatBudget({ min: 500, max: 1000, currency: 'INR' }, ' – ')).toBe('₹500 – ₹1,000')
  })

  it('survives an unknown currency code', () => {
    expect(formatMoney(5, 'XXXX')).toBe('5 XXXX')
  })
})

describe('dates in a timezone', () => {
  const at = '2026-12-24T07:51:00Z'

  it('shows India time with IST', () => {
    expect(formatDateTime(at, 'Asia/Kolkata')).toBe('24 Dec, 1:21 PM IST')
  })

  it('shows Los Angeles time with PST', () => {
    expect(formatDateTime(at, 'America/Los_Angeles')).toBe('23 Dec, 11:51 PM PST')
  })

  it('adds the year on request and falls back to UTC for a bad zone', () => {
    expect(formatDateTime(at, 'Asia/Kolkata', { year: true })).toBe('24 Dec 2026, 1:21 PM IST')
    expect(formatDateTime(at, 'Not/AZone')).toBe('24 Dec, 7:51 AM UTC')
  })

  it('formats plain dates and offsets', () => {
    expect(formatDate('2025-12-24T10:00:00Z', 'Asia/Kolkata')).toBe('24 Dec 2025')
    expect(zoneOffset(new Date(at), 'Asia/Kolkata')).toBe('UTC+05:30')
    expect(zoneOffset(new Date(at), 'UTC')).toBe('UTC+00:00')
  })
})

describe('relative times and durations', () => {
  const now = new Date('2026-12-19T12:00:00Z')

  it.each([
    ['2026-12-19T11:42:00Z', '18m ago'],
    ['2026-12-19T10:00:00Z', '2h ago'],
    ['2026-12-18T09:00:00Z', '1d ago'],
    ['2026-12-19T16:12:00Z', 'in 4h 12m'],
    ['2026-12-19T12:00:20Z', 'just now'],
  ])('%s -> %s', (when, text) => {
    expect(formatRelative(when, now)).toBe(text)
  })

  it.each([
    [30_000, 'less than a minute'],
    [12 * 60_000, '12m'],
    [4 * 3_600_000, '4h'],
    [(3 * 24 + 4) * 3_600_000, '3d 4h'],
  ])('span %i -> %s', (ms, text) => {
    expect(formatSpan(ms)).toBe(text)
  })

  it.each([
    [2 / 60, '2 min'],
    [24, '24h'],
    [72, '72h'],
    [120, '5 days'],
    [720, '30 days'],
    [1.5, '1.5h'],
  ])('hours %d -> %s', (h, text) => {
    expect(formatHours(h)).toBe(text)
  })
})
