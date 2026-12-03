<!-- 视频证据（E8）：/api/media 列表，图片/视频缩略 + 会话保护播放地址 -->
<template>
  <div class="panel ev-panel">
    <SectionHeader title="视频证据 · E8">
      <span class="ev-count">{{ items.length }} 条</span>
    </SectionHeader>
    <div class="ev-grid scroll-thin">
      <div v-if="!items.length" class="ev-empty">
        {{ mediaLoaded ? '暂无证据记录' : '加载中…' }}
      </div>
      <div v-for="m in shown" :key="m.key" class="ev-card">
        <div class="ev-media">
          <template v-if="isImage(m.mediaType)">
            <img v-if="!imgErr[m.key]" :src="m.fileUrl" :alt="m.key" loading="lazy" class="ev-thumb" title="点击查看大图" @click="openLb(m)" @error="markThumbErr(m.key)" />
            <div v-else class="ev-ph">图片加载失败</div>
          </template>
          <video v-else-if="isVideo(m.mediaType)" :src="m.fileUrl" controls preload="metadata" />
          <div v-else class="ev-ph">{{ m.mediaType || 'other' }}</div>
        </div>
        <div class="ev-meta">
          <span class="ev-src">{{ m.source }}</span>
          <span class="ev-time">{{ fmtClock(m.capturedAt || m.created) }}</span>
          <span class="ev-upload" :class="m.uploadStatus === 'success' ? 'ev-ok' : 'ev-wait'">
            {{ m.uploadStatus === 'success' ? '已上传' : m.status === 'success' ? '本地' : m.status || '-' }}
          </span>
        </div>
      </div>

      <!-- 证据图片放大层：仅图片放大；点击遮罩空白 / Esc / 关闭按钮关闭 -->
      <div v-if="active" class="ev-lb" @click.self="closeLb">
        <div class="ev-lb-card">
          <button type="button" class="ev-lb-close" @click="closeLb" title="关闭">✕</button>
          <img v-if="!bigErr" :src="active.fileUrl" alt="证据大图" class="ev-lb-img" @error="onBigErr" @load="bigErr = false" />
          <div v-else class="ev-lb-err">图片加载失败</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { fmtClock } from '../../composables/api/http'
import type { MediaItem } from '../../composables/adapters/media'
import { useStore } from '../../composables/useStore'

const props = defineProps<{ max?: number }>()
const store = useStore()
const items = computed(() => store.media.data.value || [])
const shown = computed(() => (props.max ? items.value.slice(0, props.max) : items.value))
const mediaLoaded = computed(() => store.media.loaded.value)

const isImage = (t: string) => /image|jpg|jpeg|png|gif|webp/i.test(t)
const isVideo = (t: string) => /video|mp4|avi|mov|mkv|webm/i.test(t)

// ---- 证据图片放大：仅图片缩略图触发；视频维持内嵌播放 ----
const imgErr = reactive<Record<string, boolean>>({}) // 每媒体项独立失败态（key=media_id）
const active = ref<MediaItem | null>(null)          // 当前放大的媒体项
const bigErr = ref(false)                           // 大图加载失败态；随 open 重置，单项隔离

const markThumbErr = (key: string) => {
  imgErr[key] = true
}
const openLb = (m: MediaItem) => {
  active.value = m
  bigErr.value = false
}
const closeLb = () => {
  active.value = null
  bigErr.value = false
}
const onBigErr = () => {
  bigErr.value = true
}

// Esc 关闭：挂载时注册、卸载时清理
function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && active.value) closeLb()
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<style scoped>
.ev-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.ev-count { font-size: var(--fs-label); color: var(--ok); }
.ev-grid {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(126px, 1fr));
  gap: 7px;
  align-content: start;
}
.ev-empty { color: var(--text-muted); font-size: var(--fs-label); padding: 8px 4px; grid-column: 1 / -1; }
.ev-card {
  background: rgba(13, 21, 42, 0.55);
  border: 1px solid rgba(96, 150, 255, 0.2);
  border-radius: 4px;
  padding: 5px;
}
.ev-media {
  height: 88px;
  background: #02040a;
  border-radius: 3px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.ev-media img,
.ev-media video { width: 100%; height: 100%; object-fit: cover; }
.ev-ph { color: var(--text-muted); font-size: var(--fs-small); }
.ev-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  row-gap: 3px;
  gap: 6px;
  font-size: 15px;
  line-height: 1.3;
  margin-top: 5px;
}
.ev-src { color: var(--text-label); white-space: nowrap; }
.ev-time { color: var(--text-muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.ev-upload { color: var(--text-muted); white-space: nowrap; }
.ev-upload { color: var(--text-muted); }
.ev-ok { color: var(--ok); }
.ev-wait { color: var(--warn); }
.ev-thumb { cursor: pointer; }

/* 证据图片放大层 */
.ev-lb {
  position: fixed;
  inset: 0;
  z-index: 1200;
  background: rgba(3, 6, 14, 0.85);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px;
}
.ev-lb-card { position: relative; max-width: 90vw; }
.ev-lb-img {
  max-width: 86vw;
  max-height: 78vh;
  object-fit: contain;
  border: 1px solid rgba(96, 150, 255, 0.4);
  border-radius: 4px;
  background: #02040a;
}
.ev-lb-close {
  position: absolute;
  top: -34px;
  right: -6px;
  width: 28px;
  height: 28px;
  border: 1px solid rgba(96, 150, 255, 0.4);
  background: rgba(13, 21, 42, 0.9);
  color: var(--text-body);
  font-size: 14px;
  line-height: 1;
  border-radius: 4px;
  cursor: pointer;
}
.ev-lb-close:hover { color: var(--text-strong); }
.ev-lb-err { color: var(--warn); font-size: var(--fs-body); padding: 30px; }
</style>