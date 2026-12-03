/* 适配层 · /api/history?tool=auto_analysis —— 大屏「智能分析」自动分析历史卡片
 *
 * 数据源：实时监控检到高危人员 → Agent 自动 VLM→LLM→契约 全链留痕
 * （webui/agent_bridge.py _run_analysis 写 agent_logs，tool_name=auto_analysis）。
 * 原始结构（webui/api.py history，tool 前缀过滤后 agent_logs 全为 auto_analysis）：
 *   { ok, agent_logs:[{log_id, task_id, ts, tool_name, input, output, latency_ms}] }
 * output 内容：
 *   成功：{ automatic, media_id, vlm:{scene_type, overall_severity, hazards:[{type,brief}], environment_note},
 *           llm:{...}, contract:{ event_summary, risk_explanations[], rescue_suggestions[], task_proposals:[{action,target}] } }
 *   失败：{ error }
 * 取证帧地址：/api/media/{media_id}/file（同源 + 会话 cookie，<img> 可直接加载）。
 * 文案口径与 AI 决策页(webui/static/ai.js)一致：severity 大写 / hazards 取 brief||type /
 * 风险解释取 reason / 建议逐项展示 / Agent 收敛动作 = action → person。
 */
import { fmtClock } from '../api/http'

export interface AutoProposal {
  action: string
  target: string | null
}

export interface AutoAnalysis {
  ts: string
  clock: string
  taskId: string | null
  latencyMs: number | null
  error: string | null
  mediaId: string | null
  severity: string | null // 大写 HIGH / MEDIUM / LOW / CRITICAL
  sceneType: string | null
  hazards: string[]
  envNote: string | null
  summary: string | null
  risks: string[]
  suggestions: string[]
  proposals: AutoProposal[]
}

function str(v: unknown): string {
  if (v == null || v === '') return ''
  return String(v)
}

function toList(arr: unknown): string[] {
  if (!Array.isArray(arr)) return []
  const out: string[] = []
  for (const x of arr) {
    if (x == null) continue
    let s: string
    if (typeof x === 'string') s = x
    else if (typeof x === 'object' && typeof (x as any).reason === 'string') s = String((x as any).reason)
    else {
      try {
        s = JSON.stringify(x)
      } catch {
        s = String(x)
      }
    }
    if (s && s.trim()) out.push(s)
  }
  return out
}

export function adaptAuto(raw: any): AutoAnalysis[] {
  const logs = Array.isArray(raw?.agent_logs) ? raw.agent_logs : []
  const rows = logs.filter((l: any) => String(l.tool_name || '') === 'auto_analysis')
  return rows.map((l: any) => {
    let out: any = {}
    if (l.output && typeof l.output === 'object') out = l.output
    else if (typeof l.output === 'string') {
      try {
        out = JSON.parse(l.output)
      } catch {
        out = {}
      }
    }
    const vlm = out.vlm && typeof out.vlm === 'object' ? out.vlm : {}
    const llm = out.llm && typeof out.llm === 'object' ? out.llm : {}
    const contract = out.contract && typeof out.contract === 'object' ? out.contract : {}

    const hazards = Array.isArray(vlm.hazards)
      ? vlm.hazards
          .map((h: any) =>
            h && typeof h === 'object'
              ? str(h.brief) || str(h.type)
              : h == null
                ? ''
                : str(h),
          )
          .filter(Boolean)
      : []

    const rawProps = (contract.task_proposals?.length ? contract.task_proposals : llm.task_proposals) || []
    const proposals: AutoProposal[] = (Array.isArray(rawProps) ? rawProps : [])
      .slice(0, 6)
      .map((p: any) => ({
        action: str(p && p.action) || '?',
        target: p == null || p.target == null ? null : String(p.target),
      }))

    return {
      ts: l.ts || '',
      clock: fmtClock(l.ts),
      taskId: l.task_id ?? null,
      latencyMs: l.latency_ms ?? null,
      error: out.error ? String(out.error) : null,
      mediaId: out.media_id ? String(out.media_id) : null,
      severity: str(vlm.overall_severity).toUpperCase() || null,
      sceneType: str(vlm.scene_type) || null,
      hazards,
      envNote: str(vlm.environment_note) || null,
      summary:
        str(contract.event_summary) ||
        str(llm.event_summary) ||
        null,
      risks: toList(contract.risk_explanations?.length ? contract.risk_explanations : llm.risk_explanations),
      suggestions: toList(contract.rescue_suggestions?.length ? contract.rescue_suggestions : llm.rescue_suggestions),
      proposals,
    }
  })
}