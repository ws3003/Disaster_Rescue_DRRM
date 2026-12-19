<!-- 救援任务流水：Agent 任务流水(/api/history)
     展示为“留痕/流水”，不是完整任务队列。
     中文主摘要 +（云/本地推理、模型、耗时）补充 + 收起的 <details> 技术详情，
     状态（成功/失败）仅来自真实 boolean 字段，缺失不显示。
     注：旧看板的“现场处置留痕(/api/disposition)”本轮已从大屏移除展示，仅留后端与旧端子。 -->
<template>
  <div class="panel task-panel">
    <SectionHeader title="救援任务 · 任务流水">
      <span class="tp-note">留痕 / 流水，非任务队列</span>
    </SectionHeader>

    <div class="tp-sec">Agent 任务流水</div>
    <div class="tp-list scroll-thin">
      <div v-if="!flowShown.length" class="tp-empty">{{ flowLoaded ? '暂无任务流水' : '加载中…' }}</div>
      <div v-for="(r, i) in flowShown" :key="i" class="tp-row tp-flowrow">
        <div class="tf-top">
          <span class="tf-tool">{{ r.label }}</span>
          <span class="tf-summary">{{ r.summary }}</span>
          <span
            v-if="r.status === 'success' || r.status === 'failure'"
            class="tf-status"
            :class="r.status === 'success' ? 'tf-ok' : 'tf-fail'"
          >{{ r.status === 'success' ? '成功' : '失败' }}</span>
          <span class="tf-ts">{{ fmtClock(r.ts) }}</span>
        </div>

        <div v-if="subParts(r).length" class="tf-sub">{{ subParts(r).join(' · ') }}</div>

        <details v-if="r.detailRaw" class="tf-detail">
          <summary>技术详情</summary>
          <div class="tf-detail-body">
            <div v-if="r.taskId"><span class="tf-k">task_id</span> {{ r.taskId }}</div>
            <div v-if="r.toolName"><span class="tf-k">tool</span> {{ r.toolName }}</div>
            <div v-if="r.provider === 'cloud' || r.provider === 'edge'"><span class="tf-k">推理来源</span> {{ r.provider === 'cloud' ? '云端推理' : '本地推理' }}</div>
            <div v-if="r.modelId"><span class="tf-k">模型</span> {{ r.modelId }}</div>
            <div v-if="typeof r.latencyMs === 'number'"><span class="tf-k">耗时</span> {{ r.latencyMs }}ms</div>
            <div class="tf-label">input</div>
            <pre>{{ jsonText(r.detailRaw.input) }}</pre>
            <div class="tf-label">output</div>
            <pre>{{ jsonText(r.detailRaw.output) }}</pre>
          </div>
        </details>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { fmtClock } from '../../composables/api/http'
import type { TaskFlowRow } from '../../composables/adapters/history'
import { useStore } from '../../composables/useStore'

const props = defineProps<{ max?: number }>()
const store = useStore()
const flow = computed(() => store.history.data.value || [])
// 展示规则：仅显示“有有效结果”的目标检测行（检测到 N 个目标 / 检测失败·结果待确认）；
// 空结果“未检测到目标”与“目标检测结果待补充”不占显示位置。先过滤再按 max 截取。
const HIDDEN_TARGET_SUMMARIES = new Set(['未检测到目标', '目标检测结果待补充'])
const flowShown = computed(() => {
  const visible = flow.value.filter(
    (r) => r.label !== '目标检测' || !HIDDEN_TARGET_SUMMARIES.has(r.summary),
  )
  return props.max ? visible.slice(0, props.max) : visible
})
const flowLoaded = computed(() => store.history.loaded.value)

