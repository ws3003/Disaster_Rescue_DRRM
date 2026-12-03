/* 数据适配层 —— 单例轮询器。
 *
 * 关键约束（对齐现有 screen.js 的负载画像，不给后端加压）：
 *   /api/observe 1s · /api/alerts 3s · /api/readings 5s · /api/system 10s
 *   /api/disposition /api/history 10s · /api/media 15s · /api/sensor 30s
 * 组件全部读取同一份单例状态（key 去重），不会因多个组件引用而重复请求。
 */
import { ref, type Ref } from 'vue'
import { fetchJSON } from './http'

export interface PollState<T> {
  data: Ref<T | null>
  error: Ref<string | null>
  loaded: Ref<boolean>
}

const registry = new Map<string, PollState<unknown>>()

export function usePoll<T>(
  key: string,
  url: string | (() => string),
  intervalMs: number,
  transform?: (raw: any) => T | Promise<T>,
): PollState<T> {
  let st = registry.get(key) as PollState<T> | undefined
  if (!st) {
    st = createPoll<T>(typeof url === 'function' ? url : () => url, intervalMs, transform)
    registry.set(key, st)
  }
  return st
}

function createPoll<T>(
  url: () => string,
  intervalMs: number,
  transform?: (raw: any) => T | Promise<T>,
): PollState<T> {
  const state: PollState<T> = {
    data: ref(null),
    error: ref(null),
    loaded: ref(false),
  }
  let running = false

  const tick = async () => {
    if (running) return
    running = true
    try {
      const raw = await fetchJSON(url())
      state.data.value = transform ? await transform(raw) : (raw as T)
      state.error.value = null
    } catch (e: any) {
      state.error.value = e?.message || String(e)
    } finally {
      running = false
      state.loaded.value = true
    }
  }

  // ssr:false —— 组件只在浏览器执行；仍做守卫保证安全
  if (typeof window !== 'undefined') {
    void tick()
    window.setInterval(tick, intervalMs)
  }
  return state
}