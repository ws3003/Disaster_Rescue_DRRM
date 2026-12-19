/* ⑤ AI 决策辅助页：单帧分析（/api/analyze）+ 历史（/api/history）。 */
"use strict";

const $ = (s) => document.querySelector(s);

async function apiGet(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (r.status === 401) { DRRM.onUnauthorized(); throw new Error("未登录"); }
  return { status: r.status, body: await r.json().catch(() => ({})) };
}

async function apiPost(url, body) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
    cache: "no-store",
  });
  if (r.status === 401) { DRRM.onUnauthorized(); throw new Error("未登录"); }
  return { status: r.status, body: await r.json().catch(() => ({})) };
}

function clearHistory() {
  DRRM.confirmDialog({
    title: "清空 AI 决策历史",
    message:
      "确定清空「AI 决策 · 历史」？\n" +
      "（自动分析卡片 + Agent 工具日志 + 云端 x4 日志 + 告警事件流）\n" +
      "注意：告警事件与「告警中心」为同一数据源，会连带清空告警中心的人员告警。\n" +
      "该操作不可恢复！",
    danger: true,
    onOk: async () => {
      try {
        const r = await apiPost("/api/history/clear", {});
        if (r.status !== 200 || !r.body.ok) {
          DRRM.toast("清空失败：" + (r.body.detail || "HTTP " + r.status), "err");
          return;
        }
        const d = r.body.deleted || {};
        DRRM.toast("已清空：AI 留痕 " + d.agent_logs + " 条 · 告警事件 " + d.events + " 条", "ok");
        loadHistory();
      } catch (err) {
        DRRM.toast("清空请求失败：" + err.message, "err");
      }
    },
  });
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
  }[c]));
}
const J = (v) => {
  try { return JSON.stringify(v, null, 2); } catch (e) { return String(v); }
};
const pretty = (v) => (typeof v === "string" ? v : J(v));

function setNotice(msg, isErr) {
  const n = $("#aiNotice");
  if (!msg) { n.classList.add("hidden"); return; }
  n.textContent = msg;
  n.className = "notice " + (isErr ? "err" : "") + " hidden".replace(" hidden", "");
  n.classList.remove("hidden");
}

/* ---------- 单帧分析 ---------- */
let pickedFile = null;

function bindDropzone() {
  const dz = $("#dropzone");
  const input = $("#imageFile");
  input.addEventListener("change", () => {
    pickedFile = input.files[0] || null;
    $("#dzName").textContent = pickedFile ? pickedFile.name : "未选择图片";
  });
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
    const f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) { pickedFile = f; $("#dzName").textContent = f.name; }
  });
}

