<!-- 左侧人员状态统计：总数/风险概览 + 状态构成环形图 + 当前帧人员列表 -->
<template>
  <div class="panel person-stats">
    <SectionHeader title="人员状态统计">
      <span class="ps-total">{{ view?.total ?? '-' }} 人在场</span>
    </SectionHeader>
    <div class="ps-grid">
      <StatCard label="当前人员" :value="view?.total" accent />
      <StatCard label="最高风险" :value="topRiskScore" :danger="!!view?.topRisk" />
      <StatCard label="跌倒人数" :value="view?.byState['Fall'] || 0" danger />
      <StatCard label="挥手求助" :value="view?.byState['Help-Waving'] || 0" accent />
    </div>
    <div class="ps-pie">
      <EChart :option="pieOption" height="100%" />
    </div>
    <div class="ps-list scroll-thin">
      <div v-if="!persons.length" class="ps-empty">当前帧未检出人员</div>
      <div v-for="p in persons" :key="String(p.id)" class="ps-item">
        <span class="ps-id">#{{ String(p.id) }}</span>
        <span class="ps-state">{{ view?.stateLabel(p.state) }}</span>
        <span class="ps-pri" :class="priCls(p.priority)">{{ p.priority || '-' }}</span>
        <span class="ps-risk">{{ riskText(p) }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useStore } from '../../composables/useStore'
import { useStatePieOption } from '../../composables/charts/useStatePie'
import type { PersonDTO } from '../../composables/adapters/observe'

const { observe } = useStore()
const view = computed(() => observe.data.value)
const persons = computed(() => view.value?.persons || [])
const topRiskScore = computed(() =>
  view.value?.topRisk?.risk_score !== undefined && view.value?.topRisk?.risk_score !== null
    ? Number(view.value.topRisk.risk_score).toFixed(2)
    : '-',
)
const pieOption = computed(() => useStatePieOption(view.value))
const riskText = (p: PersonDTO) => (p.risk_score !== undefined && p.risk_score !== null ? p.risk_score.toFixed(2) : '-')
const priCls = (pr?: string | null) => (pr === 'HIGH' ? 'pri-high' : pr === 'MEDIUM' ? 'pri-mid' : 'pri-low')
</script>

<style scoped>
.person-stats {
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
}
.ps-total { font-size: 15px; font-weight: 600; color: var(--ok); }
.ps-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  flex: none;
}
.ps-pie {
  flex: 1.5 1 auto;   /* 扇形图弹性增长，放大图表面积 */
  min-height: 230px;
  background: rgba(6, 10, 22, 0.35);
  border: 1px solid rgba(96, 150, 255, 0.18);
  border-radius: 4px;
}
.ps-list {
  flex: 0.85 1 0;   /* 列表略收，让扇形图获得更多纵向空间 */
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.ps-empty { color: var(--text-muted); font-size: var(--fs-label); padding: 6px 4px; }
.ps-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-body);
  line-height: 1.3;
  padding: 6px 9px;
  background: rgba(13, 21, 42, 0.55);
  border: 1px solid rgba(96, 150, 255, 0.15);
  border-radius: 3px;
}
.ps-id { color: var(--text-muted); min-width: 42px; font-variant-numeric: tabular-nums; }
.ps-state { flex: 1; color: var(--text-strong); font-weight: 600; }
.ps-pri { padding: 2px 8px; font-size: 13px; border-radius: 3px; font-weight: 600; }
.pri-high { background: rgba(255, 107, 122, 0.2); color: #ff97a2; }
.pri-mid { background: rgba(255, 190, 85, 0.18); color: #ffd18a; }
.pri-low { background: rgba(90, 168, 255, 0.18); color: #a9c8f5; }
.ps-risk {
  min-width: 52px;
  text-align: right;
  color: var(--ok);
  font-variant-numeric: tabular-nums;
  font-weight: 700;
}
</style>