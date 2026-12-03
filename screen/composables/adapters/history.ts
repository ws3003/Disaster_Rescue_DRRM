/* 适配层 · /api/history —— Agent 任务/工具流水（救援看板"Agent 任务流水"）
 * 原始结构（webui/api.py history）：
 * { ok, hours, tool, events:[...],
 *   agent_logs:[{log_id,task_id,ts,tool_name,input,output,latency_ms}] }
 * 只保留与救援/通信/留痕/推理相关的工具行；输出面向演示观众的中文摘要，
 * 推理来源/状态/模型 等按原始字段解析；原始 input/output 收进 detailRaw 供展开。
 *
 * 原则：
 * - 动作名与推理来源分离：x4_infer 一律叫「目标检测」，云/本地只看真实 output.provider；
 * - 主摘要优先 output.message；无 message 时按真实计数字段生成，绝不把原始 JSON 当正文；
 * - 成功/失败仅当 success/ok 是明确布尔时判定，缺失/未知不显示、不编造「处理中」；
 * - 人数只在使用明确 person_count 字段时提及，检测目标数与人数不混淆。
 */
export interface TaskFlowRow {
  ts: string
  toolName: string
  label: string
  taskId?: string | null
  latencyMs?: number | null
  summary: string
  provider?: 'cloud' | 'edge' | null
  modelId?: string | null
  status?: 'success' | 'failure' | null
  detailRaw?: { input: unknown; output: unknown } | null
}

const TOOL_LABEL: [RegExp, string][] = [
  [/^rescue_tool/, '救援动作'],
  [/^communication_tool/, '通信告知'],
  [/^save_event/, '留痕保存'],
  [/^database_tool/, '数据查询'],
  [/^x4_infer/, '目标检测'],
]

function toolLabel(name: string): string {
  for (const [re, label] of TOOL_LABEL) {
    if (re.test(name)) return label
  }
  return name
}

function msgOf(out: unknown): string {
  if (out && typeof out === 'object' && typeof (out as any).message === 'string') {
    return (out as any).message.trim()
  }
  return ''
}

function statusOf(out: unknown): TaskFlowRow['status'] {
  if (out && typeof out === 'object') {
    const o = out as Record<string, unknown>
    if (typeof o.success === 'boolean') return o.success ? 'success' : 'failure'
    if (typeof o.ok === 'boolean') return o.ok ? 'success' : 'failure'
  }
  return null
}

function providerOf(out: unknown): TaskFlowRow['provider'] {
  if (out && typeof out === 'object' && typeof (out as any).provider === 'string') {
    const p = String((out as any).provider).trim()
    if (p === 'cloud' || p === 'edge') return p
  }
  return null
}

function numOrNull(v: unknown): number | null {
  if (v === null || v === undefined) return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

function summaryOf(r: any, label: string): string {
  const out = r.output
  const msg = msgOf(out)
  if (msg) return msg

  if (out && typeof out === 'object') {
    // 失败优先守卫：推理流程失败时绝不断言“未检测到目标”。
    // 严格布尔比较（=== false）；null / 缺失 / 字符串 "false" 不视为失败。
    if (out.success === false) return '检测失败 · 结果待确认'
    if (typeof out.detection_count === 'number') {
      return out.detection_count > 0 ? `检测到 ${out.detection_count} 个目标` : '未检测到目标'
    }
    if (Array.isArray(out.detections)) {
      return out.detections.length > 0 ? `检测到 ${out.detections.length} 个目标` : '未检测到目标'
    }
    // 仅当字段名明确是 person_count 时才表述为“人员”（与检测目标数不混淆）
    if (typeof out.person_count === 'number') {
      return out.person_count > 0 ? `检测到 ${out.person_count} 名人员` : '无人员态势'
    }
  }
  // 没有可转述的真实内容：只用动作名 + “结果待补充”，不臆造动作/结果
  return label === '目标检测' ? '目标检测结果待补充' : `${label} · 结果待补充`
}

export function adaptHistory(raw: any): TaskFlowRow[] {
  const logs = Array.isArray(raw?.agent_logs) ? raw.agent_logs : []
  return logs
    .filter((r: any) => TOOL_LABEL.some(([re]) => re.test(String(r.tool_name || ''))))
    .map((r: any) => {
      const out = r.output ?? {}
      const label = toolLabel(String(r.tool_name || ''))
      return {
        ts: r.ts || '',
        toolName: r.tool_name || '',
        label,
        taskId: r.task_id ?? null,
        latencyMs: numOrNull(r.latency_ms),
        summary: summaryOf(r, label),
        provider: providerOf(out),
        modelId:
          out && typeof out === 'object' && typeof out.model_id === 'string' && out.model_id.trim()
            ? out.model_id.trim()
            : null,
        status: statusOf(out),
        detailRaw: { input: r.input ?? null, output: out },
      }
    })
}