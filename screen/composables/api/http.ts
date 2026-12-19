/* 数据适配层 —— HTTP 封装：同源 fetch，401 回登录页，行为与现有 webui 页面一致。 */

export async function fetchJSON<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { ...init, cache: 'no-store' })
  if (res.status === 401) {
    if (typeof window !== 'undefined') {
      window.location.assign('/login.html')
    }
    throw new Error('unauthenticated')
  }
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} @ ${url}`)
  }
  return res.json() as Promise<T>
}

export function num(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

export function fmtNum(v: unknown, digits = 2): string {
  const n = num(v)
  return n === null ? '-' : n.toFixed(digits)
}

/** ISO 时间 → "HH:MM:SS"（用于大屏简洁展示）；解析失败返回原串。 */
export function fmtClock(iso?: string | null): string {
  if (!iso) return '-'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return String(iso).slice(11, 19) || String(iso)
  const p = (x: number) => String(x).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}