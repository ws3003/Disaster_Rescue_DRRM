<!-- 右侧环境监测：当前温度/湿度 + E7 高温告警档位 + 温度趋势（DS18B20 真实数据） -->
<template>
  <div class="panel env-monitor">
    <SectionHeader title="环境监测 · E7 高温告警">
      <span class="em-chip-badge" :class="chipCls">{{ ALARM_LEVEL_TEXT[lvl] }}</span>
    </SectionHeader>
    <div class="em-top">
      <StatCard label="当前温度" :value="tempText" unit="℃" :danger="lvl === 'L1' || lvl === 'L2'" :accent="lvl === 'NORMAL'" />
      <StatCard label="当前湿度" :value="humText" unit="%" />
    </div>
    <div class="em-trend">
      <EChart :option="trendOption" height="100%" />
    </div>
    <div class="em-foot">
      <span v-if="sensorCfg?.temperatureThreshold != null">1级阈值 {{ fmtNum(sensorCfg.temperatureThreshold, 1) }} ℃</span>
      <span v-if="sensorCfg?.level2Threshold != null">2级阈值 {{ fmtNum(sensorCfg.level2Threshold, 1) }} ℃</span>
      <span>DS18B20 {{ sensorStatusText }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { fmtNum } from '../../composables/api/http'
import { alarmLevel, ALARM_LEVEL_TEXT, type AlarmLevel } from '../../composables/adapters/sensor'
import { useTempTrendOption } from '../../composables/charts/useTempTrend'
import { useStore } from '../../composables/useStore'

const { readings, sensor, system } = useStore()
const tempText = computed(() => (readings.data.value?.latest ? fmtNum(readings.data.value.latest.temperature, 1) : '-'))
const humText = computed(() => (readings.data.value?.latest ? fmtNum(readings.data.value.latest.humidity, 0) : '-'))
const trendOption = computed(() => useTempTrendOption(readings.data.value, sensor.data.value))
const lvl = computed<AlarmLevel>(() =>
  alarmLevel(readings.data.value?.latest?.temperature ?? null, sensor.data.value),
)
const chipCls = computed(() => (lvl.value === 'L2' ? 'sev-high' : lvl.value === 'L1' ? 'sev-warn' : lvl.value === 'WARN' ? 'sev-mid' : 'sev-ok'))
const sensorCfg = computed(() => sensor.data.value)
const sensorStatusText = computed(() => {
  const s = system.data.value?.ds18b20Status
  if (!s) return '读取中'
  return s === 'online' ? '在线' : s === 'fault' ? '故障' : s
})
</script>

<style scoped>
.env-monitor {
  flex: 1.15;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.em-chip-badge {
  margin-left: auto;
  padding: 3px 12px;
  border-radius: 3px;
  font-size: 15px;
  font-weight: 600;
}
.em-top {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));   /* 两卡等宽、窄窗不横向溢出 */
  gap: 6px;
  flex: none;
}
.em-trend {
  flex: 1;
  min-height: 220px;   /* 趋势图放大 */
  background: rgba(6, 10, 22, 0.4);
  border: 1px solid rgba(96, 150, 255, 0.2);
  border-radius: 4px;
}
.em-foot {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;   /* 阈值说明允许换行，不遮挡读数 */
  row-gap: 2px;
  font-size: 14px;   /* 阈值/状态说明 13→14 */
  color: var(--text-muted);
  gap: 8px;
  flex: none;
}

/* A：温湿度读数放大且不重叠（仅本面板；不改共享 StatCard） */
.env-monitor :deep(.em-top .stat-value) {
  line-height: 1.3;          /* 原 line-height:1 造成的大字号文本盒重叠 */
  white-space: nowrap;       /* 数值+单位保持同一行 */
  font-size: 30px;           /* 常规窗口 26→30 */
}
@media (min-width: 1680px) {
  .env-monitor :deep(.em-top .stat-value) { font-size: 34px; } /* 全屏 30→34 */
}
</style>