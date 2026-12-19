/* 适配层 · /api/observe —— 当前帧人员检测/状态/风险/排序
 * 原始结构（webui/pipeline.py _compose_meta）：
 * { ok, source, camera:{online,fault}, width, height, ts, frame_seq, frame_count,
 *   fps, persons:[{id,class_name,state,confidence,risk_score,priority,rank,det_conf,bbox}],
 *   ranking:[{...}], error }
 */
import { num } from '../api/http'

export type Priority = 'HIGH' | 'MEDIUM' | 'LOW'

export interface PersonDTO {
  id: unknown
  class_name?: string
  state?: string
  confidence?: number | null
  risk_score?: number | null
  priority?: string | null
  rank?: number | null
  det_conf?: number | null
  bbox?: number[] | null
}

export interface ObserveView {
  ok: boolean
  source: string
  cameraOnline: boolean
  cameraFault: string | null
  fps: number
  ts: string
  frameSeq: number
  width: number
  height: number
  total: number
  byState: Record<string, number>
  summary: { state: string; label: string; count: number }[]
  topRisk: PersonDTO | null
  ranking: PersonDTO[]
  persons: PersonDTO[]
  stateLabel: (s?: string) => string
}

export const STATE_LABELS: Record<string, string> = {
  Standing: '站立',
  Sitting: '坐姿',
  Lying: '躺卧',
  Fall: '跌倒',
  'Help-Waving': '挥手求助',
}

export function stateLabel(s?: string): string {
  if (!s) return '未知'
  return STATE_LABELS[s] || s
}

const ORDER = ['Standing', 'Sitting', 'Lying', 'Fall', 'Help-Waving']

export function adaptObserve(raw: any): ObserveView {
  const cam = raw?.camera || {}
  const persons: PersonDTO[] = Array.isArray(raw?.persons)
    ? raw.persons.map((p: any) => ({ ...p }))
    : []
  const ranking: PersonDTO[] = Array.isArray(raw?.ranking)
    ? raw.ranking.map((p: any) => ({ ...p }))
    : []

  const byState: Record<string, number> = {}
  for (const p of persons) {
    const s = p.state || 'unknown'
    byState[s] = (byState[s] || 0) + 1
  }
  const summary = ORDER.map((state) => ({
    state,
    label: STATE_LABELS[state],
    count: byState[state] || 0,
  }))

  let topRisk: PersonDTO | null = null
  for (const p of persons) {
    const r = num(p.risk_score)
    if (r === null) continue
    if (!topRisk || r > (num(topRisk.risk_score) ?? 0)) topRisk = p
  }

  return {
    ok: !!raw?.ok,
    source: raw?.source || '',
    cameraOnline: !!cam.online,
    cameraFault: cam.fault || null,
    fps: num(raw?.fps) ?? 0,
    ts: raw?.ts || '',
    frameSeq: Number(raw?.frame_seq || 0),
    width: Number(raw?.width) || 0,
    height: Number(raw?.height) || 0,
    total: persons.length,
    byState,
    summary,
    topRisk,
    ranking,
    persons,
    stateLabel,
  }
}