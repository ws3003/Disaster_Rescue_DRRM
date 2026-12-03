<!-- 右侧风险等级：帧内最高风险（保留口径说明）+ 最近告警时间 + E8 取证状态 -->
<template>
  <div class="panel risk-panel">
    <SectionHeader title="风险等级 · 现场" />
    <div class="rp-main">
      <div class="rp-big" :class="riskCls">{{ riskText }}</div>
      <div class="rp-sub">{{ riskNote }}</div>
    </div>
    <div class="rp-row">
      <span class="rp-lbl">最近告警时间</span>
      <span class="rp-val">{{ recentAlertTs }}</span>
    </div>
    <div class="rp-row">
      <span class="rp-lbl">E8 视频取证</span>
      <span class="rp-val">{{ mediaText }}</span>
    </div>
    <div class="rp-note">风险由当前帧最高风险人员推算</div>
  </div>
</template>

<script setup lang="ts">
import { fmtClock } from '../../composables/api/http'
import { useStore } from '../../composables/useStore'

const { observe, alerts, media } = useStore()
const view = computed(() => observe.data.value)

const risk = computed(() => {
  const p = view.value?.topRisk
  if (!p) return { text: '——', cls: 'rp-none', note: '当前帧未检出人员' }
  const score = p.risk_score
  const pri = p.priority
  const isHigh = score != null && score >= 0.6
  const isMed = score != null && score >= 0.45
  if (pri === 'HIGH' || isHigh) return { text: '高风险', cls: 'rp-high', note: `人员 #${p.id} 风险 ${(score ?? 0).toFixed(2)}` }
  if (pri === 'MEDIUM' || isMed) return { text: '中风险', cls: 'rp-mid', note: `人员 #${p.id} 风险 ${(score ?? 0).toFixed(2)}` }
  return { text: '低风险', cls: 'rp-low', note: `人员 #${p.id} 风险 ${score != null ? score.toFixed(2) : '-'}` }
})
const riskText = computed(() => risk.value.text)
const riskCls = computed(() => risk.value.cls)
const riskNote = computed(() => risk.value.note)

const recentAlertTs = computed(() => {
  const first = alerts.data.value?.[0]
  return first ? fmtClock(first.ts) : '暂无告警'
})
const mediaText = computed(() => {
  const m = media.data.value?.[0]
  if (!m) return '暂无证据记录'
  return `${fmtClock(m.capturedAt || m.created)} · ${m.mediaType || 'other'}`
})
</script>

<style scoped>
.risk-panel {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rp-main {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 10px 0;
  background: rgba(13, 21, 42, 0.55);
  border: 1px solid rgba(96, 150, 255, 0.2);
  border-radius: 4px;
  flex: none;
}
.rp-big {
  font-size: 40px;
  font-weight: 800;
  letter-spacing: 3px;
  line-height: 1.05;
}
.rp-high { color: var(--danger); text-shadow: 0 0 14px rgba(255, 107, 122, 0.35); }
.rp-mid { color: var(--warn); }
.rp-low { color: var(--ok); }
.rp-none { color: var(--text-muted); }
.rp-sub { font-size: var(--fs-label); color: var(--text-body); }
.rp-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 16px;
  padding: 8px 11px;
  background: rgba(13, 21, 42, 0.55);
  border: 1px solid rgba(96, 150, 255, 0.15);
  border-radius: 4px;
  flex: none;
}
.rp-lbl { color: var(--text-label); }
.rp-val { color: var(--text-strong); font-variant-numeric: tabular-nums; font-weight: 600; }
.rp-note { font-size: var(--fs-small); color: var(--text-muted); text-align: center; }
</style>