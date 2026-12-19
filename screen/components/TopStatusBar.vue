<!-- 顶部状态栏：系统名 / 摄像头 / 树莓派 / 云端推理 / 检测模式 / 帧率 / 时间 / 全屏 -->
<template>
  <header class="top-bar">
    <div class="tb-left">
      <div class="tb-title">灾害现场智能监测与救援辅助系统</div>
      <div class="tb-sub">Disaster Rescue DRRM · 现场监测与救援辅助大屏 v2</div>
    </div>
    <div class="tb-chips">
      <span class="chip" :class="camOnline ? 'chip-ok' : 'chip-bad'"><span class="chip-dot" :class="camOnline ? 'dot-ok' : 'dot-bad'"></span>摄像头 {{ camOnline ? '在线' : '离线' }}</span>
      <span class="chip" :class="cloudOn ? 'chip-ok' : 'chip-warn'"><span class="chip-dot" :class="cloudOn ? 'dot-ok' : 'dot-warn'"></span>云端推理 {{ cloudOn ? '开启' : '兜底' }}</span>
      <span class="chip" :class="mcuOk ? 'chip-ok' : 'chip-warn'"><span class="chip-dot" :class="mcuOk ? 'dot-ok' : 'dot-warn'"></span>树莓派 {{ mcuOk ? '运行中' : '等待帧' }}</span>
      <span class="chip"><span class="chip-dot dot-info"></span>检测模式 {{ srcText }}</span>
      <span class="chip"><span class="chip-dot dot-info"></span>帧率 {{ fpsText }} fps</span>
      <span v-if="highRiskCount > 0" class="chip chip-bad"><span class="chip-dot dot-bad"></span>高危告警 {{ highRiskCount }}</span>
    </div>
    <div class="tb-right">
      <FanButton />
      <span class="clock">{{ clockText }}</span>
      <button class="fs-btn" @click="toggleFull">全屏</button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { useStore } from '../composables/useStore'

const { system, observe, alerts } = useStore()

// 高危告警数量徽标：仅视觉，无声音/通知/动画（level===0 由 alerts 适配器按 severity 映射）
const highRiskCount = computed(() => (alerts.data.value || []).filter((a) => a.level === 0).length)

const now = ref(new Date())
let timer: ReturnType<typeof setInterval> | undefined
if (typeof window !== 'undefined') {
  timer = setInterval(() => {
    now.value = new Date()
  }, 1000)
}
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})

const MODE_LABEL: Record<string, string> = { real: '实拍', demo: '演示', offline: '离线' }
const srcText = computed(() => {
  const s = system.data.value?.source || observe.data.value?.source || '-'
  return MODE_LABEL[s] || s
})
const fpsText = computed(() => (observe.data.value?.fps ?? system.data.value?.fps ?? 0).toFixed(1))
const camOnline = computed(() => observe.data.value?.cameraOnline ?? !!system.data.value?.hasFrame)
const cloudOn = computed(() => !!system.data.value?.cloudEnabled)
const mcuOk = computed(() => {
  const s = system.data.value
  if (!s) return true
  return !s.source || s.source !== 'offline'
})
const clockText = computed(() =>
  now.value.toLocaleString('zh-CN', { hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }),
)

const toggleFull = () => {
  if (document.fullscreenElement) {
    document.exitFullscreen?.().catch(() => {})
  } else {
    document.documentElement.requestFullscreen?.().catch(() => {})
  }
}
</script>

<style scoped>
.top-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 9px 18px;
  background: rgba(9, 14, 30, 0.92);
  border-bottom: 1px solid rgba(96, 150, 255, 0.3);
  box-shadow: 0 3px 14px rgba(0, 0, 0, 0.4);
  flex: none;
}
.tb-left { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.tb-title {
  font-size: var(--fs-h1);
  font-weight: 700;
  color: var(--text-strong);
  letter-spacing: 1.5px;
  background: linear-gradient(90deg, #eaf2ff 0%, #9cc4ff 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.tb-sub { font-size: var(--fs-small); color: var(--text-muted); letter-spacing: 0.5px; }
.tb-chips { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; }
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  font-size: 15px;
  font-weight: 500;
  color: var(--text-body);
  background: rgba(15, 24, 46, 0.85);
  border: 1px solid rgba(96, 150, 255, 0.3);
  border-radius: 4px;
  white-space: nowrap;
}
.chip-dot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
.dot-ok { background: var(--ok); box-shadow: 0 0 5px rgba(55, 224, 174, 0.8); }
.dot-warn { background: var(--warn); box-shadow: 0 0 5px rgba(255, 190, 85, 0.7); }
.dot-bad { background: var(--danger); box-shadow: 0 0 5px rgba(255, 107, 122, 0.7); }
.dot-info { background: var(--info); box-shadow: 0 0 5px rgba(90, 168, 255, 0.6); }
.chip-ok { color: #7cecc9; border-color: rgba(55, 224, 174, 0.45); }
.chip-warn { color: #ffd18a; border-color: rgba(255, 190, 85, 0.45); }
.chip-bad { color: #ff97a2; border-color: rgba(255, 107, 122, 0.45); }
.tb-right { display: flex; align-items: center; gap: 10px; }
.clock {
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.5px;
  font-variant-numeric: tabular-nums;
  color: var(--text-strong);
}
.fs-btn {
  border: 1px solid rgba(96, 150, 255, 0.4);
  background: rgba(15, 24, 46, 0.85);
  color: var(--text-body);
  font-size: var(--fs-label);
  padding: 4px 14px;
  border-radius: 4px;
  cursor: pointer;
}
.fs-btn:hover { color: var(--text-strong); border-color: var(--info); }

/* 窄窗口（笔记本/小屏）：收紧标题与状态徽标，避免顶栏换行把主内容顶下去 */
@media (max-width: 1679px) {
  .top-bar { gap: 10px; padding: 7px 12px; }
  .tb-title { font-size: 20px; letter-spacing: 0.5px; white-space: nowrap; }
  .tb-sub { display: none; }
  .tb-chips { gap: 6px; flex-wrap: nowrap; }
  .chip { padding: 3px 8px; font-size: 12.5px; gap: 4px; }
  .chip-dot { width: 6px; height: 6px; }
  .clock { font-size: 16px; }
}
</style>