/** 补充信息：仅显示切实存在且有效的字段（推理来源 / 模型 / 耗时） */
function subParts(r: TaskFlowRow): string[] {
  const p: string[] = []
  if (r.provider === 'cloud') p.push('云端推理')
  else if (r.provider === 'edge') p.push('本地推理')
  if (r.modelId) p.push(`模型 ${r.modelId}`)
  if (typeof r.latencyMs === 'number' && Number.isFinite(r.latencyMs)) p.push(`耗时 ${r.latencyMs}ms`)
  return p
}

function jsonText(v: unknown): string {
  try {
    return JSON.stringify(v, null, 2)
  } catch {
    return String(v)
  }
}
</script>

<style scoped>
.task-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.tp-note { font-size: var(--fs-small); color: var(--warn); }
.tp-sec {
  font-size: 18px;   /* 分区标题 16→18，任务流水更醒目 */
  font-weight: 700;
  color: var(--text-label);
  background: rgba(90, 168, 255, 0.12);
  border-left: 3px solid var(--info);
  padding: 4px 10px;
  margin: 4px 0 6px;
  flex: none;
}
.tp-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;   /* 行距 8→10，内容更宽松 */
}
.tp-empty { color: var(--text-muted); font-size: var(--fs-label); padding: 4px; }
.tp-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  line-height: 1.5;
  background: rgba(13, 21, 42, 0.5);
  border: 1px solid rgba(96, 150, 255, 0.14);
  border-radius: 4px;
  padding: 6px 10px;
}
/* ---------- Agent 任务流水：主摘要 + 补充 + 技术详情 三层 ---------- */
.tp-flowrow { display: block; min-width: 0; }
.tf-top { display: flex; align-items: center; gap: 10px; min-width: 0; }
.tf-tool {
  flex: none;
  padding: 2px 9px;
  font-size: 14px;   /* 任务类型 13→14 */
  background: rgba(90, 168, 255, 0.16);
  border: 1px solid rgba(90, 168, 255, 0.3);
  border-radius: 3px;
  color: var(--text-label);
}
.tf-summary {
  flex: 1;
  min-width: 0;
  font-size: 19px;   /* 摘要 18→19，长文本自然换行 */
  font-weight: 600;
  color: var(--text-body);
  line-height: 1.6;
  white-space: normal;
  overflow: visible;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.tf-status { flex: none; font-size: 14px; font-weight: 700; padding: 2px 9px; border-radius: 3px; }
.tf-ok { color: #7cecc9; background: rgba(55, 224, 174, 0.14); border: 1px solid rgba(55, 224, 174, 0.4); }
.tf-fail { color: #ff97a2; background: rgba(255, 107, 122, 0.12); border: 1px solid rgba(255, 107, 122, 0.45); }
.tf-ts { flex: none; font-size: 15px; color: var(--text-muted); font-variant-numeric: tabular-nums; }
.tf-sub {
  margin-top: 3px;
  font-size: 15px;   /* 补充信息 14→15 */
  color: var(--text-label);
  line-height: 1.55;
  white-space: normal;
  overflow-wrap: anywhere;
}
.tf-detail { margin-top: 6px; }
.tf-detail summary {
  font-size: 13px;
  color: var(--text-label);
  cursor: pointer;
  user-select: none;
  list-style-position: outside;
}
.tf-detail[open] summary { margin-bottom: 4px; }
.tf-detail-body {
  font-size: 12.5px;
  color: var(--text-muted);
  line-height: 1.55;
  min-width: 0;
}
.tf-k { color: var(--text-label); }
.tf-label { margin-top: 4px; color: var(--text-label); font-weight: 600; }
.tf-detail-body pre {
  margin: 2px 0 6px;
  padding: 6px 8px;
  max-width: 100%;
  background: rgba(6, 10, 22, 0.6);
  border: 1px solid rgba(96, 150, 255, 0.18);
  border-radius: 4px;
  white-space: pre-wrap;   /* 长 JSON 自然换行 */
  word-break: break-word;
  max-height: 180px;       /* 展开后内部纵向滚动，不撑宽页面 */
  overflow-y: auto;
}
</style>