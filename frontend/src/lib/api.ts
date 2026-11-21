/**
 * API client utilities.
 *
 * Single source of truth for the backend origin and for attaching the bearer token.
 * Previously the base URL was duplicated across five files with two different defaults
 * (8000 and 8001), and the published backend port is 8001, so parts of the UI silently
 * talked to nothing.
 */

export const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? 'http://localhost:8001'
).replace(/\/$/, '')

export const TOKEN_STORAGE_KEY = 'netmind_token'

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

/** Read the JWT from storage. Safe on the server (returns null). */
export function getToken(): string | null {
  if (typeof window === 'undefined') return null
  return window.localStorage.getItem(TOKEN_STORAGE_KEY)
}

export function setToken(token: string): void {
  if (typeof window !== 'undefined') {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token)
  }
}

export function clearToken(): void {
  if (typeof window !== 'undefined') {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY)
  }
}

/** Headers for any authenticated call. */
export function authHeaders(extra?: HeadersInit): HeadersInit {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(extra as Record<string, string> | undefined),
  }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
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

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: authHeaders(options.headers),
  })

  if (!response.ok) {
    const error = await parseError(response)
    // A missing or expired token should send the user to sign in rather than leave a
    // half-rendered page. Read endpoints now require authentication.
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
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: form,
      })
      if (!response.ok) throw await parseError(response)
      return response.json() as Promise<{ access_token: string; token_type: string }>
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
