/* DRRM WebUI · D2 实时监控页 — MJPEG 流 + /api/observe 面板 */

"use strict";

const $ = (sel) => document.querySelector(sel);

const REFRESH_MS = 1000;

// ---- MJPEG <img> 生命周期（断流自动重连：2s→5s→11s→15s 封顶退避，成功后复位）----
const STREAM_SRC = "/stream.mjpg";
let streamLoaded = false;
let streamRetryTimer = null;
let streamRetryDelay = 2000;

function onStreamLoad() {
  streamLoaded = true;
  clearTimeout(streamRetryTimer);
  streamRetryTimer = null;
  streamRetryDelay = 2000; // 重连成功：退避复位
  $("#overlay").classList.add("hidden");
  $("#badgeLive").classList.remove("hidden");
}

function onStreamError() {
  $("#badgeLive").classList.add("hidden");
  $("#overlay").classList.remove("hidden");
  $("#overlayMsg").textContent = "实时流不可用 — 正在自动重连…";
  scheduleStreamRetry();
}

function scheduleStreamRetry() {
  if (streamRetryTimer !== null) return; // 已有重连计划，不叠加
  // 页面切后台时不重建流（省流量/CPU）；回到前台立即重试
  if (document.visibilityState === "hidden") {
    const onVis = () => {
      document.removeEventListener("visibilitychange", onVis);
      streamRetryDelay = 2000;
      scheduleStreamRetry();
    };
    document.addEventListener("visibilitychange", onVis);
    return;
  }
  const delay = streamRetryDelay;
  streamRetryTimer = setTimeout(() => {
    streamRetryTimer = null;
    reconnectStream();
  }, delay);
  streamRetryDelay = Math.min(streamRetryDelay * 2 + 1000, 15000);
  // 序列：2000 → 5000 → 11000 → 15000（封顶）→ …
}

function reconnectStream() {
  const img = $("#stream");
  if (!img) return;
  streamLoaded = false;
  // 每次带时间戳换 src，强制发起新连接；不用空串复位，避免二次触发 error
  img.src = STREAM_SRC + "?t=" + Date.now();
}

// -- 每 1s 拉取最新一帧的结构化结果页 ----------------
let sawUnauthorized = false;
let errBannerShown = false;

// 统一错误横幅（P1-4）：接口异常 / 感知降级时顶部红条提示，恢复即自动隐藏
function setErrBanner(msg) {
  const el = document.getElementById("errBanner");
  if (!el) return;
  if (msg) {
    el.innerHTML = msg;
    el.classList.remove("hidden");
    errBannerShown = true;
  } else if (errBannerShown) {
    el.classList.add("hidden");
    errBannerShown = false;
  }
}

async function tickObserve() {
  try {
    const resp = await fetch("/api/observe", { cache: "no-store" });
    if (resp.status === 401) {
      if (!sawUnauthorized) { sawUnauthorized = true; DRRM.onUnauthorized(); }
      return;
    }
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    const d = await resp.json();
    setErrBanner(d.error ? ("⚠ 感知降级：" + esc(d.error)) : null);
    render(d);
  } catch (err) {
    // 页面尚未有帧时允许静默；也不打断轮询
    $("#mErr").textContent = "api/observe 拉取失败: " + err.message;
    setErrBanner("⚠ 数据接口异常：" + err.message);
  }
}

function render(d) {
  const ok = !!d.ok;

  // chips
  setChip($("#chipSource"), "帧源 " + (d.source ?? "—"));
  const online = d.camera && d.camera.online;
  setChip($("#chipCamera"), "相机 " + (online === false ? "离线" : "在线"),
          online === false ? "off" : "on");
  $("#chipFps").textContent = "FPS " + (d.fps ?? "—");
  $("#chipSeq").textContent = "帧 " + (d.frame_seq ?? 0);

  $("#metaLine").textContent =
    `source=${d.source ?? ""}  seq=${d.frame_seq ?? 0}  ` +
    `ok=${ok}  ts=${d.ts ?? ""}`;

  // 态势总览 + 右侧面板
  renderHero(d);
  renderRanking(d.ranking || [], (d.persons || []).length, d.width, d.height);
  renderPersons(d.persons || []);

  $("#mSource").textContent = d.source ?? "—";
  $("#mCamera").textContent = d.camera
    ? (online === false ? "离线: " + (d.camera.fault || "无") : "在线")
    : "—";
  $("#mRes").textContent = (d.width && d.height) ? d.width + "×" + d.height : "—";
  $("#mFps").textContent = d.fps ?? "—";
  $("#mSeq").textContent = d.frame_seq ?? "—";
  $("#mTs").textContent = d.ts ?? "—";
  $("#mOk").textContent = ok ? "正常" : "降级中";
  $("#mOk").className = ok ? "val ok" : "val warn";
  $("#mErr").textContent = d.error || "—";
  $("#mErr").className = d.error ? "err" : "err none";
}

