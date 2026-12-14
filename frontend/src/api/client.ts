import type { Envelope } from '../types/api'

async function parseResponse<T>(response: Response): Promise<T> {
  const body = await response.json().catch(() => ({})) as Envelope<T> & { error?: { message?: string }; detail?: string }
  if (!response.ok) {
    throw new Error(body.error?.message ?? body.detail ?? 'HTTP ' + response.status)
  }
  return body.data
}

export async function apiGet<T>(path: string): Promise<T> {
  const response = await fetch('/api/v1' + path)
  return parseResponse<T>(response)
}

export async function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  const response = await fetch('/api/v1' + path, {
    method: 'POST',
    ...(payload === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
  })
  return parseResponse<T>(response)
}

export async function apiDelete<T>(path: string): Promise<T> {
  const response = await fetch('/api/v1' + path, { method: 'DELETE' })
  return parseResponse<T>(response)
}

export async function apiPut<T>(path: string, payload: unknown): Promise<T> {
  const response = await fetch('/api/v1' + path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  })
  return parseResponse<T>(response)
}
