export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

const API_KEY_STORAGE = 'archaeologist.apiKey'

export function getApiKey(): string {
  return sessionStorage.getItem(API_KEY_STORAGE) ?? ''
}

export function setApiKey(value: string): void {
  if (value) sessionStorage.setItem(API_KEY_STORAGE, value)
  else sessionStorage.removeItem(API_KEY_STORAGE)
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const key = getApiKey()
  if (key) headers.set('Authorization', `Bearer ${key}`)
  const res = await fetch(path, { ...init, headers })
  const text = await res.text()
  let data: unknown = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string } } | null)?.error
    throw new ApiError(res.status, err?.code ?? 'http_error', err?.message ?? `Request failed (${res.status})`)
  }
  return data as T
}

export interface ReadyResponse {
  status: 'ready' | 'unavailable'
  checks: { database: { connected: boolean; pgvector?: boolean; migration_revision?: string | null } }
}

export async function getReady(): Promise<ReadyResponse> {
  const res = await fetch('/ready')
  return (await res.json()) as ReadyResponse
}