let rankingSnapshot = null;
let personsSnapshot = null;
let heroSnapshot = null;

/* 救援行动看板：把 DRRM 排序提炼成"先去救谁、怎么救"。
   纯前端实现，仅消费 /api/observe 既有的 ranking 字段，不改后端。
   处置（到场/完成）→ POST /api/disposition 留痕（新端点需 webui 重启后可用） */
const BOARD_MAX = 5;

const STATE_ICON = {
  fall: "🚨", "help-waving": "🆘", lying: "🛌",
  sitting: "🪑", standing: "🧍",
};

function stateIcon(state) {
  const key = String(state || "").toLowerCase();
  for (const k of Object.keys(STATE_ICON)) {
    if (key.includes(k)) return STATE_ICON[k];
  }
  return "👤";
}

// 建议动作：由状态/优先级/风险 派生（对应论文：Fall/Help-Waving → HIGH 优先处置）
function adviceText(p) {
  const st = String(p.state || "").toLowerCase();
  const pr = String(p.priority || "").toUpperCase();
  const parts = [];
  if (st.includes("fall")) parts.push("立即现场救援");
  else if (st.includes("help") || st.includes("wav")) parts.push("就近响应 · 呼叫救援");
  else if (st.includes("ly")) parts.push("尽快查看确认");
  if (pr === "HIGH" || (p.risk_score ?? 0) >= 0.6) parts.push("优先处置");
  if (!parts.length) parts.push("持续观察");
  return parts.join(" · ");
}

/* 屏幕分区：由 bbox + 帧宽高推导（左/中/右 × 上/中/下，中央=最危险视觉区）。 */
function zoneOf(p, w, h) {
  const b = p && p.bbox;
  if (!Array.isArray(b) || b.length < 4 || !w || !h) return "";
  const cx = (Number(b[0]) + Number(b[2])) / 2 / w;
  const cy = (Number(b[1]) + Number(b[3])) / 2 / h;
  const hz = cx < 1 / 3 ? "左" : cx < 2 / 3 ? "中" : "右";
  const vz = cy < 1 / 3 ? "上" : cy < 2 / 3 ? "中" : "下";
  return (hz === "中" && vz === "中") ? "中央" : hz + vz;
}

/* 态势总览 hero 数字：在场 / 倒地 / 挥手 / 高危 / 最高风险（快照防抖） */
function renderHero(d) {
  const persons = d.persons || [];
  let fall = 0, wave = 0, maxRisk = null;
  for (const p of persons) {
    const st = String(p.state || "").toLowerCase();
    if (st.includes("fall")) fall++;
    else if (st.includes("help") || st.includes("wav")) wave++;
    const r = p.risk_score;
    if (r != null && (maxRisk == null || r > maxRisk)) maxRisk = r;
  }
  const high = (d.ranking || [])
    .filter((p) => String(p.priority || "").toUpperCase() === "HIGH").length;
  const snap = JSON.stringify([persons.length, fall, wave, high, maxRisk]);
  if (snap === heroSnapshot) return;
  heroSnapshot = snap;
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  set("heroPersons", persons.length);
  set("heroFall", fall);
  set("heroWave", wave);
  set("heroHigh", high);
  set("heroMaxRisk", maxRisk == null ? "—" : Number(maxRisk).toFixed(2));
  const warn = (id, on) => { const el = document.getElementById(id); if (el) el.classList.toggle("warn-on", on); };
  warn("heroFall", fall > 0);
  warn("heroWave", wave > 0);
  warn("heroHigh", high > 0);
}

