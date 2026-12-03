// screen/composables/speech.ts —— 语音问答能力（前端）
//
// 1) useMicRecorder : 麦克风录音（MediaRecorder，沿用 webui/static/voice.js 的上传协议：
//    audio/webm 优先、audio/mp4 兜底；点击启动、绝不自动监听；取消与停止有明确区分；
//    组件卸载/切页立即释放设备与计时器）。
// 2) useTtsPlayer   : AI 回复自动播报（复用 /api/assistant 返回的真实 audio_url）：
//    单例 Audio，替换式播放（不排队不重叠）；暂停/继续/停止；首个“启用语音播报”手势解锁；
//    audio_url 缺失/失败时用浏览器 speechSynthesis 朗读同一份真实 answer 文本，再失败仅文字。
//
// 约束：不修改任何后端/接口；音频仅发送给项目已配置的 ASR/TTS 服务；不朗读 mock/占位文本。

import { onBeforeUnmount, ref } from 'vue'

/* ------------------------------------------------------------------ */
/* 麦克风录音                                                           */
/* ------------------------------------------------------------------ */

export type MicPhase = 'idle' | 'requesting' | 'listening' | 'processing' | 'error'

export type MicAudioHandler = (blob: Blob, ext: string) => Promise<void>

const MAX_REC_SECONDS = 10

export type MicErrorKind = 'none' | 'denied' | 'no-device' | 'unsupported' | 'insecure' | 'other'

function micErrorOf(err: unknown): { kind: MicErrorKind; text: string } {
  const name = (err && (err as { name?: string }).name) || ''
  // 用户明确拒绝 / 浏览器网站级阻止
  if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
    return {
      kind: 'denied',
      text: '麦克风权限被拒绝。请在浏览器地址栏的网站权限设置中允许本网站使用麦克风，然后点击“重试”；你仍可使用文字输入。',
    }
  }
  // 没有可用设备 / 约束无法满足
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError') {
    return {
      kind: 'no-device',
      text: '没有可用麦克风设备。请连接麦克风后点击“重试”；你仍可使用文字输入。',
    }
  }
  // 设备被占用 / 读取中断
  if (name === 'NotReadableError' || name === 'AbortError') {
    return {
      kind: 'other',
      text: '麦克风被系统或其他应用占用，请关闭占用后点击“重试”；你仍可使用文字输入。',
    }
  }
  // 安全上下文不满足（http 非本机）
  if (name === 'SecurityError') {
    return {
      kind: 'insecure',
      text: '当前运行环境不支持麦克风访问。请使用 HTTPS，或在本机 http://127.0.0.1 打开页面后重试；你仍可使用文字输入。',
    }
  }
  return {
    kind: name === 'TypeError' ? 'unsupported' : 'other',
    text: '无法访问麦克风，请点击“重试”；你仍可使用文字输入。',
  }
}

/** 把 WebAudio 采集的 32 位浮点 PCM(单声道)线性重采样到 16kHz 并编码为 WAV(Blob)。
 *  适用于 WebKitGTK(MediaRecorder/GStreamer 在部分环境录不出数据)——纯 WebAudio，
 *  不依赖 MediaRecorder/muxer。 */
