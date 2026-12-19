<!-- 自动分析历史卡片：实时监控检到高危人员 → Agent 自动 VLM→LLM→契约 落库后在此展示。
     只读消费 /api/history?tool=auto_analysis（15s 轮询），取证帧走 /api/media/{id}/file。
     口径与 AI 决策页(ai.js renderAutoAnalyze)一致；无自动分析/加载中给出明确占位。 -->
<template>
  <div class="panel aa-panel">
    <SectionHeader title="AI 分析">
      <span class="aa-count">{{ items.length }} 条</span>
      <span class="aa-note">高危人员落库自动生成 · 15s 刷新</span>
    </SectionHeader>

    <div class="aa-content scroll-thin">
      <div v-if="!loaded" class="aa-empty">加载中…</div>
      <div v-else-if="!items.length" class="aa-empty">
        暂无自动分析；实时监控出现高危人员后自动生成
      </div>

      <div v-for="(a, idx) in shown" :key="a.taskId || idx" class="aa-card" :class="'aa-' + sevKey(a)">
        <!-- 头：工具名 + 时间·耗时 + 严重度徽章 + 任务号 -->
        <div class="aa-top">
          <span class="aa-tool">#auto_analysis</span>
          <span class="aa-ts">{{ a.clock }}</span>
          <span v-if="a.latencyMs != null" class="aa-lat">{{ a.latencyMs }}ms</span>
          <span class="sev-chip" :class="sevCls(a)">{{ a.severity || '—' }}</span>
          <span v-if="a.taskId" class="aa-task">{{ a.taskId }}</span>
        </div>

        <!-- 失败留痕 -->
        <div v-if="a.error" class="aa-err">分析失败：{{ a.error }}</div>

        <!-- 成功：取证帧 + 结构化摘要 -->
        <div v-else class="aa-body" :class="{ 'aa-body-nophoto': !a.mediaId }">
          <div v-if="a.mediaId" class="aa-img">
            <img :src="'/api/media/' + a.mediaId + '/file'" alt="取证帧" loading="lazy" />
          </div>
          <div class="aa-info">
            <div v-if="a.sceneType" class="aa-line">场景 <b>{{ a.sceneType }}</b></div>

            <div v-if="a.hazards.length" class="aa-sec">
              <span class="aa-sec-label">危险因素</span>
              <ul class="aa-list">
                <li v-for="(h, i) in a.hazards.slice(0, 4)" :key="i">{{ h }}</li>
              </ul>
            </div>

            <div v-if="a.envNote" class="aa-note">{{ a.envNote }}</div>
            <div v-if="a.summary" class="aa-summary">{{ a.summary }}</div>

            <div v-if="a.risks.length" class="aa-sec">
              <span class="aa-sec-label">风险解释</span>
              <ul class="aa-list">
                <li v-for="(r, i) in a.risks.slice(0, 4)" :key="i">{{ r }}</li>
              </ul>
            </div>

            <div v-if="a.suggestions.length" class="aa-sec">
              <span class="aa-sec-label">救援建议</span>
              <ul class="aa-list">
                <li v-for="(s, i) in a.suggestions.slice(0, 4)" :key="i">{{ s }}</li>
              </ul>
            </div>

            <div v-if="a.proposals.length" class="aa-sec">
              <span class="aa-sec-label">Agent 收敛动作</span>
              <ul class="aa-list">
                <li v-for="(p, i) in a.proposals.slice(0, 5)" :key="i">
                  {{ p.action }} → person {{ p.target == null ? '—' : p.target }}
                </li>
              </ul>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { AutoAnalysis } from '../../composables/adapters/auto'
import { useStore } from '../../composables/useStore'

const props = defineProps<{ max?: number }>()
const store = useStore()
const items = computed(() => store.autoAnalysis.data.value || [])
const loaded = computed(() => store.autoAnalysis.loaded.value)
const shown = computed(() => (props.max ? items.value.slice(0, props.max) : items.value.slice(0, 20)))