/* 处置状态：按 "状态|分区" 会话内记忆；后端留痕可由 loadDisposition() 预热 */
const DISPOSITION = {};

async function loadDisposition() {
  try {
    const r = await fetch("/api/disposition?limit=30", { cache: "no-store" });
    if (!r.ok) return;
    const items = (await r.json()).items || [];
    for (const it of items) {
      const s = it.person_snapshot || {};
      if (!s.state || !s.zone) continue;
      const key = String(s.state) + "|" + String(s.zone);
      if (it.action === "done" || !DISPOSITION[key]) DISPOSITION[key] = it.action;
    }
  } catch (e) { /* 旧版服务端无此端点 → 仅会话内处置 */ }
}

async function postDisposition(action, p, zone) {
  const key = String(p.state || "") + "|" + (zone || "");
  DISPOSITION[key] = action; // 先本地生效，再上报
  rankingSnapshot = null;    // 强制看板重绘，刷新状态徽标
  try {
    const r = await fetch("/api/disposition", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action,
        person_snapshot: {
          id: p.id ?? null, state: p.state || null, zone: zone || null,
          priority: p.priority || null, risk_score: p.risk_score ?? null,
        },
      }),
    });
    if (!r.ok) throw new Error("HTTP " + r.status);
  } catch (e) {
    DRRM.toast("处置记录后端未就绪（需重启 webui）：" + e.message, "err");
  }
  tickObserve();
}

function onBoardClick(ev) {
  const t = ev.target;
  if (!t || !t.classList || !t.classList.contains("disp-btn")) return;
  const li = t.closest ? t.closest(".rank-item") : null;
  if (!li || !li.dataset || !li.dataset.person) return;
  const action = String(t.dataset.a || "attend");
  const zone = li.dataset.zone || "";
  let p;
  try { p = JSON.parse(li.dataset.person); } catch (e) { return; }
  postDisposition(action, p, zone);
}

function renderRanking(list, personsCount, frameW, frameH) {
  const ol = $("#rankingList");
  const sum = $("#boardSummary");
  if (!list || !list.length) {
    rankingSnapshot = null;
    if (ol) ol.innerHTML = '<li class="empty">（当前画面无待救援人员）</li>';
    if (sum) sum.textContent = personsCount
      ? "在场 " + personsCount + " 人 · 均正常，持续观察"
      : "扫描中…";
    return;
  }
  const top = list.slice(0, BOARD_MAX);
  const highCount = list.filter((p) => String(p.priority || "").toUpperCase() === "HIGH").length;
  const summary = "在场 <b>" + (personsCount ?? "—") + "</b> · 待处置 " + list.length +
    (highCount ? ' · 高危 <b class="board-hi-num">' + highCount + "</b>" : "") +
    " · 最优先 #" + (top[0].rank ?? 1);
  // 快照含 top + summary → 同类数据不重绘（1s 轮询不闪）
  const snap = JSON.stringify(top) + "|" + summary;
  if (snap === rankingSnapshot) return;
  rankingSnapshot = snap;
  ol.innerHTML = "";
  top.forEach((p, i) => {
    const li = document.createElement("li");
    const pr = String(p.priority || "LOW").toUpperCase();
    const zone = zoneOf(p, frameW, frameH);
    const dispKey = String(p.state || "") + "|" + zone;
    const disp = DISPOSITION[dispKey];
    const dispHTML = disp === "done"
      ? '<span class="disp-state done">✓ 已处理</span>'
      : disp === "attend"
        ? '<span class="disp-state attend">● 已到场</span>' +
          '<button type="button" class="disp-btn" data-a="done">完成</button>'
        : '<span class="disp-state">待处置</span>' +
          '<button type="button" class="disp-btn" data-a="attend">到场</button>' +
          '<button type="button" class="disp-btn" data-a="done">完成</button>';
    li.className = "rank-item prio-" + pr + (pr === "HIGH" ? " board-high" : "") +
      (disp === "done" ? " disp-done" : "");
    li.innerHTML =
      '<span class="rk">#' + (p.rank ?? i + 1) + "</span>" +
      '<span class="r-ico">' + stateIcon(p.state) + "</span>" +
      '<span class="r-id">id' + (p.id ?? "?") + "</span>" +
      '<span class="r-state">' + esc(p.state || "n/a") + "</span>" +
      '<span class="r-risk risk-' + riskColor(p.risk_score) + '">' + fmtRisk(p.risk_score) + "</span>" +
      '<span class="r-prio prio-tag prio-' + pr + '">' + esc(p.priority || "") + "</span>" +
      '<span class="r-advice">' + (zone ? "📍 " + esc(zone) + " · " : "") + adviceText(p) + "</span>" +
      '<span class="r-disp">' + dispHTML + "</span>";
    // 真 DOM 有 dataset（供点选处置）；DOM 测试桩未实现则跳过
    if (li.dataset) {
      li.dataset.zone = zone || "";
      li.dataset.person = JSON.stringify({
        id: p.id ?? null, state: p.state || null, priority: p.priority || null,
        risk_score: p.risk_score ?? null, rank: p.rank ?? i + 1,
      });
    }
    ol.appendChild(li);
  });
  if (list.length > BOARD_MAX) {
    const more = document.createElement("li");
    more.className = "empty more";
    more.textContent = "+ " + (list.length - BOARD_MAX) + " 名后续人员（见下方明细）";
    ol.appendChild(more);
  }
  if (sum) sum.innerHTML = summary;
}

