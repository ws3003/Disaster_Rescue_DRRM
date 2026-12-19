/* 适配层 · /api/readings —— 温度/湿度趋势（右侧环境面板）
 * 原始结构（webui/api.py readings）：
 * { ok, window, sensor_id, count, latest:{device_captured_at,temperature,humidity}?,
 *   items:[{device_captured_at,temperature,humidity}] }
 */
import { num } from '../api/http'

export interface TrendPoint {
  ts: string
  temperature: number | null
  humidity: number | null
}

export interface ReadingsView {
  latest?: { temperature: number | null; humidity: number | null; at: string | null }
  series: TrendPoint[]
}

/** 曲线窗口最多保留最近 N 点（1h@10s ≈ 360 点，取最近 120 点展示） */
const MAX_POINTS = 120

export function adaptReadings(raw: any): ReadingsView {
  const items = Array.isArray(raw?.items) ? raw.items : []
  const latest = raw?.latest
    ? {
        temperature: num(raw.latest.temperature),
        humidity: num(raw.latest.humidity),
        at: raw.latest.device_captured_at || null,
      }
    : undefined

  const series = items.slice(-MAX_POINTS).map((r: any) => ({
    ts: r.device_captured_at || '',
    temperature: num(r.temperature),
    humidity: num(r.humidity),
  }))
  return { latest, series }
}