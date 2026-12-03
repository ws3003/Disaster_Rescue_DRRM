/* D5 告警中心页：列表（分类/分页）+ 详情抽屉（复用 /api/alerts 系列）。 */
"use strict";

const $ = (s) => document.querySelector(s);

let cat = "";
let page = 1;
let pageSize = 20;
let total = 0;

async function apiGet(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (r.status === 401) { DRRM.onUnauthorized(); throw new Error("未登录"); }
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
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

function clearAlerts() {
  const label = cat === "person" ? "人员告警"
    : cat === "sensor_environment" ? "环境告警" : "全部告警";
  DRRM.confirmDialog({
    title: "清空告警",
    message: "确定清空「告警中心 · " + label + "」？（平台内共 " + total + " 条）\n该操作不可恢复！",
    danger: true,
    onOk: async () => {
      try {
        const r = await apiPost("/api/alerts/clear", { category: cat });
        if (r.status !== 200 || !r.body.ok) {
          DRRM.toast("清空失败：" + (r.body.detail || "HTTP " + r.status), "err");
          return;
        }
        page = 1;
        await load();
        const d = r.body.deleted || {};
        DRRM.toast("已清空告警：人员 " + d.person + " 条 · 环境 " + d.sensor + " 条", "ok");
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

function sevClass(sev) {
  const s = String(sev || "").toUpperCase();
  if (s === "HIGH") return "risk-high";
  if (s === "MEDIUM" || s === "MED") return "risk-med";
  if (s === "LOW") return "risk-low";
  return "";
}

function rowTitle(a) {
  if (a.category === "person") {
    const parts = [a.state, a.priority];
    if (a.risk_score != null) parts.push("risk=" + Number(a.risk_score).toFixed(2));
    return a.title || (parts.filter(Boolean).join("  ") || a.type);
  }
  const parts = [];
  if (a.temperature != null) parts.push("温度 " + a.temperature + "°C");
  if (a.humidity != null) parts.push("湿度 " + a.humidity + "%");
  if (a.threshold != null) parts.push("阈值 " + a.threshold);
  return parts.join("  ") || a.type;
}

async function load() {
  const url = "/api/alerts?page=" + page
    + (cat ? "&category=" + encodeURIComponent(cat) : "");
  const d = await apiGet(url);
  const list = d.data || [];
  const meta = d.meta || {};
  total = meta.total || 0;
  page = meta.page || 1;
  if (meta.page_size) pageSize = meta.page_size;
  render(list);
  renderPager();
  $("#alertCount").textContent = "共 " + total + " 条";
}

// 钉钉送达回执缓存（key = event_id，来自 /api/alert-echoes）
let echoes = new Map();
let echLoaded = false;

function render(list) {
  const tb = $("#rows");
  if (!list.length) {
    tb.innerHTML = '<tr class="empty-row"><td colspan="6">（无告警）</td></tr>';
    return;
  }
  tb.innerHTML = "";
  for (const a of list) {
    const tr = document.createElement("tr");
    tr.className = "row";
    tr.addEventListener("click", () => openDetail(a.alert_key));
    const ts = a.ts || a.occurred_at || a.received_at || a.device_captured_at || "";
    const severity = a.severity || (a.category === "sensor_environment" ? (a.status || "") : "");
    tr.innerHTML =
      "<td>" + esc(ts) + "</td>" +
      "<td>" + esc(a.category === "person" ? "人员告警" : "环境告警") + "</td>" +
      "<td class='" + sevClass(severity) + "'>" + esc(severity) + "</td>" +
      "<td>" + esc(rowTitle(a)) + "</td>" +
      "<td>" + esc(a.status || "—") + "</td>";
    tr.appendChild(renderDeliveryTd(a));
    tb.appendChild(tr);
  }
}

function renderDeliveryTd(a) {
  const td = document.createElement("td");
  td.className = "delivery";
  if (a.category !== "person" || !a.alert_key || !a.alert_key.startsWith("person:")) {
    td.textContent = "—";
    return td;
  }
  const eid = a.alert_key.slice("person:".length);
  const ech = echoes.get(eid);
  const setCell = (text, title) => {
    td.textContent = text;
    if (title) td.title = title;
  };
  if (!ech) {
    setCell(echLoaded ? "—" : "…", echLoaded ? "（暂无回执）" : "加载中…");
  } else if (ech.dingtalk_ok) {
    setCell("钉钉✅", "已送达钉钉" + (ech.first_sent_at ? " @ " + ech.first_sent_at : ""));
  } else {
    setCell("钉钉⚠️", ech.dingtalk_error ? "送达失败：" + ech.dingtalk_error : "送达失败");
  }
  return td;
}

async function loadEchoes() {
  try {
    const d = await apiGet("/api/alert-echoes");
    const m = d.echoes || {};
    const out = new Map();
    for (const k of Object.keys(m)) out.set(k, m[k]);
    echoes = out;
    echLoaded = true;
    load().catch(console.warn);   // 刷新已渲染行
    updateDrawerDelivery();       // 已打开的抽屉：同步送达状态
  } catch (err) {
    echLoaded = true;
    load().catch(console.warn);
    updateDrawerDelivery();
  }
}

function renderPager() {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  $("#pageInfo").textContent = "第 " + page + " / " + pages + " 页";
  $("#prev").disabled = page <= 1;
  $("#next").disabled = page >= pages;
}

function kvRow(label, value, cls, tdClass) {
  return "<tr" + (cls ? ' class="' + cls + '"' : "") + ">" +
    "<td>" + esc(label) + "</td>" +
    "<td" + (tdClass ? ' class="' + tdClass + '"' : "") + ">" +
    (value == null || value === "" ? "—" : value) + "</td></tr>";
}

function sevBadge(sev) {
  const s = String(sev || "").toUpperCase();
  const cls = s === "HIGH" || s === "CRITICAL" ? "risk-high"
    : s === "MEDIUM" || s === "MED" ? "risk-med"
    : s === "LOW" ? "risk-low" : "";
  return '<span class="badge ' + cls + '">' + esc(s || "—") + "</span>";
}

function deliveryLine(eid) {
  const ech = echoes.get(eid);
  if (!ech) return '钉钉 <span class="dim">' + (echLoaded ? "暂无回执" : "…") + "</span>";
  if (ech.dingtalk_ok) {
    return "钉钉 ✅" + (ech.first_sent_at ? ' <span class="dim">@ ' + esc(ech.first_sent_at) + "</span>" : "");
  }
  return "钉钉 ⚠️" + (ech.dingtalk_error ? ' <span class="dim">' + esc(ech.dingtalk_error) + "</span>" : "");
}

function rawBlock(obj) {
  return '<details class="raw-toggle">' +
    "<summary>查看原始数据</summary>" +
    '<pre class="pre-box">' + esc(JSON.stringify(obj, null, 2)) + "</pre>" +
    "</details>";
}

function renderPersonDetail(a, related) {
  const eid = a.alert_key.slice("person:".length);
  let html =
    '<div class="drawer-sec">' +
      '<span class="drawer-kind">🚨 人员告警</span> ' + sevBadge(a.severity) +
    "</div>" +
    '<table class="kv">' +
      kvRow("时间", esc(a.ts || "")) +
      kvRow("事件类型", esc(a.type || "")) +
      kvRow("人员 ID", esc(a.person_id)) +
      kvRow("状态", esc(a.state || "—")) +
      kvRow("优先级", '<span class="prio-' + esc(String(a.priority || "LOW")) + '">' + esc(a.priority || "—") + "</span>") +
      kvRow("风险分数", a.risk_score == null ? "—" :
        '<span class="risk-c risk-' + riskCls(a.risk_score) + '">' + Number(a.risk_score).toFixed(2) + "</span>") +
      kvRow("送达", deliveryLine(eid), "", "drawer-delivery") +
    "</table>";

  // 现场取证图（ref_id = 该告警 event_id）
  html += '<div class="drawer-sec">现场取证图</div>';
  const mediaHost = document.createElement("div");
  mediaHost.id = "drawerMedia";
  mediaHost.textContent = "…";
  html += mediaHost.outerHTML;
  fetch("/api/media?source=person&ref_id=" + encodeURIComponent(eid) + "&page_size=1",
        { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      const item = d && d.items && d.items[0];
      const host = $("#drawerMedia");
      if (!host) return;
      if (item && item.media_id) {
        host.innerHTML = '<a href="/media">' +
          '<img class="drawer-media-img" src="/api/media/' +
          encodeURIComponent(item.media_id) + '/file" alt="取证图">' +
          "<div class='dim'>取证 " + esc(item.media_id) + "</div></a>";
      } else {
        host.textContent = "（该告警无取证图）";
      }
    })
    .catch(() => {
      const host = $("#drawerMedia");
      if (host) host.textContent = "（取证图加载失败）";
    });
  return html + rawBlock({ detail: a, related });
}

function renderSensorDetail(a, related) {
  const readings = (related && related.readings) || [];
  let html =
    '<div class="drawer-sec">' +
      '<span class="drawer-kind">🌡️ 环境告警</span> ' + sevBadge(a.severity) +
    "</div>" +
    '<table class="kv">' +
      kvRow("时间", esc(a.occurred_at || a.received_at || a.device_captured_at || "")) +
      kvRow("状态", esc(a.status || "—")) +
      kvRow("温度", a.temperature == null ? "—" : esc(String(a.temperature)) + " °C") +
      kvRow("湿度", a.humidity == null ? "—" : esc(String(a.humidity)) + " %") +
      kvRow("阈值", esc(a.threshold)) +
      kvRow("恢复正常", esc(a.resolved_at || "—")) +
      kvRow("读数 ID", esc(a.reading_id || "—")) +
    "</table>";

  if (readings.length) {
    html += '<div class="drawer-sec">关联读数</div><div class="feed">';
    for (const r of readings) {
      html += '<div class="feed-item">' +
        esc(r.sensor_id || "?") + " · " +
        (r.temperature == null ? "—" : r.temperature + "°C") +
        (r.humidity != null ? " / " + r.humidity + "%" : "") +
        ' <span class="dim">@ ' + esc(r.device_captured_at || "") + "</span></div>";
    }
    html += "</div>";
  }
  return html + rawBlock({ detail: a, related });
}

function riskCls(v) {
  if (v == null) return "unknown";
  if (v >= 0.60) return "high";
  if (v >= 0.45) return "med";
  return "low";
}

let drawerKey = null;

async function openDetail(key) {
  drawerKey = key;
  try {
    const detail = await apiGet("/api/alerts/" + encodeURIComponent(key));
    const related = await apiGet("/api/alerts/" + encodeURIComponent(key) + "/related");
    const a = detail.data || {};
    const body = $("#drawerBody");
    body.innerHTML = a.category === "person"
      ? renderPersonDetail(a, related.data || {})
      : renderSensorDetail(a, related.data || {});
    body.scrollTop = 0;
    $("#drawer").classList.remove("hidden");
  } catch (err) {
    console.warn("detail:", err);
  }
}

function closeDetail() {
  drawerKey = null;
  $("#drawer").classList.add("hidden");
}

// 回执轮询到新数据时，只刷新已打开抽屉里的「送达」一格（避免整卡重建/图片闪烁）
function updateDrawerDelivery() {
  const td = document.querySelector("#drawerBody .drawer-delivery");
  if (!td || !drawerKey) return;
  const eid = drawerKey.indexOf("person:") === 0 ? drawerKey.slice(7) : null;
  if (eid == null) return;
  td.innerHTML = deliveryLine(eid);
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".tab").forEach((b) => {
    b.addEventListener("click", () => {
      cat = b.dataset.cat || "";
      page = 1;
      document.querySelectorAll(".tab")
        .forEach((x) => x.classList.toggle("active", x === b));
      load().catch(console.warn);
    });
  });
  $("#prev").addEventListener("click", () => {
    if (page > 1) { page -= 1; load().catch(console.warn); }
  });
  $("#next").addEventListener("click", () => {
    page += 1; load().catch(console.warn);
  });
  $("#clearAlerts").addEventListener("click", clearAlerts);
  $("#drawerClose").addEventListener("click", closeDetail);
  $("#drawer").addEventListener("click", (e) => {
    if (e.target.id === "drawer") closeDetail();
  });
  load().catch(console.warn);
  loadEchoes().catch(console.warn);
  // 送达回执 5s 轮询：钉钉发送完成前显示“…”，完成后自动刷新为 ✅/⚠️
  setInterval(() => loadEchoes().catch(console.warn), 5000);
  // A1→A2 闭环：首页浮卡点击带 ?key=<alert_key>，进页自动打开对应抽屉
  const k = new URLSearchParams(location.search).get("key");
  if (k) openDetail(k).catch(console.warn);
});