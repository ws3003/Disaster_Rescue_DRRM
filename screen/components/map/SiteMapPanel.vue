<!-- 监测区域态势地图：真实灾害航拍影像作为现场背景，叠加监测点与实时统计。
     影像来源：FEMA / Public Domain（灾后航拍，示意位置）；未接入 GPS 定位，不伪造经纬度。
     人员数/高危数/摄像在线状态来自真实 /api/observe 与 /api/alerts。 -->
<template>
  <div class="panel map-panel">
    <SectionHeader title="监测区域 · 现场态势">
      <span class="mp-badge">真实航拍</span>
    </SectionHeader>

    <div class="mp-wrap">
      <div class="mp-bg" :style="{ backgroundImage: `url(${mapBg})` }"></div>
      <div class="mp-tint"></div>
      <div class="mp-grid"></div>
      <div class="mp-scan"></div>

      <div class="mp-chips">
        <span class="mp-chip"><b>{{ persons }}</b> 在场人员</span>
        <span class="mp-chip" :class="{ bad: highAlerts > 0 }"><b>{{ highAlerts }}</b> 高危告警</span>
        <span class="mp-chip"><b>{{ cameraOnline ? '在线' : '离线' }}</b> 摄像头</span>
      </div>

      <div class="mp-site" :class="{ warn: highAlerts > 0 }">
        <span class="mp-ring r1"></span>
        <span class="mp-ring r2"></span>
        <span class="mp-dot"></span>
        <span class="mp-label">灾害现场 · 监测点</span>
      </div>

      <div class="mp-foot">SITE-01 · 灾害现场航拍影像（示意位置）· 来源 FEMA / Public Domain</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import mapBg from '~/assets/imgs/disaster_map.jpg'
import { useStore } from '../../composables/useStore'

const store = useStore()
const observe = computed(() => store.observe.data.value)
const alerts = computed(() => store.alerts.data.value || [])

const persons = computed(() => observe.value?.persons?.length ?? 0)
const cameraOnline = computed(() => observe.value?.cameraOnline ?? true)
const highAlerts = computed(() => alerts.value.filter((a) => a.level === 0).length)
</script>

<style scoped>
.map-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.mp-badge {
  margin-left: auto;
  font-size: var(--fs-small);
  color: var(--text-label);
  border: 1px solid rgba(96, 150, 255, 0.35);
  border-radius: 3px;
  padding: 1px 8px;
}

.mp-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border: 1px solid rgba(96, 150, 255, 0.4);
  border-radius: 4px;
  background: #02040a;
}
.mp-bg {
  position: absolute;
  inset: 0;
  background-size: cover;
  background-position: center;
  filter: saturate(0.92) brightness(1.02) contrast(1.06);
  opacity: 1;
}
.mp-tint {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(ellipse at 50% 55%, rgba(6, 18, 36, 0.12) 0%, rgba(4, 8, 18, 0.62) 82%),
    linear-gradient(180deg, rgba(4, 9, 20, 0.5) 0%, rgba(4, 9, 20, 0.12) 42%, rgba(3, 7, 16, 0.68) 100%);
}
.mp-grid {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(90, 168, 255, 0.05) 1px, transparent 1px),
    linear-gradient(90deg, rgba(90, 168, 255, 0.05) 1px, transparent 1px);
  background-size: 46px 46px;
  -webkit-mask-image: radial-gradient(ellipse at 50% 55%, #000 0%, transparent 78%);
  mask-image: radial-gradient(ellipse at 50% 55%, #000 0%, transparent 78%);
}
.mp-scan {
  position: absolute;
  left: 0;
  right: 0;
  height: 46%;
  top: -46%;
  background: linear-gradient(180deg, transparent 0%, rgba(90, 168, 255, 0.06) 60%, rgba(120, 200, 255, 0.22) 100%);
  animation: mp-scan 7s linear infinite;
  pointer-events: none;
}
@keyframes mp-scan {
  0% { transform: translateY(0); }
  100% { transform: translateY(320%); }
}

.mp-chips {
  position: absolute;
  left: 10px;
  top: 10px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.mp-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 3px;
  border: 1px solid rgba(96, 150, 255, 0.3);
  background: rgba(4, 9, 20, 0.78);
  color: var(--text-label);
  font-size: var(--fs-small);
  white-space: nowrap;
}
.mp-chip b {
  font-size: 17px;
  color: var(--text-value1);
  font-variant-numeric: tabular-nums;
}
.mp-chip.bad b {
  color: #ff97a2;
}

.mp-site {
  position: absolute;
  left: 50%;
  top: 54%;
  transform: translate(-50%, -50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 7px;
}
.mp-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #41dca6;
  box-shadow: 0 0 10px rgba(65, 220, 166, 0.95);
  z-index: 2;
}
.mp-site.warn .mp-dot {
  background: #ff6b7a;
  box-shadow: 0 0 10px rgba(255, 107, 122, 0.95);
}
.mp-ring {
  position: absolute;
  left: 50%;
  top: 6px;
  width: 20px;
  height: 20px;
  margin-left: -10px;
  border: 1px solid rgba(65, 220, 166, 0.55);
  border-radius: 50%;
  animation: mp-pulse 2.4s ease-out infinite;
}
.mp-site.warn .mp-ring {
  border-color: rgba(255, 107, 122, 0.6);
}
.mp-ring.r2 { animation-delay: 1.2s; }
@keyframes mp-pulse {
  0% { transform: scale(0.8); opacity: 0.9; }
  100% { transform: scale(4.2); opacity: 0; }
}
.mp-label {
  margin-top: 16px;
  padding: 3px 10px;
  border-radius: 3px;
  border: 1px solid rgba(96, 150, 255, 0.35);
  background: rgba(4, 9, 20, 0.85);
  color: var(--text-strong);
  font-size: var(--fs-label);
  white-space: nowrap;
}
.mp-foot {
  position: absolute;
  right: 10px;
  bottom: 8px;
  max-width: 78%;
  text-align: right;
  font-size: 11.5px;
  color: rgba(180, 200, 238, 0.82);
  background: rgba(4, 9, 20, 0.62);
  padding: 2px 8px;
  border-radius: 3px;
}
</style>
