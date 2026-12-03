/* ④ 取证档案页：media_evidence 列表/筛选/分页 + 图片·视频播放（登录会话保护）。 */
"use strict";

const $ = (s) => document.querySelector(s);

let source = "", status = "", upload = "", page = 1, pageSize = 24, total = 0;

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

function clearMedia() {
  const label = source ? (source === "person" ? "人员" : "环境") : "全部";
  DRRM.confirmDialog({
    title: "清空取证档案",
    message: "确定清空「取证档案 · " + label + "来源」（共 " + total + " 条，含磁盘上的图片/录像文件）？\n该操作不可恢复！",
    danger: true,
    onOk: async () => {
      try {
        const r = await apiPost("/api/media/clear", { source });
        if (r.status !== 200 || !r.body.ok) {
          DRRM.toast("清空失败：" + (r.body.detail || "HTTP " + r.status), "err");
          return;
        }
        page = 1;
        await load();
        DRRM.toast("已清空取证档案：" + r.body.deleted + " 条，删除文件 " + r.body.files_removed + " 个" +
          (r.body.files_failed ? "（" + r.body.files_failed + " 个文件删除失败）" : ""), "ok");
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

function statusBadge(label, val) {
  if (!val) return '<span class="badge badge-muted">' + label + " —</span>";
  let cls = "";
  if (val === "success") cls = "badge-ok";
  else if (val === "failed" || val === "error") cls = "badge-err";
  else if (["pending", "processing", "uploading", "retry_wait"].includes(val)) cls = "badge-warn";
  return '<span class="badge ' + cls + '" title="' + label + '">' + label + ":" + esc(val) + "</span>";
}

function mediaTypeTag(m) {
  if (m.media_type === "image") return '<span class="badge">🖼 图片</span>';
  if (m.media_type === "video") return '<span class="badge">🎬 录像</span>';
  return '<span class="badge">' + esc(m.media_type || "?") + "</span>";
}

function render(list) {
  const grid = $("#mediaGrid");
  grid.innerHTML = "";
  if (!list.length) {
    grid.innerHTML = '<div class="empty">（当前筛选下暂无取证档案）</div>';
    return;
  }
  for (const m of list) {
    const id = m.media_id;
    const isImage = m.media_type === "image";
    const fileUrl = "/api/media/" + encodeURIComponent(id) + "/file";
    const card = document.createElement("div");
    card.className = "media-card";
    card.innerHTML =
      '<div class="media-thumb">' +
      (isImage
        ? '<img loading="lazy" src="' + fileUrl + '" alt="">'
        : '<div class="noimg">🎬</div>') +
      '<div class="media-play" title="' + (m.media_type === "video" ? "播放录像" : "查看大图") + '">' +
      (m.media_type === "video" ? "▶" : "⤢") + "</div>" +
      "</div>" +
      '<div class="media-body">' +
      '<div class="media-meta">' +
      '<span class="media-id">' + esc(id) + "</span>" +
      mediaTypeTag(m) +
      '<span class="badge">' + esc(m.source || "—") + "</span>" +
      "</div>" +
      '<div class="media-det">' +
      statusBadge("处理", m.status) +
      statusBadge("上传", m.upload_status) +
      "</div>" +
      '<div class="media-time">' + esc(m.captured_at || m.created_at || "") + "</div>" +
      (Number(m.retry_count) > 0
        ? '<div class="media-err">重试 ' + esc(m.retry_count) + " 次</div>" : "") +
      (m.last_error ? '<div class="media-err">' + esc(m.last_error) + "</div>" : "") +
      "</div>";
    card.addEventListener("click", () => openMedia(m));
    grid.appendChild(card);
  }
}

function renderPager() {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  $("#pageInfo").textContent = "第 " + page + " / " + pages + " 页 · 共 " + total + " 条";
  $("#prev").disabled = page <= 1;
  $("#next").disabled = page >= pages;
}

function openMedia(m) {
  const base = "/api/media/" + encodeURIComponent(m.media_id) + "/file";
  $("#lbStage").innerHTML = m.media_type === "video"
    ? '<video controls autoplay src="' + base + '"></video>'
    : '<img src="' + base + '" alt="">';
  $("#lbTitle").textContent = m.media_id + " · " + (m.media_type || "") +
    " · " + (m.captured_at || m.created_at || "");
  $("#lightbox").classList.remove("hidden");
}
function closeLightbox() {
  $("#lightbox").classList.add("hidden");
  $("#lbStage").innerHTML = "";
}

async function load() {
  try {
    const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (source) q.set("source", source);
    if (status) q.set("status", status);
    if (upload) q.set("upload_status", upload);
    const d = await apiGet("/api/media?" + q.toString());
    const meta = d.meta || {};
    total = meta.total || 0;
    page = meta.page || 1;
    render(d.items || []);
    renderPager();
    $("#mediaCount").textContent = "共 " + total + " 条";
    const fail = await apiGet("/api/media?status=failed&page_size=1");
    $("#chipFail").textContent = "失败 " + ((fail.meta || {}).total || 0);
    $("#loadNotice").classList.add("hidden");
  } catch (err) {
    $("#loadNotice").textContent = "加载失败: " + err.message;
    $("#loadNotice").classList.remove("hidden");
  }
}

function activateGroup(btn) {
  const g = btn.dataset.group;
  btn.parentElement.querySelectorAll("[data-group='" + g + "']")
    .forEach((x) => x.classList.toggle("active", x === btn));
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("#filterRow .tab").forEach((b) => {
    b.addEventListener("click", () => {
      if (b.hasAttribute("data-source")) source = b.dataset.source || "";
      if (b.hasAttribute("data-status")) status = b.dataset.status || "";
      if (b.hasAttribute("data-upload")) upload = b.dataset.upload || "";
      activateGroup(b);
      page = 1;
      load();
    });
  });

  $("#prev").addEventListener("click", () => { if (page > 1) { page -= 1; load(); } });
  $("#next").addEventListener("click", () => { page += 1; load(); });
  $("#clearMedia").addEventListener("click", clearMedia);
  $("#lbClose").addEventListener("click", closeLightbox);
  $("#lightbox").addEventListener("click", (e) => { if (e.target.id === "lightbox") closeLightbox(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeLightbox(); });
  load();
});