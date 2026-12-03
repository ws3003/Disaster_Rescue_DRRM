/* 适配层 · /api/alerts + /api/alert-echoes —— 最新告警（人员 + 环境合并）
 * 原始结构（server/s4.py）：
 * person: { alert_key:"person:<event_id>", source, category, type, severity, ts,
 *           person_id, title, state, priority, risk_score }
 * sensor: { alert_key:"sensor:<id>", source, category, type, severity, status,
 *           temperature, humidity, threshold, occurred_at, resolved_at, ... }
 * /api/alert-echoes: { echoes:{ <event_id>:{ dingtalk_ok, dingtalk_image_ok, first_sent_at } } }
 */
import { num } from '../api/http'
import { stateLabel } from './observe'

export interface AlertItem {
  key: string
  source: 'person' | 'sensor'
  type: string
  ts: string
  title: string
  sub: string
  severity: string
  level: number // 0=严重 1=中 2=一般，用于排序/置顶
  priority?: string
  riskScore?: number | null
  personId?: unknown
  state?: string
  temperature?: number | null
  threshold?: number | null
  status?: string
  echo?: boolean | null // 钉钉送达（人员告警）
}

// severity 归一化后等级映射（KEY 已统一大写）：
//   HIGH/CRITICAL/HIGH_RISK → 0（高危）；WARNING/MEDIUM → 1；
//   LOW/SEVERE/未知/缺失 → 1（不默认计高危）。
const LEVEL: Record<string, number> = { HIGH: 0, CRITICAL: 0, HIGH_RISK: 0, WARNING: 1, MEDIUM: 1 }

// severity 规范化：去空白 + 大写（HIGH / high / " High " → "HIGH"）
function sevNorm(severity: unknown): string {
  return String(severity ?? '').trim().toUpperCase()
}

// 等级判定：
// - person 分支对 type='high_risk_alert' 且 severity 缺失/UNKNOWN 时兜底为高危；
// - 显式声明的其它 severity（LOW/MEDIUM/WARNING/SEVERE 等）不因 type 被覆盖；
// - sensor 分支不做 type 兜底（真实 E7 不写 severity → NULL → 归 1）。
function levelOf(severity: unknown, isPerson: boolean, type: string): number {
  const sev = sevNorm(severity)
  if (isPerson && type === 'high_risk_alert' && (sev === '' || sev === 'UNKNOWN')) return 0
  return LEVEL[sev] ?? 1
}

export type EchoMap = Record<string, { dingtalk_ok?: boolean; dingtalk_image_ok?: boolean; first_sent_at?: string }>

export function adaptEchoes(raw: any, echoMap?: EchoMap): EchoMap {
  return raw?.echoes || echoMap || {}
}

function tsOf(it: any): string {
  return it?.ts || it?.occurred_at || it?.device_captured_at || it?.received_at || ''
}

export function adaptAlerts(raw: any, echoes: EchoMap = {}): AlertItem[] {
  const data = Array.isArray(raw?.data) ? raw.data : []
  const list: AlertItem[] = data.map((it: any) => {
    const isPerson = String(it?.source) === 'person' || it?.category === 'person'
    if (isPerson) {
      const echo = it?.alert_key ? echoes[String(it.alert_key).replace(/^person:/, '')] : undefined
      return {
        key: it.alert_key,
        source: 'person',
        type: it.type || 'person_alert',
        ts: it.ts || '',
        title: it.title || (it.state ? stateLabel(it.state) : '人员告警'),
        sub: `优先级 ${it.priority || '-'} · 风险 ${num(it.risk_score) === null ? '-' : num(it.risk_score)!.toFixed(2)}`,
        severity: it.severity || 'MEDIUM',
        level: levelOf(it.severity, true, it.type || 'person_alert'),
        priority: it.priority || undefined,
        riskScore: num(it.risk_score),
        personId: it.person_id,
        state: it.state || undefined,
        echo: echo ? !!echo.dingtalk_ok : null,
      }
    }
    return {
      key: it.alert_key,
      source: 'sensor',
      type: it.type || 'sensor_hightemp',
      ts: tsOf(it) || '',
      title: it.type === 'sensor_hightemp' ? '温度过高告警' : it.type || '环境告警',
      sub: it.temperature != null
        ? `温度 ${num(it.temperature)} ℃ / 阈值 ${num(it.threshold) ?? '-'} ℃`
        : it.threshold != null ? `阈值 ${num(it.threshold)} ℃` : '',
      severity: it.severity || 'WARNING',
      level: levelOf(it.severity, false, it.type || ''),
      temperature: num(it.temperature),
      threshold: num(it.threshold),
      status: it.status || '',
    }
  })

  list.sort((a, b) => {
    if (a.level !== b.level) return a.level - b.level
    return String(b.ts).localeCompare(String(a.ts))
  })
  return list
}