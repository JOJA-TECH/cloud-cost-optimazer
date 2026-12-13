import { getToken, refreshToken, isTokenExpiringSoon, getProjectId } from './auth'
import { isDemoMode } from './demo-mode'

export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8080'

let refreshPromise: Promise<string | null> | null = null

function renewToken() {
  refreshPromise ??= refreshToken()
    .then(success => success ? getToken() : null)
    .finally(() => { refreshPromise = null })
  return refreshPromise
}

export async function apiFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
): Promise<Response> {
  const authRequest = String(input).startsWith('/auth/')
  if (isDemoMode() && !authRequest) {
    throw new Error('Demo mode is isolated from the backend. Exit demo mode to query live data.')
  }
  // The refresh endpoint must never wait for its own promise or retry itself.
  const current = authRequest ? null : getToken()
  const renewing = !!current && isTokenExpiringSoon()
  const token = renewing ? await renewToken() : current
  const projectId = getProjectId()

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init?.headers as Record<string, string> || {}),
  }

  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  if (projectId) {
    headers['X-Project-ID'] = projectId
  }

  const res = await fetch(`${API_URL}${input}`, {
    ...init,
    headers,
    credentials: 'include',
  })

  if (res.status === 401 && !authRequest) {
    const newToken = renewing ? null : getToken() !== token ? getToken() : await renewToken()
    if (newToken) {
      return fetch(`${API_URL}${input}`, {
        ...init,
        headers: { ...headers, Authorization: `Bearer ${newToken}` },
        credentials: 'include',
      })
    }

    // Si el refresh falló, redirigir a login
    if (typeof window !== 'undefined') {
      window.location.href = '/login'
    }
  }

  return res
}

export async function apiJson<T>(
  input: RequestInfo | URL,
  init?: RequestInit,
): Promise<T> {
  const res = await apiFetch(input, init)
  if (!res.ok) {
    throw await apiError(res)
  }
  return (await res.json()) as T
}

export async function apiError(res: Response): Promise<Error> {
  const body = await res.json().catch(() => null)
  if (res.status === 503) {
    const storage = /(^|_)STORAGE_UNAVAILABLE$/.test(body?.code) || body?.code === 'REPORTING_UNAVAILABLE'
    return new Error(storage
      ? 'Data storage unavailable (503). Check cco_data and CCO_DATA_DSN.'
      : `Service unavailable (503): ${body?.message || res.statusText}`)
  }
  return new Error(body?.message || `Error ${res.status}`)
}