loadDisposition();
const _rankListEl = document.getElementById("rankingList");
if (_rankListEl) _rankListEl.addEventListener("click", onBoardClick);

function renderPersons(list) {
  $("#personCount").textContent = list.length;
  const tb = $("#personRows");
  if (!list.length) {
    personsSnapshot = null;
    tb.innerHTML = '<tr class="empty-row"><td colspan="5">（无）</td></tr>';
    return;
  }
  const snap = JSON.stringify(list);
  if (snap === personsSnapshot) return; // 数据未变不重绘 → 1s 轮询列表不闪
  personsSnapshot = snap;
  tb.innerHTML = "";
  for (const p of list) {
    const tr = document.createElement("tr");
    const risk = p.risk_score;
    tr.innerHTML =
      "<td>" + (p.id ?? "?") + "</td>" +
      "<td>" + esc(p.state || "n/a") + "</td>" +
      "<td>" + fmtPct(p.confidence) + "</td>" +
      '<td class="risk-c risk-' + riskColor(risk) + '">' + fmtRisk(risk) + "</td>" +
      '<td class="prio-' + (p.priority || "LOW") + '">' + esc(p.priority || "") + "</td>";
    tb.appendChild(tr);
  }
}

// ---- 工具 ----
function setChip(el, text, state) {
  el.textContent = text;
  el.classList.remove("on", "off");
  if (state) el.classList.add(state);
}

function fmtPct(v) {
  return v == null ? "—" : (v * 100).toFixed(1) + "%";
}

function fmtRisk(v) {
  return v == null ? "—" : Number(v).toFixed(2);
}

function riskColor(v) {
  if (v == null) return "unknown";
  if (v >= 0.60) return "high";
  if (v >= 0.45) return "med";
  return "low";
}

function esc(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
  }[c]));
}

// ---- 启动 ----
fetch("/api/health", { cache: "no-store" })
  .then((r) => r.json())
  .then((h) => {
    $("#chipUptime").textContent = "pid " + h.pid + " · up " + h.uptime_s + "s";
    if (h.framebus && h.framebus.has_frame === false) {
      $("#overlayMsg").textContent = "等待首帧（感知管线初始化中）…";
    }
  })
  .catch(() => {});

tickObserve();
setInterval(tickObserve, REFRESH_MS);

// 页面挂起期间若流元素无内容，滚动提示首帧
setInterval(() => {
  if (!streamLoaded) {
    $("#overlay").classList.remove("hidden");
  }
}, 4000);

// ---- A1：新高危人员告警 → 徽章计数 + 实时画面浮卡 ----
const ALERT_POLL_MS = 6000;
let seenAlertIds = new Set();
let alertFirstTick = true;

function alertEventId(row) {
  const key = String(row.alert_key || "");
  return key.startsWith("person:") ? key.slice(7) : null;
}

function isHighAlert(row) {
  const sev = String(row.severity || "").toUpperCase();
  const type = String(row.type || "");
  return type === "high_risk_alert"
    || sev === "HIGH" || sev === "HIGH_RISK" || sev === "CRITICAL";
}

