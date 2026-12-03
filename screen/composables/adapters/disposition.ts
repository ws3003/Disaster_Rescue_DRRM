/* 适配层 · /api/disposition —— 现场处置留痕（救援看板底部）
 * 原始结构（webui/disposition.py + webui/api.py）：
 * { ok, items:[{id:"D...", created_at, action:"attend"|"done",
 *               person_snapshot:{...}}] }
 * 注意：这是“处置动作留痕”，不是完整任务队列（阶段内已确认的口径）。
 */
export interface DispositionItem {
  id: string
  createdAt: string
  action: 'attend' | 'done'
  person: Record<string, unknown> | null
}

export function adaptDisposition(raw: any): DispositionItem[] {
  const items = Array.isArray(raw?.items) ? raw.items : []
  return items.map((d: any) => ({
    id: d.id || '',
    createdAt: d.created_at || '',
    action: d.action === 'done' ? 'done' : 'attend',
    person: d.person_snapshot && typeof d.person_snapshot === 'object' ? d.person_snapshot : null,
  }))
}