async function runAnalyze() {
  const btn = $("#analyzeBtn");
  if (!pickedFile) { setNotice("请先选择一张现场图片", true); return; }
  btn.disabled = true;
  const origLabel = btn.textContent;
  btn.textContent = "⏳ 分析中…（云端 VLM+LLM 约 10~15s）";
  try {
    const fd = new FormData();
    fd.append("image", pickedFile);
    const pe = $("#personEvents").value.trim();
    if (pe) fd.append("person_events", pe);
    const r = await fetch("/api/analyze", { method: "POST", body: fd });
    const d = await r.json().catch(() => ({}));
    if (!d.ok) {
      setNotice((d.message || "分析失败 HTTP " + r.status), true);
      return;
    }
    setNotice("", false);
    renderAnalyze(d);
  } catch (err) {
    setNotice("分析请求失败: " + err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = origLabel;
  }
}

function renderAnalyze(d) {
  $("#aiResult").style.display = "";
  const { vlm, llm, contract } = d;
  const sev = (vlm || {}).overall_severity || "—";
  $("#vlmTag").textContent = "severity " + sev;
  $("#vlmPre").textContent = pretty(vlm);

  // LLM 摘要式渲染 + 原始 JSON
  const llmId = contract || llm || {};
  const parts = [];
  if (llmId.event_summary) parts.push("【事件摘要】\n" + llmId.event_summary);
  if (llmId.risk_explanations && llmId.risk_explanations.length)
    parts.push("【风险解释】\n" + Array.isArray(llmId.risk_explanations)
      ? llmId.risk_explanations.map((x) => "· " + x).join("\n") : llmId.risk_explanations);
  if (llmId.rescue_suggestions && llmId.rescue_suggestions.length)
    parts.push("【救援建议】\n" + (Array.isArray(llmId.rescue_suggestions)
      ? llmId.rescue_suggestions.map((x) => "· " + x).join("\n") : llmId.rescue_suggestions));
  parts.push("【原始 LLM 输出】\n" + pretty(llm));
  $("#llmPre").textContent = parts.join("\n\n");

  // Agent 收敛动作
  const props = ((contract && contract.task_proposals) || (llm && llm.task_proposals)) || [];
  const prov = (contract && contract.persons) || [];
  $("#agentPre").textContent =
    "收敛动作（task_proposals）\n" +
    (props.length
      ? props.map((p, i) => (i + 1) + ". " + esc(p.action || "?") +
        " target=" + (p.target === null || p.target === undefined ? "—" : p.target) +
        (p.payload && Object.keys(p.payload).length ? "\n   payload=" + J(p.payload) : "")).join("\n")
      : "（无收敛动作）") +
    "\n\n人员事实（Edge FACT）\n" +
    (prov.length ? J(prov) : "（无）");

  if (d.snapshot_url) {
    $("#shotCard").style.display = "";
    $("#shotImg").src = d.snapshot_url;
  } else {
    $("#shotCard").style.display = "none";
  }

  // 云边可用性徽章
  const cloud = d.contract && d.contract.contract_version
    ? "云端分析返回"
    : "风格化结果";
  $("#aiReady").textContent = "云端 AI " + cloud;
}

/* ---------- 历史分析 ---------- */
let hours = 24;

function sevClass(s) {
  s = String(s || "").toUpperCase();
  return s === "HIGH" ? "evt-sev HIGH" : s === "MEDIUM" || s === "MED" ? "evt-sev MEDIUM"
    : s === "LOW" ? "evt-sev LOW" : "";
}

function renderEvents(list) {
  const feed = $("#evtFeed");
  $("#evtCount").textContent = list.length;
  if (!list.length) { feed.innerHTML = '<span class="empty">（近区间无告警事件）</span>'; return; }
  feed.innerHTML = "";
  for (const e of list) {
    const p = e.payload || {};
    const div = document.createElement("div");
    div.className = "feed-item";
    div.innerHTML =
      '<div class="evt-head"><span class="evt-ts">' + esc(e.ts || "") + "</span>" +
      '<span class="badge">' + esc(e.type || "") + "</span>" +
      '<span class="' + sevClass(e.severity) + '">' + esc(e.severity || "") + "</span>" +
      (e.person_id != null ? '<span class="badge">人 ' + esc(e.person_id) + "</span>" : "") +
      "</div>" +
      '<div>id=' + esc(e.event_id || "") +
      (p.title ? " · " + esc(p.title) : "") +
      (p.state ? " · " + esc(p.state) : "") +
      (p.priority ? " · " + esc(p.priority) : "") +
      (p.risk_score != null ? " · risk=" + Number(p.risk_score).toFixed(3) : "") +
      "</div>";
    feed.appendChild(div);
  }
}

function renderLogs(list) {
  const feed = $("#logFeed");
  $("#logCount").textContent = list.length;
  if (!list.length) { feed.innerHTML = '<span class="empty">（无 Agent 工具日志）</span>'; return; }
  feed.innerHTML = "";
  // 超长输入/输出折叠为可展开的 <details>，避免卡片底部整段 JSON 刷屏（审计留痕不变）
  const LONG_JSON = 600;
  for (const l of list) {
    const isX4 = String(l.tool_name || "").startsWith("x4");
    const div = document.createElement("div");
    div.className = "feed-item";
    const inp = l.input, out = l.output;
    const inpStr = typeof inp === "string" ? inp : J(inp);
    const outStr = typeof out === "string" ? out : J(out);
    let bodyHtml =
      '<div class="evt-head">' +
      '<span class="tool' + (isX4 ? '" style="color:var(--amber)' : "") + '">#' + esc(l.tool_name || "") + "</span>" +
      '<span class="evt-ts">' + esc(l.ts || "") + "</span>" +
      '<span class="badge">' + (l.latency_ms != null ? esc(l.latency_ms) + "ms" : "") + "</span>" +
      "</div>" +
      '<div class="task">task=' + esc(l.task_id || "") + "</div>";
    const preHtml = "<pre>" + esc(inpStr) + "</pre><pre>" + esc(outStr) + "</pre>";
    if ((inpStr.length + outStr.length) > LONG_JSON) {
      bodyHtml += '<details class="log-json"><summary>完整 JSON（输入/输出全文）</summary>' + preHtml + "</details>";
    } else {
      bodyHtml += preHtml;
    }
    div.innerHTML = bodyHtml;
    feed.appendChild(div);
  }
}

/* ---------- 自动分析卡片（实时告警帧 · VLM/LLM/收敛动作 可视化）---------- */
function convHazard(h) {
  if (typeof h === "string") return h;
  if (h && typeof h === "object") return h.brief || h.type || J(h);
  return J(h);
}
function convStr(x) {
  if (typeof x === "string") return x;
  if (x && typeof x === "object" && typeof x.reason === "string") return x.reason;
  return J(x);
}
function autoKey(l) {
  return String(l.log_id != null ? l.log_id : l.task_id || l.ts || "");
}

const autoCards = new Map(); // autoKey -> 自动分析卡片节点（增量渲染用）

function renderAutoAnalyze(list) {
  const box = $("#autoCards");
  if (!box) return;
  const autos = (list || []).filter((l) => l.tool_name === "auto_analysis");
  const count = $("#autoCount");
  if (count) count.textContent = autos.length;

  // 先清掉占位「加载中… / 暂无自动分析」文本（仅无卡片时才显示）
  box.querySelectorAll(".empty").forEach((el) => el.remove());

  if (!autos.length) {
    box.innerHTML = '<span class="empty">（暂无自动分析；实时监控出现高危人员后自动生成）</span>';
    autoCards.clear();
    return;
  }

  // 1) 移除已消失的卡片（清空历史 / AI 历史清空后）
  const live = new Set(autos.map(autoKey));
  for (const key of autoCards.keys()) {
    if (!live.has(key)) {
      const el = autoCards.get(key);
      el.remove();
      autoCards.delete(key);
    }
  }

  // 2) 只插入新卡片，已有卡片原地不动（→ 15s 轮询不再整块重建，取证帧图不反复重载/闪烁）
  //    注意：prepend 是逐个插到最前，若按列表「新→旧」遍历会倒序，故从最旧开始插，
  //    最终 DOM 序仍为 新→旧，与原 appendChild 行为一致。
  const insertOrder = [...autos].reverse();
  for (const l of insertOrder) {
    const key = autoKey(l);
    if (autoCards.has(key)) continue;
    const card = buildAutoCard(l);
    autoCards.set(key, card);
    box.prepend(card);
  }
}

function buildAutoCard(l) {
  let out = l.output && typeof l.output === "object" ? l.output : {};
  if (typeof l.output === "string") {
    try { out = JSON.parse(l.output) || {}; } catch (e) { out = {}; }
  }
  const vlm = out.vlm || {};
  const contract = out.contract || {};
  const llm = out.llm || {};
  const sev = String(vlm.overall_severity || "—").toUpperCase();
  const mediaId = out.media_id || "";

  const card = document.createElement("div");
  card.className = "card ai-auto-card";

  // 头部
  const head = document.createElement("div");
  head.className = "evt-head";
  head.innerHTML =
    '<span class="tool">#auto_analysis</span>' +
    '<span class="evt-ts">' + esc(l.ts || "") +
    (l.latency_ms != null ? " · " + esc(l.latency_ms) + "ms" : "") + "</span>" +
    '<span class="badge">' + esc(l.task_id || "") + "</span>";
  card.appendChild(head);

  if (out.error) {
    const er = document.createElement("div");
    er.className = "ov-err";
    er.textContent = "分析失败: " + String(out.error || "");
    card.appendChild(er);
  } else {
    // 主体：左侧取证帧图 + 右侧结构化摘要
    const row = document.createElement("div");
    row.className = "ai-auto-row";
    if (mediaId) {
      const imgWrap = document.createElement("div");
      imgWrap.className = "ai-auto-img";
      imgWrap.innerHTML = '<img src="/api/media/' + encodeURIComponent(mediaId) +
        '/file" alt="取证帧" loading="lazy">';
      row.appendChild(imgWrap);
    }
    const info = document.createElement("div");
    info.className = "ai-auto-info";
    let html = '<div class="ai-auto-sev">severity ' + esc(sev) + "</div>";
    if (vlm.scene_type != null && vlm.scene_type !== "") {
      html += '<div class="ai-auto-line">场景 <b>' + esc(vlm.scene_type) + "</b></div>";
    }
    const hazards = Array.isArray(vlm.hazards) ? vlm.hazards : [];
    if (hazards.length) {
      html += '<div class="ai-auto-line">危险因素</div><ul class="ai-auto-list">' +
        hazards.map((h) => "<li>" + esc(convHazard(h)) + "</li>").join("") + "</ul>";
    }
    if (vlm.environment_note) {
      html += '<div class="ai-auto-note">' + esc(vlm.environment_note) + "</div>";
    }
    const summary = contract.event_summary || llm.event_summary;
    if (summary) {
      html += '<div class="ai-auto-summary">' + esc(summary) + "</div>";
    }
    const riskEx = (contract.risk_explanations && contract.risk_explanations.length)
      ? contract.risk_explanations : (llm.risk_explanations || []);
    if (riskEx.length) {
      html += '<div class="ai-auto-line">风险解释</div><ul class="ai-auto-list">' +
        riskEx.map((x) => "<li>" + esc(convStr(x)) + "</li>").join("") + "</ul>";
    }
    const sugg = (contract.rescue_suggestions && contract.rescue_suggestions.length)
      ? contract.rescue_suggestions : (llm.rescue_suggestions || []);
    if (sugg.length) {
      html += '<div class="ai-auto-line">救援建议</div><ul class="ai-auto-list">' +
        sugg.map((s) => "<li>" + esc(typeof s === "string" ? s : J(s)) + "</li>").join("") + "</ul>";
    }
    const props = (contract.task_proposals || llm.task_proposals || []).slice(0, 5);
    if (props.length) {
      html += '<div class="ai-auto-line">Agent 收敛动作</div><ul class="ai-auto-list">' +
        props.map((p) => "<li>" + esc((p.action || "?") +
          " → person " + (p.target == null ? "—" : p.target)) + "</li>").join("") + "</ul>";
    }
    info.innerHTML = html;
    row.appendChild(info);
    card.appendChild(row);

    // 原始 JSON（折叠）
    const det = document.createElement("details");
    det.className = "ai-auto-details";
    const sum = document.createElement("summary");
    sum.textContent = "原始 VLM / LLM / 契约 JSON";
    det.appendChild(sum);
    const pre = document.createElement("pre");
    pre.className = "pre-box";
    pre.style.margin = "4px 0 0";
    pre.textContent = J({ vlm, llm, contract });
    det.appendChild(pre);
    card.appendChild(det);
  }
  return card;
}

/* ---------- 云边结果对比：本地 /api/observe vs 云端最新 x4_infer 留痕 ----------
   云端 x4_infer 日志不含逐人明细，只含 detection_count/provider/success/fallback/
   latency → 对拍定位在「数量 + 回退状态」粒度（逐人对拍需后端扩展，暂不做）。 */
function cmpSet(id, v) {
  const el = document.getElementById(id);
  if (el) el.textContent = String(v == null || v === "" ? "—" : v);
}
function parseX4Out(o) {
  if (!o) return {};
  if (typeof o === "string") { try { return JSON.parse(o); } catch (e) { return {}; } }
  return (typeof o === "object" && o) ? o : {};
}

// 本地帧与云端推理帧的时间差（秒）；任一时间戳不可解析返回 null
function tsGapSec(a, b) {
  if (!a || !b) return null;
  const ta = Date.parse(String(a));
  const tb = Date.parse(String(b));
  if (Number.isNaN(ta) || Number.isNaN(tb)) return null;
  return Math.round(Math.abs(ta - tb) / 1000);
}
function fmtGap(s) {
  if (s == null) return "";
  if (s < 60) return s + "秒";
  return Math.floor(s / 60) + "分" + (s % 60 ? (s % 60) + "秒" : "");
}
// 云端可比对数：新日志 person_count（人口径）优先；旧日志退化为 detection_count（含非人）
function cloudPersonCount(o) {
  if (!o) return null;
  if (o.person_count != null) return Number(o.person_count);
  if (o.detection_count != null) return Number(o.detection_count);
  return null;
}

async function loadCompare() {
  let local = null;
  let x4rows = [];
  try {
    const r = await fetch("/api/observe", { cache: "no-store" });
    if (r.ok && r.status !== 401) local = await r.json();
  } catch (e) { /* 静默：不打断轮询 */ }
  try {
    // tool=x4：后端只返回 x4_* 日志，避免 memory/其它工具日志把最近的 x4 挤出窗口
    const r = await fetch("/api/history?hours=24&logs=300&tool=x4", { cache: "no-store" });
    if (r.ok && r.status !== 401) {
      const h = await r.json();
      x4rows = (h.agent_logs || []).filter(
        (l) => String(l.tool_name || "").startsWith("x4") && l.output != null);
    }
  } catch (e) { /* 静默 */ }

  // agent_logs 按 log_id DESC（新→旧）：x4rows[0] = 最新一条
  const last = x4rows.length ? x4rows[0] : null;
  // 最近一次「真实云端推理」（provider=cloud 且成功且未回退）
  let lastCloud = null;
  for (const l of x4rows) {
    const o = parseX4Out(l.output);
    if (o.success !== false && String(o.provider || "").toLowerCase() === "cloud" && !o.fallback_used) {
      lastCloud = l;
      break;
    }
  }
  const cur = last ? parseX4Out(last.output) : {};
  const cl = lastCloud ? parseX4Out(lastCloud.output) : {};
  let inState = "";
  if (last && last.input != null) {
    if (typeof last.input === "object" && last.input) inState = String(last.input.state || "");
    else { try { inState = String(JSON.parse(last.input).state || ""); } catch (e) { inState = ""; } }
  }

  const persons = (local && Array.isArray(local.persons)) ? local.persons : [];
  cmpSet("cmpLocalTs", local ? (local.ts || "") : "");
  cmpSet("cmpLocalCount", persons.length);
  let maxRisk = null;
  const stateDist = {};
  for (const p of persons) {
    if (p.risk_score != null && (maxRisk == null || Number(p.risk_score) > maxRisk)) maxRisk = Number(p.risk_score);
    const s = p.state || "?";
    stateDist[s] = (stateDist[s] || 0) + 1;
  }
  cmpSet("cmpLocalMax", maxRisk == null ? "—" : maxRisk.toFixed(2));
  // 有帧但无人：明确写「画面内暂无人员」，避免被误读成接口无数据
  cmpSet("cmpLocalStates", persons.length === 0 && local
    ? "（画面内暂无人员）"
    : (Object.keys(stateDist).length
      ? Object.entries(stateDist).map(([k, v]) => esc(k) + "×" + v).join("，") : "—"));

  const cloudCnt = cloudPersonCount(cur);
  const cloudPersonBased = !!cur.person_count;
  const oldCnt = cloudPersonCount(cl);
  const oldPersonBased = !!cl.person_count;

  // 时间差：本地帧（"现在"）vs 云端选中帧；差即画面变化窗口，过大时结论降级
  const gapCur = tsGapSec(local && local.ts, last && last.ts);
  const gapOld = tsGapSec(local && local.ts, lastCloud && lastCloud.ts);
  const timeNote = (gapCur != null && gapCur > 30)
    ? " <span class='dim'>（云端帧比本地早约 " + fmtGap(gapCur) + "，画面已有变化，数量差异仅供参考）</span>"
    : "";

  const provider = String(cur.provider || "—");
  const provNote = (cur.fallback_used ? "（回退）" : "")
    + (inState === "cloud_cooldown" ? "（云端冷却）" : "");
  cmpSet("cmpCloudTs", last
    ? ((last.ts || "") + (gapCur != null && gapCur >= 1 ? " · 相隔 " + fmtGap(gapCur) : ""))
    : "");
  cmpSet("cmpCloudCount", last
    ? (cloudCnt != null
        ? cloudCnt + (cloudPersonBased ? " 人" : " 目标（含非人）")
        : "—")
    : "—");
  cmpSet("cmpCloudModel", cur.model_id || cl.model_id || "—");
  cmpSet("cmpCloudProvider", last ? (provider + provNote) : "—");
  cmpSet("cmpCloudLatency", last && last.latency_ms != null ? last.latency_ms + "ms" : "—");

  const verdict = document.getElementById("cmpVerdict");
  if (!verdict) return;
  const nLocal = persons.length;
  const isRealCloud = !!last
    && cur.success !== false && provider.toLowerCase() === "cloud" && !cur.fallback_used;

  function cloudTag(cnt, personBased) {
    if (cnt == null) return "<b>—</b>";
    if (nLocal === cnt) {
      return "<b class='ok'>" + cnt + (personBased ? " 人 · 数量一致</b>" : " 目标 · 数量一致</b>");
    }
    return "<b class='diff'>" + cnt + (personBased ? " 人 · 数量不一致（差 " : " 目标 · 数量不一致（差 ")
      + Math.abs(nLocal - cnt) + "）</b>";
  }

  let html;
  if (!local && !last) {
    html = "暂无对比数据：本地感知与云端 X4 均不可用（需登录且感知管线运行）。";
  } else if (local && !last) {
    html = "仅本地感知可用（本地 <b class='ok'>" + nLocal + " 人</b>）；暂无云端 x4 推理留痕，可能未启用云端或尚未触发推理。";
  } else if (last && !local) {
    html = "仅云端 X4 可用（" + esc(provider) + "，识别 " +
      (cloudCnt != null
        ? cloudCnt + (cloudPersonBased ? " 人" : " 个目标（口径含非人）")
        : "—") +
      "）；本地感知接口不可用。";
  } else if (isRealCloud) {
    html = "云端真实推理正常：本地识别 <b class='ok'>" + nLocal + " 人</b> vs 云端 " +
      cloudTag(cloudCnt, cloudPersonBased) +
      (cloudPersonBased ? "" : "（该日志为旧版总数口径，含非人目标，请以新日志为准）") +
      "。" + timeNote;
  } else if (lastCloud) {
    const note = inState === "cloud_cooldown" ? "云端冷却中" : "云端不可达";
    const ago = (lastCloud && gapOld != null) ? " · 比本地早约 " + fmtGap(gapOld) : "";
    const oldTag = oldCnt != null
      ? (nLocal === oldCnt
          ? "<b class='ok'>" + oldCnt + (oldPersonBased ? " 人 · 与本地 " + nLocal + " 人数量一致</b>" : " 目标 · 与本地 " + nLocal + " 人一致</b>")
          : "<b class='diff'>" + oldCnt + (oldPersonBased ? " 人 · 本地 " + nLocal + " 人 · 差 " : " 目标 · 本地 " + nLocal + " 人 · 差 ") + Math.abs(nLocal - oldCnt) + "）</b>")
      : "<b>—</b>";
    html = "当前为<b class='off'>边缘兜底</b>（" + note + "，provider=" + esc(provider) + "）；" +
      "最近一次真实云端推理（" + (lastCloud.ts || "").slice(5, 19) + ago + "）识别 " + oldTag +
      (oldPersonBased ? "" : "（旧日志总数口径，含非人目标）") +
      "；边缘兜底保证感知不断，云端恢复后自动回到对拍。";
  } else {
    html = "当前为<b class='off'>边缘兜底</b>（provider=" + esc(provider) +
      "）；已按 tool=x4 拉取留痕，期间无真实云端推理（云端长期未接通或从未成功）；" +
      "感知由本地边缘保障，云端恢复后自动进入云边对拍。";
  }
  verdict.innerHTML = html;
}

async function loadHistory() {
  try {
    const res = await apiGet("/api/history?hours=" + hours + "&logs=80");
    if (res.status !== 200 || !res.body.ok) {
      $("#evtFeed").innerHTML = '<span class="empty">加载失败 ' + res.status + "</span>";
      return;
    }
    renderEvents(res.body.events || []);
    renderLogs(res.body.agent_logs || []);
    renderAutoAnalyze(res.body.agent_logs || []);
  } catch (err) {
    $("#evtFeed").innerHTML = '<span class="empty">' + esc(err.message) + "</span>";
  }
}

/* ---------- 启动 ---------- */
function bindReload() {
  $("#reloadHist").addEventListener("click", loadHistory);
  document.querySelectorAll("[data-hours]").forEach((b) => {
    b.addEventListener("click", () => {
      hours = Number(b.dataset.hours);
      document.querySelectorAll("[data-hours]")
        .forEach((x) => x.classList.toggle("active", x === b));
      loadHistory();
    });
  });
}

/* 实时告警 → VLM/LLM 自动分析结果的自动展示：
   新高危人员进画面后，auto_analysis 云端链约 10~15s 落库；
   定时轮询 /api/history 让新卡片自动出现，无需手点刷新。
   轮询只做本地查询，不会触发新的云端分析（分析由 Agent 冷却保证频率）。 */
function startAutoRefresh(intervalMs) {
  let timer = null;
  setInterval(() => {
    if (document.visibilityState === "hidden") return; // 切后台不空转
    loadHistory();
    loadCompare();
  }, intervalMs);
}

document.addEventListener("DOMContentLoaded", () => {
  bindDropzone();
  $("#analyzeBtn").addEventListener("click", runAnalyze);
  bindReload();
  $("#clearHistory").addEventListener("click", clearHistory);
  loadHistory();
  loadCompare();
  startAutoRefresh(15000); // 15s 轮询更新历史/自动分析卡片
});