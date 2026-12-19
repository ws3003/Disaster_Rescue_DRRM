<!-- 最新告警：真实 /api/alerts（严重置顶，无闪烁动画；钉钉送达标记） -->
<template>
  <div class="panel alarm-list">
    <SectionHeader title="最新告警">
      <span class="al-count">{{ items.length }} 条</span>
    </SectionHeader>
    <div class="al-content scroll-thin">
      <div v-if="!items.length" class="al-empty">
        {{ loaded ? '暂无告警记录' : '加载中…' }}
      </div>
      <div v-for="a in shown" :key="a.key" class="al-item" :class="{ 'al-item-high': a.level === 0 }">
        <div class="al-top">
          <span class="al-source">{{ a.source === 'person' ? '人员' : '环境' }}</span>
          <span class="al-title">{{ a.title }}</span>
          <span class="sev-chip" :class="sevCls(a)">{{ sevText(a) }}</span>
        </div>
        <div class="al-foot">
          <span>{{ fmtClock(a.ts) }}</span>
          <span class="al-sub">{{ a.sub }}</span>
          <span v-if="a.status" class="al-status">{{ a.status === 'active' ? '告警中' : '已恢复' }}</span>
          <span v-if="a.echo === true" class="al-echo">钉钉✓</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { fmtClock } from '../../composables/api/http'
import type { AlertItem } from '../../composables/adapters/alerts'
import { useStore } from '../../composables/useStore'

const props = defineProps<{ max?: number }>()
const store = useStore()
const items = computed(() => store.alerts.data.value || [])
const shown = computed(() => (props.max ? items.value.slice(0, props.max) : items.value.slice(0, 40)))
const loaded = computed(() => store.alerts.loaded.value)

const sevText = (a: AlertItem) => (a.level === 0 ? '高' : a.level === 1 ? '中' : '低')
const sevCls = (a: AlertItem) => (a.level === 0 ? 'sev-high' : a.level === 1 ? 'sev-mid' : 'sev-ok')
</script>

<style scoped>
.alarm-list {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.al-count { font-size: var(--fs-label); color: var(--ok); }
.al-content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.al-empty { color: var(--text-muted); font-size: var(--fs-label); padding: 8px 4px; }
.al-item {
  border-left: 4px solid rgba(90, 168, 255, 0.5);
  background: rgba(13, 21, 42, 0.55);
  border-radius: 4px;
  border-top-right-radius: 4px;
  border-bottom-right-radius: 4px;
  padding: 8px 11px;
  line-height: 1.3;
}
.al-item-high {
  border-left-color: var(--danger);
  background: linear-gradient(90deg, rgba(255, 107, 122, 0.16), rgba(13, 21, 42, 0.4));
}
.al-top {
  display: flex;
  align-items: center;
  gap: 9px;
}
.al-source {
  flex: none;
  font-size: 13px;
  color: var(--text-label);
  background: rgba(90, 168, 255, 0.16);
  border: 1px solid rgba(90, 168, 255, 0.35);
  border-radius: 3px;
  padding: 2px 8px;
}
.al-title {
  flex: 1;
  font-size: 17px;
  font-weight: 700;
  color: var(--text-strong);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.al-foot {
  display: flex;
  gap: 10px;
  align-items: baseline;
  font-size: 15px;
  color: var(--text-muted);
  margin-top: 4px;
}
.al-sub {
  flex: 1;
  color: var(--text-body);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.al-status { color: var(--warn); }
.al-echo { color: var(--ok); font-weight: 600; }
</style>