function sevKey(a: AutoAnalysis): string {
  const s = (a.severity || '').toUpperCase()
  if (s === 'CRITICAL' || s === 'HIGH' || s === 'HIGH_RISK') return 'high'
  if (s === 'MEDIUM' || s === 'MODERATE') return 'warn'
  return 'ok'
}
function sevCls(a: AutoAnalysis): string {
  return sevKey(a) === 'high' ? 'sev-high' : sevKey(a) === 'warn' ? 'sev-warn' : 'sev-ok'
}
</script>

<style scoped>
.aa-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.aa-count {
  font-size: var(--fs-label);
  color: var(--ok);
  margin-left: auto;
}
.aa-note {
  font-size: var(--fs-small);
  color: var(--text-muted);
}
.aa-content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px; /* 卡片间距 10→8，压缩无效纵向留白 */
}
.aa-empty {
  color: var(--text-muted);
  font-size: var(--fs-label);
  padding: 12px 4px;
}
.aa-card {
  border-left: 4px solid rgba(90, 168, 255, 0.5);
  background: rgba(13, 21, 42, 0.55);
  border-radius: 4px;
  padding: 8px 12px; /* 卡片上下 10px→8px，正文放大但不涨卡片高度 */
}
.aa-card.aa-high { border-left-color: var(--danger); background: linear-gradient(90deg, rgba(255, 107, 122, 0.12), rgba(13, 21, 42, 0.4)); }
.aa-card.aa-warn { border-left-color: var(--warn); }
/* 风险等级徽章更醒目（仅本页局部，不改全局 .sev-chip） */
.aa-card .sev-chip { font-size: 15px; padding: 3px 12px; }
.aa-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.aa-tool {
  flex: none;
  font-size: var(--fs-small);
  color: var(--text-label);
  background: rgba(90, 168, 255, 0.16);
  border: 1px solid rgba(90, 168, 255, 0.35);
  border-radius: 3px;
  padding: 1px 7px;
}
.aa-ts {
  font-size: 15px;
  color: var(--text-body);
}
.aa-lat {
  font-size: 15px;
  color: var(--text-muted);
}
.aa-task {
  font-size: 15px;
  color: var(--text-muted);
  margin-left: auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 45%;
}
.aa-err {
  margin-top: 6px;
  font-size: var(--fs-label);
  color: var(--danger);
}
.aa-body {
  margin-top: 7px;
  display: flex;
  gap: 10px;
  min-width: 0;
}
.aa-img {
  flex: none;
  width: 176px;
  height: 118px;
  border-radius: 4px;
  overflow: hidden;
  border: 1px solid rgba(96, 150, 255, 0.35);
  background: rgba(6, 10, 22, 0.7);
}
.aa-img img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.aa-info {
  flex: 1;
  min-width: 0;
}
.aa-line {
  font-size: 18px;
  color: var(--text-body);
  line-height: 1.5;
  margin-bottom: 3px;
}
.aa-line b { font-size: 22px; color: var(--text-strong); } /* 场景标题更醒目 */
.aa-sec {
  display: flex;
  gap: 8px;
  margin-top: 2px; /* 段落间距 3px→2px，压缩留白 */
  align-items: baseline;
}
.aa-sec-label {
  flex: none;
  font-size: 16px;
  font-weight: 600;
  color: var(--text-title1);
}
.aa-list {
  margin: 0;
  padding: 0;
  list-style: none;
  min-width: 0;
}
.aa-list li {
  font-size: 17px; /* 正文 16→17 */
  color: var(--text-body);
  line-height: 1.6;
  padding-left: 10px;
  position: relative;
}
.aa-list li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 11px; /* 随行高微调，保持圆点垂直居中 */
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--text-title1);
}
.aa-note {
  margin-top: 4px;
  font-size: 15px;
  color: var(--text-muted);
  line-height: 1.65;
}
.aa-summary {
  margin-top: 3px; /* 结论上边距 4→3 */
  font-size: 19px; /* 结论 18→19 */
  font-weight: 600;
  color: var(--text-strong);
  line-height: 1.6;
  background: rgba(90, 168, 255, 0.12);
  border: 1px solid rgba(90, 168, 255, 0.28);
  border-radius: 4px;
  padding: 6px 9px;
}
</style>