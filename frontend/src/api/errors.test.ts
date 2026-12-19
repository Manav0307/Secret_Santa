import { describe, expect, it } from 'vitest'
import { ApiError, friendlyMessage, isApiError, toApiError } from './errors'
import { shouldRetry } from './queryClient'

describe('toApiError', () => {
  it('reads the backend error shape', () => {
    const e = toApiError(409, {
      error: { code: 'ACCOUNT_IN_USE', message: 'Cancel it first.', details: {} },
    })
    expect(e).toBeInstanceOf(ApiError)
    expect(e.status).toBe(409)
    expect(e.code).toBe('ACCOUNT_IN_USE')
    expect(e.message).toBe('Cancel it first.')
  })

  it.each([
    [401, { message: 'Unauthorized' }, 'UNAUTHENTICATED'],
    [403, { message: 'Forbidden' }, 'FORBIDDEN'],
    [404, { message: 'Not Found' }, 'NOT_FOUND'],
    [429, { message: 'Too Many Requests' }, 'RATE_LIMITED'],
    [503, null, 'INTERNAL'],
    [418, null, 'UNKNOWN'],
  ])('maps API Gateway status %i to %s', (status, body, code) => {
    expect(toApiError(status, body).code).toBe(code)
  })
})

describe('friendlyMessage', () => {
  it('prefers the backend message, which is written for users', () => {
    expect(friendlyMessage(new ApiError(409, 'ACCOUNT_IN_USE', 'You organize an exchange.'))).toBe(
      'You organize an exchange.',
    )
  })

  it('falls back per code when the message is empty', () => {
    expect(friendlyMessage(new ApiError(409, 'RESTRICTION_LIMIT', ''))).toMatch(/at most 3/)
    expect(friendlyMessage(new ApiError(410, 'INVITE_EXPIRED', ''))).toMatch(/no longer valid/)
  })

  it.each([
    ['NETWORK_ERROR', /Can't reach the server/],
    ['RATE_LIMITED', /Too many requests/],
    ['UNAUTHENTICATED', /session has ended/],
    ['VERSION_CONFLICT', /Someone else changed/],
    ['INTERNAL', /on our side/],
  ] as const)('%s has fixed text', (code, text) => {
    expect(friendlyMessage(new ApiError(0, code, 'raw server text'))).toMatch(text)
  })

  it('handles non-API errors', () => {
    expect(friendlyMessage(new Error('boom'))).toBe('Something went wrong. Please try again.')
  })
})

describe('ApiError helpers', () => {
  it('lists per-field validation messages', () => {
    const e = new ApiError(400, 'VALIDATION_ERROR', 'Invalid', [
      { field: 'name', message: 'Required' },
      'junk',
    ])
    expect(e.fieldErrors).toEqual([{ field: 'name', message: 'Required' }])
    expect(isApiError(e, 'VALIDATION_ERROR')).toBe(true)
    expect(isApiError(e, 'NOT_FOUND')).toBe(false)
  })
})

describe('shouldRetry', () => {
  it('never retries 4xx answers', () => {
    expect(shouldRetry(0, new ApiError(404, 'NOT_FOUND', ''))).toBe(false)
    expect(shouldRetry(0, new ApiError(409, 'INVALID_PHASE', ''))).toBe(false)
  })
  it('retries network and server errors twice', () => {
    expect(shouldRetry(0, new ApiError(0, 'NETWORK_ERROR', ''))).toBe(true)
    expect(shouldRetry(1, new ApiError(503, 'INTERNAL', ''))).toBe(true)
    expect(shouldRetry(2, new ApiError(503, 'INTERNAL', ''))).toBe(false)
  })
})
