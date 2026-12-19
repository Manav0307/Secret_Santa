import { fetchAuthSession } from 'aws-amplify/auth'
import { config } from '../config'
import { ApiError, toApiError } from './errors'

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

export interface RequestOptions {
  method?: HttpMethod
  body?: unknown
  /** Exchange version for PATCH (sent as `If-Match: "<version>"`). */
  ifMatch?: number | string
  /** Defaults to a fresh UUID on POST; pass the same key to retry safely, or `false` to omit. */
  idempotencyKey?: string | false
  signal?: AbortSignal
  /** Set false for the one public route (`GET /health`). */
  auth?: boolean
}

type TokenProvider = () => Promise<string | null>

async function amplifyIdToken(): Promise<string | null> {
  try {
    const session = await fetchAuthSession()
    return session.tokens?.idToken?.toString() ?? null
  } catch {
    return null
  }
}

let tokenProvider: TokenProvider = amplifyIdToken
let onUnauthenticated: () => void = () => {}

/** Tests swap the token source; the app uses the Amplify session. */
export function setTokenProvider(provider: TokenProvider | null): void {
  tokenProvider = provider ?? amplifyIdToken
}

/** Called once when a request finds the session gone (the auth provider signs the user out). */
export function setUnauthenticatedHandler(handler: () => void): void {
  onUnauthenticated = handler
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID()
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

/** Calls the Secret Santa API and returns the parsed JSON, or throws an ApiError. */
export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { Accept: 'application/json' }

  if (options.auth !== false) {
    const token = await tokenProvider()
    if (!token) {
      onUnauthenticated()
      throw new ApiError(401, 'UNAUTHENTICATED', '')
    }
    headers.Authorization = `Bearer ${token}`
  }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (method === 'POST' && options.idempotencyKey !== false) {
    headers['Idempotency-Key'] = options.idempotencyKey || newIdempotencyKey()
  }
  if (options.ifMatch !== undefined) headers['If-Match'] = `"${options.ifMatch}"`

  let response: Response
  try {
    response = await fetch(`${config.apiUrl}${path.startsWith('/') ? path : `/${path}`}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: 'omit',
      referrerPolicy: 'strict-origin-when-cross-origin',
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'NETWORK_ERROR', '')
  }

  const body = await readBody(response)
  if (!response.ok) {
    const error = toApiError(response.status, body)
    if (error.code === 'UNAUTHENTICATED') onUnauthenticated()
    throw error
  }
  return body as T
}