async function tickAlerts() {
  let rows;
  try {
    const resp = await fetch("/api/alerts?category=person&page_size=100",
                             { cache: "no-store" });
    if (!resp.ok) return; // 401/500 静默，不影响画面轮询
    rows = (await resp.json()).data || [];
  } catch (err) { return; }

  const highs = rows.filter(isHighAlert);
  const badge = $("#chipAlerts");
  const n = highs.length;
  badge.textContent = "告警 " + n;
  badge.classList.toggle("alert-on", n > 0);

  for (const row of highs) {
    const eid = alertEventId(row);
    if (!eid) continue;
    if (seenAlertIds.has(eid)) continue;
    if (alertFirstTick) { seenAlertIds.add(eid); continue; } // 基线不进浮卡
    seenAlertIds.add(eid);
    notifyNewHighAlert(row);
    showAlertCard(row, eid);
  }
  alertFirstTick = false;
}

function showAlertCard(row, eid) {
  const pop = $("#alertsPop");
  if (!pop) return;
  // 最多同时显示 3 张，超出挤掉最旧
  while (pop.children.length >= 3) pop.firstElementChild.remove();

  const card = document.createElement("a");
  card.href = "/alerts?key=" + encodeURIComponent(row.alert_key);
  card.className = "alert-card";
  card.innerHTML =
    '<span class="ac-ico">🚨</span>' +
    '<span class="ac-body">' +
      '<span class="ac-title">高危人员告警</span>' +
      '<span class="ac-line">' + esc(row.state || "?") +
        " · 风险 " + fmtRisk(row.risk_score) + " · 优先 " + esc(row.priority || "") + "</span>" +
      '<span class="ac-line dim">' + esc(row.ts || "") + "</span>" +
      '<span class="ac-thumb"><img src="" alt="" hidden></span>' +
    "</span>";

  // 现场取证图（可缺省；取不到保持纯文字）
  fetch("/api/media?source=person&ref_id=" + encodeURIComponent(eid) + "&page_size=1",
        { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      const item = d && d.items && d.items[0];
      const img = card.querySelector(".ac-thumb img");
      if (img && item && item.media_id) {
        img.src = "/api/media/" + encodeURIComponent(item.media_id) + "/file";
        img.hidden = false;
      }
    })
    .catch(() => {});

  pop.appendChild(card);
  card.addEventListener("click", () => { card.classList.add("leaving"); });
  setTimeout(() => {
    card.classList.add("leaving");
    setTimeout(() => card.remove(), 400);
  }, 12000);
}

// ---- A2：新高危告警前端提示（提示音 + 桌面通知；顶栏 🔔 开关，localStorage 持久化）----
const ALERT_SOUND_KEY = "drrm_alert_sound";
let alertSoundOn = localStorage.getItem(ALERT_SOUND_KEY) !== "0";
let alertBleepCtx = null;

function syncSoundBtn() {
  const btn = document.getElementById("soundBtn");
  if (!btn) return;
  btn.textContent = alertSoundOn ? "🔔 提示音开" : "🔕 提示音关";
  btn.classList.toggle("dim", !alertSoundOn);
  btn.title = alertSoundOn
    ? "新高危告警：播放提示音 + 桌面通知（点击关闭）"
    : "新高危告警提示已关闭（点击开启提示音 + 桌面通知）";
}

function toggleAlertSound() {
  alertSoundOn = !alertSoundOn;
  localStorage.setItem(ALERT_SOUND_KEY, alertSoundOn ? "1" : "0");
  syncSoundBtn();
  if (alertSoundOn && "Notification" in window &&
      Notification.permission === "default") {
    Notification.requestPermission().catch(() => {}); // 用户手势内请求权限
  }
  DRRM.toast(
    alertSoundOn ? "告警提示音 + 桌面通知已开启" : "告警提示已关闭",
    alertSoundOn ? "ok" : "info");
}

function playAlertSound() {
  if (!alertSoundOn) return;
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    if (!alertBleepCtx) alertBleepCtx = new Ctx();
    const ctx = alertBleepCtx;
    if (ctx.state === "suspended") ctx.resume();
    const t0 = ctx.currentTime;
    [880, 880, 1320].forEach((f, i) => { // 三声急促、升调收尾的报警音
      const t = t0 + i * 0.18;
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.type = "square";
      o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.15, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.16);
      o.connect(g);
      g.connect(ctx.destination);
      o.start(t);
      o.stop(t + 0.17);
    });
  } catch (e) { /* 音频上下文受限时静默，不影响告警链 */ }
}

