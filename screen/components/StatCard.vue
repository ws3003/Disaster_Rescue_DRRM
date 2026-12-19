<template>
  <div class="stat-card">
    <div class="stat-label">{{ label }}</div>
    <div class="stat-value" :style="valueStyle">
      <span class="stat-num">{{ display }}</span>
      <span v-if="unit" class="stat-unit">{{ unit }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
const props = defineProps<{
  label: string
  value: number | string | null | undefined
  unit?: string
  accent?: boolean
  danger?: boolean
}>()

const display = computed(() => {
  if (props.value === null || props.value === undefined || props.value === '') return '-'
  if (typeof props.value === 'number') return Number(props.value).toLocaleString('zh-CN', { maximumFractionDigits: 1 })
  return String(props.value)
})
const valueStyle = computed(() => {
  if (props.danger) return { color: 'var(--danger)' }
  if (props.accent) return { color: 'var(--ok)' }
  return undefined
})
</script>

<style scoped>
.stat-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  background: rgba(13, 21, 42, 0.55);
  border: 1px solid rgba(96, 150, 255, 0.22);
  border-radius: 4px;
  padding: 8px 4px 9px;
}
.stat-label {
  font-size: var(--fs-label);
  color: var(--text-label);
  white-space: nowrap;
}
.stat-value {
  font-size: var(--fs-value);
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  color: var(--text-value1);
}
.stat-unit {
  font-size: var(--fs-small);
  margin-left: 2px;
  font-weight: 400;
  color: var(--text-muted);
}
</style>