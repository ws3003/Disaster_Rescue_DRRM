<!-- 语音问答：文本 / 麦克风提问，AI 回复显示 + 可自动播报（复用 /api/assistant 返回的真实 audio_url）。
     录音：MediaRecorder（webm/mp4，沿用 voice.js 上传协议）→ /api/assistant(audio) → ASR/回答/TTS 均在服务端。
     自动播报：首个“启用语音播报”手势解锁后，新回复替换式自动朗读；支持暂停/继续/停止；卸载/切页即停。
     不修改任何后端/接口；不做识别后二次确认；音频只发给项目已配置的 ASR/TTS。 -->
<template>
  <div class="panel voice-panel">
    <SectionHeader title="语音问答">
      <span class="vp-badge">文本 / 语音</span>
      <button
        type="button"
        class="vp-voice-toggle"
        :class="{ on: voiceEnabled }"
        @click="onToggleVoice"
      >
        {{ voiceEnabled ? '语音播报：开' : '启用语音播报' }}
      </button>
    </SectionHeader>

    <ul class="vp-notices">
      <li>支持文字或麦克风提问；识别后直接回答，自动播报需先点击“启用语音播报”解锁。</li>
      <li>通用自由问答在未配置真实 LLM 时可能使用本地 mock（非 Qwen 真实结果）。</li>
      <li>本面板不分析当前画面；图片分析功能后续单独接入。</li>
    </ul>

    <div ref="chatEl" class="vp-chat scroll-thin">
      <div v-if="!messages.length" class="vp-empty">
        输入文字或点击麦克风提问（例如：现场环境如何 / 当前有什么风险）。Enter 发送，Shift+Enter 换行。
      </div>
      <div v-for="(m, i) in messages" :key="i" class="vp-msg" :class="m.role === 'user' ? 'vp-user' : 'vp-ai'">
        <div class="vp-bubble">
          <template v-if="m.fromMic">🎤 你说：{{ m.text }}</template>
          <template v-else>{{ m.text }}</template>
        </div>
        <div v-if="m.role === 'assistant'" class="vp-actions">
          <template v-if="activeIs(i)">
            <button v-if="ttsPhase === 'playing'" type="button" class="vp-tts" @click="ttsPause">暂停</button>
            <button v-else-if="ttsPhase === 'paused'" type="button" class="vp-tts" @click="ttsResume">继续</button>
            <button type="button" class="vp-tts vp-tts-danger" @click="ttsStop">停止</button>
          </template>
          <template v-else>
            <button
              v-if="m.audioUrl && !m.playFailed"
              type="button"
              class="vp-tts"
              @click="ttsToggle(m, i)"
            >播放语音</button>
            <span v-else-if="m.playFailed" class="vp-tts-err">语音不可用，请阅读上方文字</span>
          </template>
        </div>
      </div>
    </div>

    <!-- 麦克风状态条（简洁，不占大量空间） -->
    <div v-if="micPhase !== 'idle'" class="vp-micbar" :class="{ listen: micPhase === 'listening' }" aria-live="polite">
      <template v-if="micPhase === 'requesting'">正在请求麦克风权限…</template>
      <template v-else-if="micPhase === 'listening'">
        <span class="vp-mic-dot"></span>正在聆听… {{ micSeconds }}s（最长 {{ micMax }} 秒）
        <button type="button" class="vp-mic-act" @click="micStop">停止并发送</button>
        <button type="button" class="vp-mic-act vp-mic-cancel" @click="micCancel">取消</button>
      </template>
      <template v-else-if="micPhase === 'processing'">正在识别…</template>
      <template v-else-if="micPhase === 'error'">
        <span class="vp-mic-err">{{ micError }}</span>
        <button type="button" class="vp-mic-act vp-mic-retry" @click="micRetry">重试</button>
      </template>
    </div>

    <div class="vp-inputbar">
      <textarea
        ref="inputEl"
        v-model="input"
        class="vp-input"
        rows="1"
        placeholder="输入文本问题，或点击 🎤 语音提问…"
        @keydown.enter.exact.prevent="send"
        @input="resize"
      ></textarea>
      <button
        type="button"
        class="vp-micbtn"
        :class="{ listening: micPhase === 'listening' }"
        :disabled="micPhase === 'requesting' || micPhase === 'processing' || micPhase === 'listening'"
        :title="micBtnTitle"
        :aria-label="micPhase === 'listening' ? '正在聆听…，可点击输入条下方“停止并发送”或“取消”' : '开始语音输入'"
        :aria-pressed="micPhase === 'listening' ? 'true' : 'false'"
        @click="onMicClick"
      >
        <span class="vp-mic-rec"></span>
        <span class="vp-mic-ico" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <rect x="9" y="2" width="6" height="12" rx="3"></rect>
            <path d="M5 10v2a7 7 0 0 0 14 0v-2"></path>
            <line x1="12" y1="19" x2="12" y2="22"></line>
          </svg>
        </span>
        <span v-if="micPhase === 'listening'" class="vp-mic-label">正在聆听…</span>
      </button>
      <button type="button" class="vp-send" :disabled="sending || !input.trim()" @click="send">
        {{ sending ? '等待回答…' : '发送' }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { fetchJSON } from '../../composables/api/http'
import { useMicRecorder, useTtsPlayer } from '../../composables/speech'

interface Msg {
  role: 'user' | 'assistant'
  text: string
  audioUrl?: string | null
  playFailed?: boolean
  fromMic?: boolean
}

const messages = ref<Msg[]>([])
const input = ref('')
const sending = ref(false)
const chatEl = ref<HTMLElement>()
const inputEl = ref<HTMLTextAreaElement>()

const tts = useTtsPlayer()
const {
  enabled: voiceEnabled,
  phase: ttsPhase,
  activeIndex: ttsActiveIndex,
  togglePlay: ttsToggle,
  pause: ttsPause,
  resume: ttsResume,
  stop: ttsStop,
  setEnabled: ttsSetEnabled,
} = tts

async function uploadMicrophoneAudio(blob: Blob, ext: string) {
  try {
    const fd = new FormData()
    fd.append('audio', blob, 'rec.' + ext)
    const d: any = await fetchJSON('/api/assistant', { method: 'POST', body: fd })
    if (!d || d.ok !== true) {
      messages.value.push({
        role: 'assistant',
        text: '（服务提示）' + String((d && (d.message || d.error)) || '语音服务不可用，可改用文本提问'),
      })
      return
    }
    const q = String(d.question || '').trim()
    const answer = String(d.answer || '').trim() || '（无回答）'
    if (q) pushUser(q, true)
    pushAssistant(answer, d.audio_url || null)
  } catch (err: any) {
    messages.value.push({ role: 'assistant', text: '识别/请求失败：' + (err?.message || String(err)) + '（可继续文字输入）' })
  } finally {
    await scrollBottom()
  }
}

const mic = useMicRecorder(uploadMicrophoneAudio)
const {
  phase: micPhase,
  error: micError,
  errorKind: micErrorKind,
  seconds: micSeconds,
  supported: micSupported,
  MAX_REC_SECONDS: micMax,
  start: micStart,
  stop: micStop,
  cancel: micCancel,
  resetError: micResetError,
} = mic

const activeIs = (i: number) => ttsActiveIndex.value === i

function onToggleVoice() {
  ttsSetEnabled(!voiceEnabled.value)
}

function onMicClick() {
  if (micPhase.value === 'listening') {
    micStop() // 再次点击麦克风 = 停止并发送
    return
  }
  // 请求中/识别中不重复发起；其余状态（idle/error）都进入检查+请求流程
  if (micPhase.value === 'requesting' || micPhase.value === 'processing') return
  micResetError()
  micStart()
}

/** 错误状态下的显式重试：仅再次检查/请求，不能绕过浏览器权限 */
function micRetry() {
  if (micPhase.value === 'requesting' || micPhase.value === 'listening' || micPhase.value === 'processing') return
  micResetError()
  micStart()
}

/** 麦克风按钮悬停说明：按当前错误分类给出可操作提示 */
const micBtnTitle = computed(() => {
  if (micPhase.value === 'error') {
    if (micErrorKind.value === 'denied') return '麦克风权限被拒绝，点击“重试”'
    if (micErrorKind.value === 'insecure') return '当前运行环境不支持麦克风，点击“重试”'
    if (micErrorKind.value === 'unsupported') return '浏览器不支持录音'
    if (micErrorKind.value === 'no-device') return '没有可用麦克风，点击“重试”'
    return '点击“重试”'
  }
  if (micPhase.value === 'idle' && !micSupported.value) return '当前环境或浏览器不支持录音'
  return '点击开始语音提问（再次点击停止并发送）'
})

async function scrollBottom() {
  await nextTick()
  if (chatEl.value) chatEl.value.scrollTop = chatEl.value.scrollHeight
}

function resize() {
  const el = inputEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 120)}px`
}

function pushUser(text: string, fromMic = false) {
  messages.value.push({ role: 'user', text, fromMic })
}

function pushAssistant(text: string, audioUrl?: string | null) {
  messages.value.push({ role: 'assistant', text, audioUrl: audioUrl || null, playFailed: false })
  const i = messages.value.length - 1
  void scrollBottom()
  // 自动播报：已“启用语音”时，新回复替换式朗读（复用服务端返回的真实 audio_url）
  if (voiceEnabled.value && audioUrl) {
    tts.playAt({ audioUrl, text }, i)
  }
}

async function send() {
  const t = input.value.trim()
  if (!t || sending.value) return // 空输入不提交；请求中防重复
  pushUser(t)
  input.value = ''
  sending.value = true
  resize()
  await scrollBottom()
  try {
    const fd = new FormData()
    fd.append('text', t)
    const d: any = await fetchJSON('/api/assistant', { method: 'POST', body: fd })
    let answer = ''
    if (!d || d.ok !== true) {
      answer = '（服务提示）' + String((d && (d.message || d.error)) || '语音服务不可用，可改用文本提问')
    } else {
      answer = String(d.answer || '').trim() || '（无回答）'
      if (d.tts_available === false) answer += '\n（在线语音不可用，以上为文本回答）'
    }
    pushAssistant(answer, d && d.ok === true ? d.audio_url : null)
  } catch (err: any) {
    messages.value.push({ role: 'assistant', text: '网络错误：' + (err?.message || String(err)) })
  } finally {
    sending.value = false
    await scrollBottom()
  }
}
</script>

<style scoped>
.voice-panel {
  height: auto;
  max-height: 100%;
  width: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.vp-badge {
  font-size: var(--fs-small);
  color: var(--text-label);
  border: 1px solid rgba(96, 150, 255, 0.35);
  border-radius: 3px;
  padding: 1px 8px;
}
.vp-voice-toggle {
  margin-left: auto;
  flex: none;
  font-size: var(--fs-small);
  padding: 3px 10px;
  border-radius: 3px;
  cursor: pointer;
  background: rgba(90, 168, 255, 0.14);
  border: 1px solid rgba(90, 168, 255, 0.4);
  color: var(--text-body);
}
.vp-voice-toggle.on {
  background: rgba(55, 224, 174, 0.12);
  border: 1px solid rgba(55, 224, 174, 0.45);
  color: #63e7c1;
}
.vp-notices {
  margin: 0 0 8px;
  padding: 8px 10px;
  list-style: none;
  border: 1px solid rgba(96, 150, 255, 0.18);
  border-radius: 4px;
  background: rgba(6, 10, 22, 0.35);
  flex: none;
}
.vp-notices li {
  font-size: var(--fs-small);
  color: var(--text-muted);
  line-height: 1.7;
}
.vp-chat {
  flex: 1 1 auto;
  min-height: 0;
  max-height: 42vh; /* 有界内部滚动；输入区始终在面板底部可见 */
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 4px 2px;
}
.vp-empty { color: var(--text-muted); font-size: var(--fs-label); padding: 8px 4px; }
.vp-msg { display: flex; flex-direction: column; gap: 3px; }
.vp-user { align-items: flex-end; }
.vp-ai { align-items: flex-start; }
.vp-bubble {
  max-width: 86%;
  padding: 8px 11px;
  border-radius: 6px;
  font-size: var(--fs-body);
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.6;
}
.vp-user .vp-bubble { background: rgba(90, 168, 255, 0.18); border: 1px solid rgba(90, 168, 255, 0.35); color: var(--text-strong); }
.vp-ai .vp-bubble { background: rgba(13, 21, 42, 0.65); border: 1px solid rgba(96, 150, 255, 0.25); color: var(--text-body); }
.vp-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.vp-tts {
  font-size: var(--fs-small);
  padding: 3px 10px;
  border-radius: 3px;
  cursor: pointer;
  background: rgba(55, 224, 174, 0.12);
  border: 1px solid rgba(55, 224, 174, 0.45);
  color: #63e7c1;
}
.vp-tts:disabled { opacity: 0.6; cursor: default; }
.vp-tts-danger { background: rgba(255, 107, 122, 0.10); border-color: rgba(255, 107, 122, 0.45); color: #ff8a95; }
.vp-tts-err { font-size: var(--fs-small); color: var(--text-muted); }
.vp-micbar {
  flex: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
  padding: 6px 8px;
  margin-bottom: 8px;
  border-radius: 4px;
  border: 1px solid rgba(255, 190, 85, 0.28);
  background: rgba(255, 190, 85, 0.07);
  font-size: var(--fs-small);
  color: #ffca7d;
}
.vp-micbar.listen { border-color: rgba(255, 107, 122, 0.4); background: rgba(255, 107, 122, 0.08); color: #ff8a95; }
.vp-mic-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--danger);
  animation: vp-pulse 1s ease-in-out infinite;
}
@keyframes vp-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.25; }
}
.vp-mic-act {
  font-size: var(--fs-small);
  padding: 2px 10px;
  border-radius: 3px;
  cursor: pointer;
  background: rgba(255, 107, 122, 0.12);
  border: 1px solid rgba(255, 107, 122, 0.5);
  color: #ff8a95;
}
.vp-mic-cancel {
  background: rgba(130, 150, 194, 0.10);
  border-color: rgba(130, 150, 194, 0.4);
  color: var(--text-muted);
}
.vp-mic-err { flex: 1 1 auto; min-width: 0; word-break: break-word; }
.vp-mic-retry {
  flex: none;
  background: rgba(55, 224, 174, 0.12);
  border: 1px solid rgba(55, 224, 174, 0.45);
  color: #63e7c1;
}
.vp-inputbar {
  flex: none;
  display: flex;
  flex-wrap: wrap;   /* 极窄窗口允许折行，避免溢出/遮挡 */
  align-items: center;
  gap: 8px;
  margin-top: 10px;
}
.vp-input {
  flex: 1;
  min-width: 0;
  resize: none;
  min-height: 36px;
  max-height: 120px;
  padding: 8px 10px;
  border-radius: 4px;
  background: rgba(6, 10, 22, 0.7);
  border: 1px solid rgba(96, 150, 255, 0.35);
  color: var(--text-strong);
  font-size: var(--fs-body);
  font-family: inherit;
}
.vp-input:focus { outline: none; border-color: var(--info); }
.vp-micbtn {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  border-radius: 4px;
  cursor: pointer;
  color: var(--text-body);
  background: rgba(96, 150, 255, 0.10);
  border: 1px solid rgba(96, 150, 255, 0.35);
}
.vp-micbtn:disabled { opacity: 0.6; cursor: default; }
.vp-micbtn:hover:not(:disabled) { border-color: var(--info); color: var(--text-strong); }
.vp-micbtn:focus-visible { outline: 2px solid var(--info); outline-offset: 2px; }
/* 录音中：按钮作为状态呈现（红色高亮 + 脉冲圆点），操作集中在下发 micbar */
.vp-micbtn.listening {
  color: #ff8a95;
  border-color: rgba(255, 107, 122, 0.6);
  background: rgba(255, 107, 122, 0.12);
  box-shadow: 0 0 8px rgba(255, 107, 122, 0.25);
}
.vp-mic-ico { display: inline-flex; flex: none; }
.vp-mic-label { white-space: nowrap; }
.vp-mic-rec {
  display: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--danger);
  animation: vp-pulse 1s ease-in-out infinite;
}
.vp-micbtn.listening .vp-mic-rec { display: inline-block; }
.vp-send {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 36px;   /* 与输入框/麦克风按钮等高，保证一排控件尺寸一致 */
  padding: 0 18px;
  border-radius: 4px;
  cursor: pointer;
  background: rgba(90, 168, 255, 0.18);
  border: 1px solid rgba(90, 168, 255, 0.5);
  color: var(--text-strong);
  font-size: var(--fs-body);
}
.vp-send:disabled { opacity: 0.55; cursor: default; }
.vp-send:focus-visible,
.vp-mic-act:focus-visible { outline: 2px solid var(--info); outline-offset: 2px; }

/* 极窄屏：按钮收紧内边距；常态本无文字，录音中“正在聆听…”保持可见 */
@media (max-width: 520px) {
  .vp-micbtn { padding: 0 10px; }
}
</style>