function notifyNewHighAlert(row) {
  playAlertSound();
  if (!alertSoundOn) return;
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  try {
    const n = new Notification("🚨 DRRM 高危告警", {
      body: (row.state || "人员") + " · 风险 " + fmtRisk(row.risk_score) +
            " · 优先 " + (row.priority || "—"),
      tag: "drrm-high-alert",
      icon: "/favicon.ico",
    });
    n.onclick = () => { window.focus(); };
    setTimeout(() => n.close(), 15000);
  } catch (e) { /* 受限环境阻止时静默 */ }
}

syncSoundBtn();
const soundBtn = document.getElementById("soundBtn");
if (soundBtn) soundBtn.addEventListener("click", toggleAlertSound);

tickAlerts();
setInterval(tickAlerts, ALERT_POLL_MS);

// ---- C7：全屏切换（演示投屏；按钮在顶栏，切换时联动文案）----
const fsBtn = document.getElementById("fsBtn");
if (fsBtn) {
  fsBtn.addEventListener("click", () => DRRM.toggleFullscreen());
  const syncFsLabel = () => {
    const on = !!(document.fullscreenElement || document.webkitFullscreenElement);
    fsBtn.textContent = on ? "⤢ 退出全屏" : "⛶ 全屏";
  };
  document.addEventListener("fullscreenchange", syncFsLabel);
  document.addEventListener("webkitfullscreenchange", syncFsLabel);
}

// ---- E：作战大屏入口（跳转独立大屏页 /screen，DataV 投屏展示；取代原 body.bigscreen 弱化切换）----
const bsBtn = document.getElementById("bigScreenBtn");
if (bsBtn) {
  bsBtn.addEventListener("click", () => { location.href = "/screen"; });
}

// ---- 帧计数归零（仅内存计数器：不动相机/告警/取证/历史；演示前清掉上万帧号）----
const resetSeqBtn = document.getElementById("resetSeqBtn");
if (resetSeqBtn) {
  resetSeqBtn.addEventListener("click", () => {
    DRRM.confirmDialog({
      title: "重置帧计数",
      message: "将帧序号/成功帧计数归零。仅重置内存计数器，不影响相机、告警、取证与历史记录。确认继续？",
      okText: "归零",
      onOk: async () => {
        try {
          const r = await fetch("/api/system/frame-seq/reset", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: "{}",
          });
          if (!r.ok) { DRRM.toast("归零失败 HTTP " + r.status, "err"); return; }
          const d = await r.json();
          DRRM.toast("帧计数已归零（seq=" + d.seq + "）", "ok");
          tickObserve();   // 立即刷新顶栏/面板上的帧号
        } catch (e) {
          DRRM.toast("归零失败：" + e, "err");
        }
      },
    });
  });
}

// ---- 顶栏云边协同状态（/api/system.cloud · 10s）：云端在线 / 边缘兜底 / 未接入 ----
async function tickCloud() {
  try {
    const r = await fetch("/api/system", { cache: "no-store" });
    if (!r.ok) return;
    const cloud = (await r.json()).cloud || {};
    const chip = $("#chipCloud");
    if (!chip) return;
    const on = !!cloud.enabled;
    const configured = !!cloud.configured_enabled;
    const dot = on ? "on" : (configured ? "warn" : "off");
    chip.classList.remove("on", "off", "warn");
    chip.classList.add(dot);
    chip.innerHTML = (on ? "云端在线" : configured ? "边缘兜底" : "云端未接入") +
      ' <span class="dot ' + dot + '"></span>';
    const last = (cloud.last && cloud.last.ts) ? cloud.last.ts.slice(5, 19) : "—";
    chip.title = "端点 " + (cloud.cloud_endpoint || "—") +
      "\n兜底 " + (cloud.fallback_enabled ? "开启" : "关闭") + " · 最近留痕 " + last;
  } catch (e) { /* 静默：不打断画面轮询 */ }
}
tickCloud();
setInterval(tickCloud, 10000);