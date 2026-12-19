/* ⑦ 系统状态页：/api/system 真值聚合渲染，5s 自动刷新。 */
"use strict";

const $ = (s) => document.querySelector(s);

const OK = '<span class="is-ok">在线</span>';
const OFF = '<span class="is-err">离线</span>';
const WARN = '<span class="is-warn">降级</span>';

async function load() {
  try {
    const r = await fetch("/api/system", { cache: "no-store" });
    if (r.status === 401) { DRRM.onUnauthorized(); return; }
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    render(d);
    $("#sysNotice").classList.add("hidden");
  } catch (err) {
    $("#sysNotice").textContent = "加载失败: " + err.message;
    $("#sysNotice").classList.remove("hidden");
  }
}

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
  }[c]));
}
const badge = (label, ok) =>
  '<span class="badge ' + (ok ? "badge-ok" : "badge-err") + '">' + label + "</span>";

function render(d) {
  /* 进程 */
  $("#pid").textContent = d.pid ?? "—";
  $("#uptime").textContent = fmtUptime(d.uptime_s);
  $("#version").textContent = d.version || "—";
  $("#source").textContent = d.source || "—";

  /* 相机 / 管线 */
  const fb = d.framebus || {};
  const pl = d.pipeline || {};
  $("#cam").innerHTML = pl.last_error ? WARN : (pl.source_online === false ? OFF : OK);
  $("#pseq").textContent = fb.seq ?? "—";
  $("#fps").textContent = pl.fps ?? "—";
  $("#okFrames").textContent = pl.ok_frames ?? "—";
  $("#fbFrames").textContent = pl.fallback_frames ?? "—";
  $("#lastErr").textContent = pl.last_error || "—";
  $("#lastErr").className = pl.last_error ? "err" : "err none";

  /* 传感器 */
  const sensor = d.sensor || {};
  const sr = $("#sensorRows");
  sr.innerHTML = "";
  const sensors = sensor.sensors || {};
  const ids = Object.keys(sensors);
  if (!ids.length) {
    sr.innerHTML = '<div class="empty">（无传感器记录）</div>';
  } else {
    for (const sid of ids) {
      const s = sensors[sid];
      const ok = s.status === "online";
      const div = document.createElement("div");
      div.style.cssText = "display:flex;gap:8px;align-items:center;font-size:12px;padding:3px 0";
      div.innerHTML =
        "<span>" + esc(sid) + "</span>" +
        badge(ok ? "在线" : "离线", ok) +
        (s.fault_type ? '<span class="is-err">' + esc(s.fault_type) + "</span>" : "") +
        (s.consecutive_failures > 0 ? '<span class="badge badge-warn">连续失败 ' + esc(s.consecutive_failures) + "</span>" : "") +
        "<span style='color:var(--dim)'>" + esc(s.updated_at || "") + "</span>";
      sr.appendChild(div);
    }
  }
  const lr = sensor.latest_reading;
  $("#lastReading").textContent = lr
    ? "最近读数  " + ((lr.temperature != null) ? Number(lr.temperature).toFixed(1) + "°C" : "—")
      + " · " + ((lr.humidity != null) ? Number(lr.humidity).toFixed(0) + "%" : "—")
      + " · " + (lr.device_captured_at || "")
    : "尚无读数";

  /* 云端 */
  const cloud = d.cloud || {};
  $("#x4enabled").innerHTML = badge(cloud.enabled ? "启用" : "关闭", !!cloud.enabled);
  $("#x4endpoint").textContent = cloud.cloud_endpoint || "（未配置）";
  $("#x4fallback").textContent = cloud.fallback_enabled ? "开启" : "关闭";
  const last = cloud.last;
  $("#x4last").innerHTML = last
    ? esc(String(last.ts || "")) + " " + esc(String(last.tool_name || ""))
    : "（无 x4 日志）";

  /* Agent */
  const agent = d.agent || {};
  $("#agentTool").textContent = agent.last_log_tool || "—";
  $("#agentTs").textContent = agent.last_log_ts || "—";

  /* C4 outbox */
  const dbv = d.db || {};
  const ob = $("#outboxRows");
  ob.innerHTML = "";
  const pending = dbv.outbox_pending || 0;
  const rw = dbv.outbox_retry_wait || 0;
  const succ = dbv.outbox_success || 0;
  ob.innerHTML =
    '<div style="font-size:12px;padding:2px 0">待同步 <b class="' + (pending ? "is-warn" : "is-ok") + '">' + pending + "</b></div>" +
    '<div style="font-size:12px;padding:2px 0">重试等待 <b class="' + (rw ? "is-warn" : "") + '">' + rw + "</b></div>" +
    '<div style="font-size:12px;padding:2px 0">已同步 <b class="is-ok">' + succ + "</b></div>";

  /* DB */
  const dr = $("#dbRows");
  dr.innerHTML = "";
  const sizeBadge = document.createElement("span");
  sizeBadge.className = "badge";
  sizeBadge.textContent = "大小 " + fmtBytes(dbv.size_bytes || 0);
  dr.appendChild(sizeBadge);
  for (const key of Object.keys(dbv)) {
    if (key === "size_bytes" || key.startsWith("outbox_")) continue;
    const span = document.createElement("span");
    span.className = "badge";
    span.textContent = key.replace("table_", "") + " " + (dbv[key] == null ? "—" : dbv[key]);
    dr.appendChild(span);
  }

  /* 总览徽章 */
  let overall;
  if (pl.last_error || (cloud.cloud_endpoint && cloudsDown(cloud))) overall = WARN;
  else overall = badge("运行正常", true);
  $("#sysOverall").innerHTML = "总体 " + overall;
}

function cloudsDown(cloud) {
  // x4 启用但无任何日志（可能是云端未连通）
  return (cloud.enabled && !cloud.logs);
}

function fmtUptime(s) {
  if (s == null) return "—";
  s = Math.max(0, Math.floor(s));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  return (d ? d + "d " : "") + h + "h " + m + "m " + (s % 60) + "s";
}
function fmtBytes(b) {
  if (b == null) return "—";
  if (b < 1024) return b + " B";
  if (b < 1048576) return (b / 1024).toFixed(1) + " KiB";
  return (b / 1048576).toFixed(1) + " MiB";
}

document.addEventListener("DOMContentLoaded", () => {
  $("#reloadSys").addEventListener("click", load);
  load();
  setInterval(load, 5000);
});