function encodeWav16kMono(pcm: Float32Array, sampleRate: number): Blob {
  const TARGET = 16000
  let out: Float32Array
  if (sampleRate === TARGET || pcm.length === 0) {
    out = pcm
  } else {
    const n = Math.max(1, Math.floor((pcm.length / sampleRate) * TARGET))
    const step = sampleRate / TARGET // 源采样/目标采样
    out = new Float32Array(n)
    for (let i = 0; i < n; i++) {
      const t = i * step
      const i0 = Math.min(pcm.length - 1, Math.max(0, Math.floor(t)))
      const i1 = Math.min(pcm.length - 1, i0 + 1)
      const frac = t - i0
      out[i] = pcm[i0] * (1 - frac) + pcm[i1] * frac
    }
  }
  const bytes = new Uint8Array(44 + out.length * 2)
  const view = new DataView(bytes.buffer)
  const put = (o: number, s: string) => { for (let i = 0; i < s.length; i++) view.setUint8(o + i, s.charCodeAt(i)) }
  put(0, 'RIFF'); view.setUint32(4, 36 + out.length * 2, true); put(8, 'WAVE'); put(12, 'fmt ')
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
  view.setUint32(24, TARGET, true); view.setUint32(28, TARGET * 2, true)
  view.setUint16(32, 2, true); view.setUint16(34, 16, true)
  put(36, 'data'); view.setUint32(40, out.length * 2, true)
  for (let i = 0; i < out.length; i++) {
    const s = Math.max(-1, Math.min(1, out[i]))
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  return new Blob([bytes], { type: 'audio/wav' })
}

export function useMicRecorder(onAudio: MicAudioHandler) {
  const phase = ref<MicPhase>('idle')
  const error = ref('')
  const errorKind = ref<MicErrorKind>('none')
  const seconds = ref(0)

  /** 每次点击即时判定（不缓存全局能力，权限/引擎能力可能随时变化） */
  function checkSupported(): boolean {
    const AC = window.AudioContext || (window as any).webkitAudioContext
    if (!AC) return false
    if (typeof navigator === 'undefined' || !navigator.mediaDevices) return false
    return typeof navigator.mediaDevices.getUserMedia === 'function'
  }
  const supported = ref(typeof window !== 'undefined' ? checkSupported() : false)

  // 录音：WebAudio 直接采 PCM（ScriptProcessorNode），JS 编码成 16k wav 后上传。
  // WebKitGTK 的 MediaRecorder(GStreamer) 在部分环境 isTypeSupported 通过但录不出数据(0 字节)，
  // 故不再依赖 MediaRecorder —— 只依赖 getUserMedia + WebAudio，与后端 wav16k ASR 链路直接对上。
  let ctx: AudioContext | null = null
  let source: MediaStreamAudioSourceNode | null = null
  let sp: ScriptProcessorNode | null = null
  let stream: MediaStream | null = null
  let pcmChunks: Float32Array[] = []
  let secTimer: number | undefined
  let maxTimer: number | undefined
  let cancelled = false

  function clearTimers() {
    if (secTimer !== undefined) { window.clearInterval(secTimer); secTimer = undefined }
    if (maxTimer !== undefined) { window.clearTimeout(maxTimer); maxTimer = undefined }
  }

  function releaseStream() {
    if (stream) {
      try { stream.getTracks().forEach((t) => t.stop()) } catch { /* noop */ }
      stream = null
    }
  }

  function stopGraph() {
    try { if (sp) { sp.onaudioprocess = null; sp.disconnect(); sp = null } } catch { /* noop */ }
    try { if (source) { source.disconnect(); source = null } } catch { /* noop */ }
    if (ctx) { try { void ctx.close() } catch { /* noop */ } ctx = null }
  }

  function resetError() {
    error.value = ''
    errorKind.value = 'none'
    if (phase.value === 'error') phase.value = 'idle'
  }

  /** 再次点击麦克风时的“停止并发送” */
  function stop() {
    cancelled = false
    finishRecorder()
  }

  /** 取消录音：丢弃录音，不发请求 */
  function cancel() {
    cancelled = true
    finishRecorder()
  }

  function finishRecorder() {
    clearTimers()
    const sr = ctx ? ctx.sampleRate : 16000 // 先取采样率再关上下文
    const collected = pcmChunks
    pcmChunks = []
    stopGraph()
    releaseStream()
    if (cancelled) { phase.value = 'idle'; return }
    phase.value = 'processing' // 正在识别…
    let total = 0
    for (const c of collected) total += c.length
    const pcm = new Float32Array(total)
    let o = 0
    for (const c of collected) { pcm.set(c, o); o += c.length }
    if (!total) {
      errorKind.value = 'other'
      error.value = '未捕获到有效音频（麦克风无声/未输入），请确认音量后重试；你仍可使用文字输入。'
      phase.value = 'error'
      return
    }
    const wav = encodeWav16kMono(pcm, sr || 16000)
    onAudio(wav, 'wav') // 上传 16k 单声道 wav（服务端按 wav 解析）
      .catch(() => {
        errorKind.value = 'other'
        error.value = '识别/语音服务请求失败，请点击“重试”或改用文字输入'
        phase.value = 'error'
      })
      .finally(() => { if (phase.value !== 'error') phase.value = 'idle' })
  }

  async function start() {
    // 防重复：忙碌中不再发起（避免多个 MediaStream / AudioContext）
    if (phase.value === 'requesting' || phase.value === 'listening' || phase.value === 'processing') return
    resetError()
    // 1) 安全上下文：麦克风仅在 https 或本机 127.0.0.1/localhost 可用
    if (typeof window !== 'undefined' && !window.isSecureContext) {
      errorKind.value = 'insecure'
      error.value = '当前运行环境不支持麦克风访问。请使用 HTTPS，或在本机打开 http://127.0.0.1（或 localhost）后重试；文字输入不受影响。'
      phase.value = 'error'
      return
    }
    const AC = window.AudioContext || (window as any).webkitAudioContext
    // 2) 能力检查：浏览器不支持时是“不支持”，不是“权限被拒绝”
    supported.value = !!AC && checkSupported()
    if (!supported.value) {
      errorKind.value = 'unsupported'
      error.value = '当前浏览器不支持语音输入（缺少 getUserMedia 或 WebAudio）。你仍可使用文字输入。'
      phase.value = 'error'
      return
    }
    phase.value = 'requesting'
    try {
      ctx = new AC() // 手势内创建，满足 autoplay/音频策略
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      source = ctx.createMediaStreamSource(stream)
      sp = ctx.createScriptProcessor(4096, 1, 1)
      // 静音增益连到目的节点，保证音频图持续拉取（避免反馈啸叫）
      const mute = ctx.createGain()
      mute.gain.value = 0
      source.connect(sp)
      sp.connect(mute)
      mute.connect(ctx.destination)
      pcmChunks = []
      sp.onaudioprocess = (e) => {
        const ch = e.inputBuffer.getChannelData(0)
        if (ch.length) pcmChunks.push(new Float32Array(ch))
      }
    } catch (err) {
      if (err && (err as { name?: string }).name === 'NotAllowedError') {
        errorKind.value = 'denied'
        error.value = '麦克风权限被拒绝。请在浏览器地址栏的网站权限设置中允许本网站使用麦克风，然后点击“重试”；你仍可使用文字输入。'
      } else {
        errorKind.value = 'other'
        error.value = '无法初始化录音（麦克风可能被占用），请点击“重试”；你仍可使用文字输入。'
      }
      phase.value = 'error'
      stopGraph()
      releaseStream()
      return
    }
    cancelled = false
    phase.value = 'listening'
    seconds.value = 0
    secTimer = window.setInterval(() => { seconds.value += 1 }, 1000)
    maxTimer = window.setTimeout(stop, MAX_REC_SECONDS * 1000)
  }

  /** 组件卸载/切页：立即停止采集并释放设备（不上传） */
  function release() {
    clearTimers()
    pcmChunks = []
    cancelled = true
    stopGraph()
    releaseStream()
    phase.value = 'idle'
  }

  onBeforeUnmount(release)

  return {
    phase, error, errorKind, seconds, supported,
    MAX_REC_SECONDS,
    start, stop, cancel, resetError, release,
  }
}

/* ------------------------------------------------------------------ */
/* AI 回复自动播报（单例替换式播放）                                      */
/* ------------------------------------------------------------------ */

export type TtsPhase = 'idle' | 'playing' | 'paused' | 'ended' | 'blocked' | 'unavailable'

interface SpeakTarget {
  audioUrl?: string | null
  text: string
  playFailed?: boolean
}

export function useTtsPlayer() {
  const enabled = ref(false)            // 自动播报：首个“启用语音播报”手势后解锁
  const phase = ref<TtsPhase>('idle')   // 当前播报状态（用于状态提示与按钮）
  const activeIndex = ref<number | null>(null)

  let audio: HTMLAudioElement | null = null
  let synthReady: boolean | null = null
  let synthTimeout: number | undefined

  function speechAvailable(): boolean {
    if (synthReady !== null) return synthReady
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
      synthReady = false
      return false
    }
    const syn = window.speechSynthesis
    if (!syn) { synthReady = false; return false }
    try {
      const voices = syn.getVoices()
      if (voices && voices.length) { synthReady = true; return true }
      // voices 异步加载：监听一次
      syn.onvoiceschanged = () => {
        if ((syn.getVoices() || []).length) synthReady = true
        syn.onvoiceschanged = null
      }
    } catch { /* noop */ }
    return false
  }

  /** 浏览器本地合成兜底（朗读与 audio_url 同一份真实 answer） */
  function speakText(text: string): boolean {
    if (!speechAvailable()) { phase.value = 'unavailable'; return false }
    const syn = window.speechSynthesis
    try { syn.cancel() } catch { /* noop */ }
    const u = new SpeechSynthesisUtterance(text)
    u.lang = 'zh-CN'
    u.rate = 1
    let settled = false
    synthTimeout = window.setTimeout(() => {
      if (settled) return
      settled = true
      try { syn.cancel() } catch { /* noop */ }
      phase.value = 'unavailable'
      activeIndex.value = null
    }, 3000)
    u.onstart = () => { settled = true; if (synthTimeout !== undefined) window.clearTimeout(synthTimeout); phase.value = 'playing' }
    u.onend = () => { settled = true; if (synthTimeout !== undefined) window.clearTimeout(synthTimeout); phase.value = 'idle'; activeIndex.value = null }
    u.onerror = () => { settled = true; if (synthTimeout !== undefined) window.clearTimeout(synthTimeout); phase.value = 'unavailable'; activeIndex.value = null }
    try { syn.speak(u) } catch { phase.value = 'unavailable'; return false }
    return true
  }

  /** 停止当前音频与合成（不按消息区分，全局单例） */
  function stop() {
    if (audio) {
      try { audio.pause() } catch { /* noop */ }
      try { audio.currentTime = 0 } catch { /* noop */ }
      audio = null
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      try { window.speechSynthesis?.cancel?.() } catch { /* noop */ }
    }
    if (synthTimeout !== undefined) { window.clearTimeout(synthTimeout); synthTimeout = undefined }
    activeIndex.value = null
    phase.value = 'idle'
  }

  function failTarget(m: SpeakTarget) {
    // 标记该消息语音不可用（若消息对象支持该字段）
    if (m && typeof m === 'object' && 'playFailed' in m) (m as { playFailed?: boolean }).playFailed = true
  }

  /** 播放（替换式：先停旧再播新） */
  function playAt(m: SpeakTarget, idx: number) {
    stop()
    if (!m.audioUrl) return
    const a = new Audio()
    a.preload = 'auto'
    audio = a
    activeIndex.value = idx
    phase.value = 'idle'

    const isCurrent = () => audio === a
    const clearCurrent = () => { if (isCurrent()) audio = null }

    a.addEventListener('playing', () => { phase.value = 'playing' })
    a.addEventListener('pause', () => { if (isCurrent()) phase.value = 'paused' })
    a.addEventListener('ended', () => {
      if (isCurrent()) { clearCurrent(); activeIndex.value = null; phase.value = 'idle' }
    })
    a.addEventListener('error', () => {
      if (!isCurrent()) return
      clearCurrent(); activeIndex.value = null
      failTarget(m)
      speakText(m.text)
    })

    a.src = m.audioUrl
    a.play().then(() => { phase.value = 'playing' }).catch(() => {
      if (!isCurrent()) return
      clearCurrent(); activeIndex.value = null
      phase.value = 'blocked' // 自动播放被浏览器拦截
      if (speechAvailable()) speakText(m.text)
      else failTarget(m)
    })
  }

  /** 手动播放入口：同一条→暂停/继续；否则替换播放 */
  function togglePlay(m: SpeakTarget, idx: number) {
    if (activeIndex.value === idx && audio) {
      if (audio.paused) {
        audio.play().catch(() => { /* ignore */ })
        phase.value = 'playing'
      } else {
        audio.pause()
        phase.value = 'paused'
      }
      return
    }
    playAt(m, idx)
  }

  function pause() {
    if (audio && !audio.paused) { audio.pause(); phase.value = 'paused' }
  }

  function resume() {
    if (audio && audio.paused) { audio.play().catch(() => { /* ignore */ }); phase.value = 'playing' }
  }

  /** 首个手势解锁：点击回调内完成，满足浏览器 autoplay 策略 */
  function setEnabled(v: boolean) {
    if (v) {
      enabled.value = true
      try {
        // 手势内静音预热，标记站点已被用户激活（提升后续自动播放通过率）
        const warm = new Audio()
        warm.muted = true
        warm.volume = 0
        warm.play().catch(() => { /* 忽略：预热仅为了手势/激活 */ })
        window.setTimeout(() => { try { (warm as HTMLAudioElement).remove?.() } catch { /* noop */ } }, 400)
      } catch { /* noop */ }
    } else {
      enabled.value = false
      stop()
    }
  }

  onBeforeUnmount(stop)

  return {
    enabled, phase, activeIndex,
    speechAvailable, speakText,
    setEnabled, playAt, togglePlay, pause, resume, stop,
  }
}