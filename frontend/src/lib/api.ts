/**
 * API client utilities.
 *
 * Single source of truth for the backend origin and for attaching the bearer token.
 *
 * Token handling:
 * - The access token lives in memory only. A page reload loses it, and the first request
 *   silently refreshes it from the HttpOnly cookie.
 * - The refresh token is an HttpOnly cookie, so page scripts cannot read it.
 * - On a 401 the client refreshes once and retries the request. If the refresh fails, the
 *   user goes to /login.
 */

export const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? 'http://localhost:8001'
).replace(/\/$/, '')

export interface ApiError {
  error_code?: string
  message?: string
  request_id?: string
  detail?: string
}

export interface HealthDependency {
  name: string
  status: 'ok' | 'degraded' | 'unavailable'
  latency_ms?: number
  detail?: string
}

export interface HealthResponse {
  status: 'ok' | 'degraded' | 'unavailable'
  version: string
  environment: string
  timestamp: string
  uptime_seconds: number
  dependencies: HealthDependency[]
}

let accessToken: string | null = null
let refreshInFlight: Promise<boolean> | null = null

/** Read the in-memory access token. */
export function getToken(): string | null {
  return accessToken
}

export function setToken(token: string | null): void {
  accessToken = token
}

export function clearToken(): void {
  accessToken = null
}

/** Headers for any authenticated call. */
export function authHeaders(extra?: HeadersInit): HeadersInit {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(extra as Record<string, string> | undefined),
  }
  if (accessToken) headers['Authorization'] = `Bearer ${accessToken}`
  return headers
}

async function parseError(response: Response): Promise<ApiError> {
  try {
    const body = await response.json()
    return {
      error_code: body.error_code ?? body.detail ?? `HTTP_${response.status}`,
      message: body.message ?? body.detail ?? `HTTP ${response.status}`,
      request_id: body.request_id ?? response.headers.get('X-Request-ID') ?? 'unknown',
    }
  } catch {
    return {
      error_code: `HTTP_${response.status}`,
      message: `HTTP ${response.status}`,
      request_id: response.headers.get('X-Request-ID') ?? 'unknown',
    }
  }
}

/**
 * Exchange the HttpOnly refresh cookie for a new access token.
 *
 * Concurrent callers share one request, so a page with several panels does not fire a
 * refresh per panel.
 */
export function refreshSession(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight

  refreshInFlight = (async () => {
    try {
      const response = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
      })
      if (!response.ok) return false
      const data = (await response.json()) as { access_token: string }
      accessToken = data.access_token
      return true
    } catch {
      return false
    } finally {
      refreshInFlight = null
    }
  })()

  return refreshInFlight
}

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  if (!accessToken) await refreshSession()

  const send = () =>
    fetch(`${API_BASE}${path}`, {
      ...options,
      credentials: 'include',
      headers: authHeaders(options.headers),
    })

  let response = await send()

  if (response.status === 401) {
    const renewed = await refreshSession()
    if (renewed) response = await send()
  }

  if (!response.ok) {
    const error = await parseError(response)
    if (
      response.status === 401 &&
      typeof window !== 'undefined' &&
      !window.location.pathname.startsWith('/login')
    ) {
      window.location.href = '/login'
    }
    throw error
  }
  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

export const api = {
  health: {
    get: () => apiFetch<HealthResponse>('/api/v1/health'),
  },
  auth: {
    login: async (email: string, password: string) => {
      const form = new URLSearchParams()
      form.append('username', email)
      form.append('password', password)
      const response = await fetch(`${API_BASE}/api/v1/auth/login`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: form,
      })
      if (!response.ok) throw await parseError(response)
      const data = (await response.json()) as { access_token: string; token_type: string }
      accessToken = data.access_token
      return data
    },
    logout: async () => {
      await fetch(`${API_BASE}/api/v1/auth/logout`, {
        method: 'POST',
        credentials: 'include',
      })
      accessToken = null
    },
  },
  incidents: {
    list: () => apiFetch<Record<string, unknown>[]>('/api/v1/incidents'),
    action: (id: string, action: 'APPROVE' | 'REJECT' | 'ESCALATE' | 'RESOLVE', notes?: string) =>
      apiFetch(`/api/v1/incidents/${id}/action`, {
        method: 'POST',
        body: JSON.stringify({ action, resolution_notes: notes }),
      }),
  },
  devices: {
    list: () => apiFetch<Record<string, unknown>[]>('/api/v1/network/devices'),
  },
  rag: {
    query: (query: string, topK = 3) =>
      apiFetch<{ answer: string; citations: string[]; fallback_active: boolean }>(
        '/api/v1/rag/query',
        { method: 'POST', body: JSON.stringify({ query, top_k: topK }) }
      ),
  },
}
