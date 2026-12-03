/* ⑥ 语音交互页：文本 / 录音（MediaRecorder）→ /api/assistant → 文字 + TTS 播放。 */
"use strict";

const $ = (s) => document.querySelector(s);
const chat = () => $("#chatBox");

function bubble(text, kind) {
  const div = document.createElement("div");
  div.className = "chat-bubble " + (kind || "a");
  if (kind === "sys") {
    div.textContent = text;
  } else {
    div.textContent = text;
  }
  chat().appendChild(div);
  chat().scrollTop = chat().scrollHeight;
  return div;
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
  }[c]));
}

async function postAssistant(form) {
  const r = await fetch("/api/assistant", { method: "POST", body: form });
  if (r.status === 401) { DRRM.onUnauthorized(); throw new Error("未登录"); }
  return r.json();
}

function renderAnswer(q, d) {
  if (q) bubble("你： " + q, "q");
  if (!d.ok) {
    bubble("（服务提示）" + (d.message || d.error || "语音服务不可用，可用文本提问"), "sys");
    return;
  }
  const ans = d.answer || "（无回答）";
  let el = bubble(ans, "a");
  if (d.tts_available === false && ans) {
    bubble("（语音在线服务不可用，以上为文本回答）", "sys");
  }
  if (d.intent) $("#recState").textContent = "intent: " + (d.intent || "—");
  if (d.audio_url) {
    el = bubble("（正在播放语音…可用于离线确认）", "a");
    const audio = new Audio(d.audio_url);
    audio.onerror = () => { el.textContent = "语音不可用（云端 TTS 未接通），请阅读上方文字。"; };
    const p = audio.play();
    if (p) p.catch(() => { el.textContent = "语音不可用（云端 TTS 未接通），请阅读上方文字。"; });
  }
}

async function sendText(text) {
  const t = text.trim();
  if (!t) return;
  $("#textInput").value = "";
  bubble(t, "q");
  $("#recState").textContent = "思考中…";
  try {
    const fd = new FormData();
    fd.append("text", t);
    const d = await postAssistant(fd);
    renderAnswer(null, d);
  } catch (err) {
    bubble("网络错误: " + err.message, "sys");
  } finally {
    if ($("#textInput").value === "") $("#recState").textContent = "就绪";
  }
}

/* ---------- 录音（MediaRecorder，点击切换） ---------- */
let rec = null;
let chunks = [];
let recTimeout = null;
let recCountdownTimer = null;
const MAX_REC_SECONDS = 10;

function clearRecCountdown() {
  if (recCountdownTimer) { clearInterval(recCountdownTimer); recCountdownTimer = null; }
  const ind = document.getElementById("recIndicator");
  if (ind) ind.textContent = "● 录音中…再点 🎤 结束";
}

function stopRecorder() {
  clearRecCountdown();
  if (rec && rec.state !== "inactive") rec.stop();
}

async function startRecording() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    $("#recState").textContent = "不支持录音（本机无麦克风授权）";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    let mime = "";
    if (MediaRecorder.isTypeSupported("audio/webm")) mime = "audio/webm";
    else if (MediaRecorder.isTypeSupported("audio/mp4")) mime = "audio/mp4";
    rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    chunks = [];
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    const media = rec;
    const oldStop = media.onstop;
    media.onstop = async () => {
      if (oldStop) { try { oldStop(); } catch (e) { /* 忽略 */ } }
      const blob = new Blob(chunks, { type: mime || "audio/webm" });
      stream.getTracks().forEach((t) => t.stop());
      await uploadAudio(blob);
    };
    rec.start();
    $("#recIndicator").classList.remove("hidden");
    $("#recIndicator").textContent = "● 录音中… " + MAX_REC_SECONDS + "s";
    $("#micBtn").classList.add("rec");
    $("#recState").textContent = "录音中…（再点 🎤 结束）";
    // 剩余秒数倒计时（第 N 秒显示 MAX-N）
    let remain = MAX_REC_SECONDS;
    recCountdownTimer = setInterval(() => {
      remain -= 1;
      if (remain <= 0) {
        clearInterval(recCountdownTimer);
        recCountdownTimer = null;
        $("#recIndicator").textContent = "● 录音中… 处理中";
        return;
      }
      $("#recIndicator").textContent = "● 录音中… " + remain + "s";
    }, 1000);
    recTimeout = setTimeout(stopRecorder, MAX_REC_SECONDS * 1000);
  } catch (err) {
    $("#recState").textContent = "无法访问麦克风: " + err.message;
  }
}

async function uploadAudio(blob) {
  $("#recIndicator").classList.add("hidden");
  $("#micBtn").classList.remove("rec");
  $("#recState").textContent = "识别中…";
  try {
    const fd = new FormData();
    fd.append("audio", blob, "rec.webm");
    const d = await postAssistant(fd);
    renderAnswer(null, d);
  } catch (err) {
    bubble("录音上传失败: " + err.message, "sys");
  } finally {
    $("#recState").textContent = "就绪";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("#sendText").addEventListener("click", () => sendText($("#textInput").value));
  $("#textInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendText($("#textInput").value);
  });
  $("#micBtn").addEventListener("click", () => {
    if (rec && rec.state === "recording") {
      clearTimeout(recTimeout);
      stopRecorder();
    } else {
      startRecording();
    }
  });
});