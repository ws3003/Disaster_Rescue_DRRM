<!-- 中央现场监控：/stream.mjpg 实时画面（后端已画 YOLO/姿态标注框）
     覆盖层：摄像头状态 / fps / 帧序号 / 更新时间 / 人员状态标签 -->
<template>
  <div class="panel video-panel">
    <SectionHeader title="现场实时监控">
      <span class="vp-live" :class="camOnline ? 'vpl-on' : 'vpl-off'">
        <span class="dot"></span>{{ camOnline ? 'LIVE' : 'OFFLINE' }}
      </span>
    </SectionHeader>
    <div class="video-wrap">
      <img :src="frameUrl" class="video-img" alt="live" @error="onFrameError" @load="onFrameLoad" />
      <div v-if="imgError || !camOnline" class="video-ol">
        <div class="ol-title">CAMERA OFFLINE</div>
        <div class="ol-sub">{{ faultText }}</div>
      </div>
      <div class="video-hud">
        <span>fps {{ fpsText }}</span>
        <span>seq {{ frameSeq }}</span>
        <span>更新 {{ tsText }}</span>
      </div>
      <div class="video-tagbar scroll-thin">
        <span v-if="!persons.length" class="tag tag-none">当前帧未检出人员</span>
        <span
          v-for="p in persons"
          :key="String(p.id)"
          class="tag"
          :class="tagCls(p.priority)"
        >
          #{{ String(p.id) }} {{ observeView?.stateLabel(p.state) }} · {{ riskText(p) }}
        </span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { fmtClock } from '../../composables/api/http'
import { useStore } from '../../composables/useStore'
import type { PersonDTO } from '../../composables/adapters/observe'

const { observe } = useStore()
const observeView = computed(() => observe.data.value)
const frameUrl = ref('/api/frame.jpg?t=0')
const imgError = ref(false)
let frameTimer: ReturnType<typeof setTimeout> | undefined
let failures = 0

function scheduleNextFrame(delay: number) {
  if (frameTimer) clearTimeout(frameTimer)
  frameTimer = setTimeout(() => {
    if (typeof document !== 'undefined' && document.hidden) {
      scheduleNextFrame(1000)
      return
    }
    frameUrl.value = `/api/frame.jpg?t=${Date.now()}`
  }, delay)
}

function onFrameLoad() {
  failures = 0
  imgError.value = false
  scheduleNextFrame(250)
}

function onFrameError() {
  failures += 1
  if (failures >= 3) imgError.value = true
  scheduleNextFrame(1200)
}

onBeforeUnmount(() => {
  if (frameTimer) clearTimeout(frameTimer)
})

const camOnline = computed(() => observeView.value?.cameraOnline ?? true)
const faultText = computed(() => observeView.value?.cameraFault || '帧源不可用')
const fpsText = computed(() => (observeView.value?.fps ?? 0).toFixed(1))
const frameSeq = computed(() => observeView.value?.frameSeq ?? 0)
const tsText = computed(() => fmtClock(observeView.value?.ts))
const persons = computed(() => observeView.value?.persons || [])

const riskText = (p: PersonDTO) => (p.risk_score !== null && p.risk_score !== undefined ? p.risk_score!.toFixed(2) : '-')
const tagCls = (priority?: string | null) => {
  if (priority === 'HIGH') return 'tag-high'
  if (priority === 'MEDIUM') return 'tag-mid'
  return 'tag-low'
}
</script>

<style scoped>
.video-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.vp-live {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: var(--fs-small);
  font-weight: 600;
  letter-spacing: 1px;
}
.vp-live .dot { width: 7px; height: 7px; border-radius: 50%; }
.vpl-on { color: var(--ok); }
.vpl-on .dot { background: var(--ok); box-shadow: 0 0 5px rgba(55, 224, 174, 0.8); }
.vpl-off { color: var(--danger); }
.vpl-off .dot { background: var(--danger); box-shadow: 0 0 5px rgba(255, 107, 122, 0.8); }

.video-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  background: #02040a;
  border: 1px solid rgba(96, 150, 255, 0.4);
  border-radius: 4px;
  overflow: hidden;
}
.video-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}
.video-ol {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  background: rgba(4, 7, 14, 0.78);
  pointer-events: none;
}
.ol-title { color: var(--danger); font-size: 22px; font-weight: 700; letter-spacing: 2px; }
.ol-sub { color: #ffd18a; font-size: var(--fs-body); margin-top: 8px; max-width: 90%; text-align: center; }
.video-hud {
  position: absolute;
  left: 8px;
  top: 8px;
  display: flex;
  gap: 10px;
  padding: 5px 12px;
  background: rgba(4, 8, 16, 0.85);
  border: 1px solid rgba(96, 150, 255, 0.3);
  border-radius: 3px;
  font-size: 16px;
  font-weight: 600;
  color: var(--text-body);
  font-variant-numeric: tabular-nums;
}
.video-tagbar {
  position: absolute;
  right: 8px;
  top: 8px;
  max-width: 46%;
  max-height: 74%;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  pointer-events: none;
}
.tag {
  padding: 4px 10px;
  font-size: 15px;
  background: rgba(6, 10, 22, 0.9);
  border: 1px solid rgba(96, 150, 255, 0.25);
  border-left: 3px solid;
  border-radius: 3px;
  white-space: nowrap;
}
.tag-high { color: #ff97a2; border-left-color: var(--danger); }
.tag-mid { color: #ffd18a; border-left-color: var(--warn); }
.tag-low { color: #a9c8f5; border-left-color: var(--info); }
.tag-none { color: var(--text-muted); border-left-color: rgba(96, 150, 255, 0.3); }
</style>