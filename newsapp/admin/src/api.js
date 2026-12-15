// Token lives in sessionStorage: closing the tab signs the admin out.
const KEY = 'gna_admin_token'
export const token = { get: () => sessionStorage.getItem(KEY), set: (t) => sessionStorage.setItem(KEY, t), clear: () => sessionStorage.removeItem(KEY) }

export async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(`/api${path}`, {
    method,
    headers: { 'Content-Type': 'application/json', ...(token.get() ? { Authorization: `Bearer ${token.get()}` } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401) { token.clear(); window.dispatchEvent(new Event('gna-logout')) }
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) throw new Error(data?.detail ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : res.statusText)
  return data
}

export const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : '—')
export const pct = (x) => (x == null ? '—' : `${Math.round(x * 100)}%`)
