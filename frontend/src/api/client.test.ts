import { http, HttpResponse } from 'msw'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { API, server } from '../test/server'
import { api, setTokenProvider, setUnauthenticatedHandler } from './client'
import { ApiError } from './errors'

let seen: Request[] = []

beforeEach(() => {
  seen = []
  setTokenProvider(async () => 'id-token-123')
  server.events.on('request:start', ({ request }) => {
    seen.push(request.clone())
  })
})

afterEach(() => {
  server.events.removeAllListeners()
  setUnauthenticatedHandler(() => {})
})

describe('api()', () => {
  it('sends the ID token and parses JSON', async () => {
    server.use(http.get(`${API}/me`, () => HttpResponse.json({ displayName: 'Manav' })))
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    await expect(api('/me')).resolves.toEqual({ displayName: 'Manav' })
    expect(seen[0].headers.get('authorization')).toBe('Bearer id-token-123')
    expect(seen[0].headers.get('idempotency-key')).toBeNull()
    // No cookies are ever sent to the API (the JWT travels in the header only).
    expect(fetchSpy.mock.calls[0][1]).toMatchObject({ credentials: 'omit' })
  })

  it('adds a fresh Idempotency-Key to every POST', async () => {
    server.use(http.post(`${API}/exchanges`, () => HttpResponse.json({ id: 'x' }, { status: 201 })))
    await api('/exchanges', { method: 'POST', body: { name: 'A' } })
    await api('/exchanges', { method: 'POST', body: { name: 'B' } })
    const [a, b] = seen.map((r) => r.headers.get('idempotency-key'))
    expect(a).toMatch(/^[0-9a-f-]{36}$/)
    expect(b).toMatch(/^[0-9a-f-]{36}$/)
    expect(a).not.toBe(b)
    expect(seen[0].headers.get('content-type')).toBe('application/json')
    await expect(seen[0].json()).resolves.toEqual({ name: 'A' })
  })

  it('reuses a given Idempotency-Key and can omit it', async () => {
    server.use(http.post(`${API}/x`, () => HttpResponse.json({})))
    await api('/x', { method: 'POST', idempotencyKey: 'retry-key-1234' })
    await api('/x', { method: 'POST', idempotencyKey: false })
    expect(seen[0].headers.get('idempotency-key')).toBe('retry-key-1234')
    expect(seen[1].headers.get('idempotency-key')).toBeNull()
  })

  it('sends If-Match as a quoted version on PATCH', async () => {
    server.use(http.patch(`${API}/exchanges/e1`, () => HttpResponse.json({ version: 8 })))
    await api('/exchanges/e1', { method: 'PATCH', body: { name: 'New' }, ifMatch: 7 })
    expect(seen[0].headers.get('if-match')).toBe('"7"')
    expect(seen[0].headers.get('idempotency-key')).toBeNull()
  })

  it('returns null for an empty body', async () => {
    server.use(http.delete(`${API}/thing`, () => new HttpResponse(null, { status: 204 })))
    await expect(api('/thing', { method: 'DELETE' })).resolves.toBeNull()
  })

  it('throws an ApiError with the backend code and message', async () => {
    server.use(
      http.post(`${API}/exchanges/e1/finalize`, () =>
        HttpResponse.json(
          { error: { code: 'INVALID_PHASE', message: 'Not ready to finalize.', details: {} } },
          { status: 409 },
        ),
      ),
    )
    const error = await api('/exchanges/e1/finalize', { method: 'POST' }).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 409, code: 'INVALID_PHASE', message: 'Not ready to finalize.' })
  })

  it('reports a 401 to the sign-out handler', async () => {
    const handler = vi.fn()
    setUnauthenticatedHandler(handler)
    server.use(http.get(`${API}/me`, () => HttpResponse.json({ message: 'Unauthorized' }, { status: 401 })))
    await expect(api('/me')).rejects.toMatchObject({ code: 'UNAUTHENTICATED' })
    expect(handler).toHaveBeenCalledTimes(1)
  })

  it('does not call the API at all without a session', async () => {
    const handler = vi.fn()
    setUnauthenticatedHandler(handler)
    setTokenProvider(async () => null)
    await expect(api('/me')).rejects.toMatchObject({ status: 401, code: 'UNAUTHENTICATED' })
    expect(seen).toHaveLength(0)
    expect(handler).toHaveBeenCalledTimes(1)
  })

  it('skips the token for public routes', async () => {
    setTokenProvider(async () => null)
    server.use(http.get(`${API}/health`, () => HttpResponse.json({ status: 'ok' })))
    await expect(api('/health', { auth: false })).resolves.toEqual({ status: 'ok' })
    expect(seen[0].headers.get('authorization')).toBeNull()
  })

  it('turns a network failure into NETWORK_ERROR', async () => {
    server.use(http.get(`${API}/me`, () => HttpResponse.error()))
    await expect(api('/me')).rejects.toMatchObject({ status: 0, code: 'NETWORK_ERROR' })
  })
})
