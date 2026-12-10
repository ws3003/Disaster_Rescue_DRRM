<!-- 顶部状态栏风扇开关：经 /api/fan 代理控制树莓派 GPIO27（L298N） -->
<template>
  <button
    class="fan-btn"
    :class="{ 'fan-on': on, 'fan-na': !available }"
    :disabled="!available || busy"
    :title="error || 'L298N / GPIO27'"
    @click="toggle"
  >
    <span class="fan-dot"></span>
    <span>风扇 {{ label }}</span>
  </button>
</template>

<script setup lang="ts">
type FanStatus = {
  ok?: boolean
  available?: boolean
  on?: boolean
  pin?: number
  error?: string | null
}

const available = ref(false)
const on = ref(false)
const busy = ref(false)
const error = ref('')

let timer: ReturnType<typeof setInterval> | undefined

const label = computed(() => (!available.value ? '不可用' : on.value ? '开' : '关'))

async function applyResponse(res: Response) {
  if (res.status === 401) {
    if (typeof window !== 'undefined') window.location.assign('/login.html')
    return
  }
  const data = (await res.json().catch(() => null)) as FanStatus | null
  if (!data) {
    available.value = false
    error.value = `HTTP ${res.status}`
    return
  }
  available.value = !!data.available
  on.value = !!data.on
  error.value = data.error || ''
}

async function refresh() {
  try {
    const res = await fetch('/api/fan', { cache: 'no-store' })
    await applyResponse(res)
  } catch (exc) {
    available.value = false
    error.value = exc instanceof Error ? exc.message : String(exc)
  }
}

async function toggle() {
  if (!available.value || busy.value) return
  busy.value = true
  try {
    const res = await fetch('/api/fan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ on: !on.value }),
    })
    await applyResponse(res)
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : String(exc)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  refresh()
  timer = setInterval(refresh, 5000)
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})
</script>

<style scoped>
.fan-btn {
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
  cursor: pointer;
  white-space: nowrap;
}
.fan-btn:hover:not(:disabled) { color: var(--text-strong); border-color: var(--info); }
.fan-btn:disabled { opacity: 0.55; cursor: not-allowed; }
.fan-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--text-muted);
  flex: none;
}
.fan-on { color: #7cecc9; border-color: rgba(55, 224, 174, 0.45); }
.fan-on .fan-dot { background: var(--ok); box-shadow: 0 0 5px rgba(55, 224, 174, 0.8); }
.fan-na { color: #ffd18a; border-color: rgba(255, 190, 85, 0.45); }

@media (max-width: 1679px) {
  .fan-btn { padding: 3px 8px; font-size: 12.5px; gap: 4px; }
  .fan-dot { width: 6px; height: 6px; }
}
</style>
