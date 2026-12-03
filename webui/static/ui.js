/* DRRM WebUI · 共用 UI 组件：toast / 页面内确认弹层 / 会话超时跳转 / 全屏切换。
   所有页面通过 <script src="/static/ui.js"> 引入，挂载到 window.DRRM。
   替换浏览器原生 alert()/confirm()，保持暗色主题观感一致。 */
"use strict";

(function () {
  // ---- toast ----
  function ensureLayer() {
    let layer = document.getElementById("drmmToastLayer");
    if (!layer) {
      layer = document.createElement("div");
      layer.id = "drmmToastLayer";
      layer.className = "toast-layer";
      document.body.appendChild(layer);
    }
    return layer;
  }

  function toast(message, type) {
    const layer = ensureLayer();
    const t = document.createElement("div");
    t.className = "toast " + (type || "info");
    t.textContent = String(message == null ? "" : message);
    layer.appendChild(t);
    requestAnimationFrame(() => t.classList.add("show"));
    setTimeout(() => {
      t.classList.add("hide");
      setTimeout(() => t.remove(), 300);
    }, 2800);
  }

  // ---- 页面内确认弹层（危险操作二次确认，替代原生 confirm）----
  function confirmDialog(opts) {
    const o = opts || {};
    const mask = document.createElement("div");
    mask.className = "drmm-modal hidden";
    const box = document.createElement("div");
    box.className = "drmm-modal-box card";
    const title = document.createElement("h3");
    title.textContent = o.title || "请确认";
    const msg = document.createElement("div");
    msg.className = "drmm-modal-msg";
    msg.textContent = o.message || "";
    const btns = document.createElement("div");
    btns.className = "drmm-modal-btns";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "btn";
    cancel.textContent = o.cancelText || "取消";
    const ok = document.createElement("button");
    ok.type = "button";
    ok.className = "btn " + (o.danger ? "btn-danger" : "btn-primary");
    ok.textContent = o.okText || "确认";
    btns.appendChild(cancel);
    btns.appendChild(ok);
    box.appendChild(title);
    box.appendChild(msg);
    box.appendChild(btns);
    mask.appendChild(box);
    document.body.appendChild(mask);
    // 先用一个空闲帧去掉 hidden，让过渡生效
    requestAnimationFrame(() => mask.classList.remove("hidden"));

    let done = false;
    function close(confirmed) {
      if (done) return;
      done = true;
      window.removeEventListener("keydown", onKey, true);
      mask.classList.add("hidden");
      setTimeout(() => mask.remove(), 220);
      if (confirmed && typeof o.onOk === "function") {
        try { o.onOk(); } catch (err) { console.warn("confirm onOk:", err); }
      }
    }
    function onKey(e) { if (e.key === "Escape") close(false); }
    window.addEventListener("keydown", onKey, true);
    cancel.addEventListener("click", () => close(false));
    ok.addEventListener("click", () => close(true));
    mask.addEventListener("click", (e) => { if (e.target === mask) close(false); });
    // 危险操作默认焦点落在「取消」，避免误触
    cancel.focus();
  }

  // ---- 会话超时（401）统一处理：toast 提示后跳登录 ----
  function onUnauthorized() {
    toast("会话已过期，请重新登录", "warn");
    setTimeout(() => { location.href = "/login.html"; }, 800);
  }

  // ---- 全屏切换（presto：演示/投屏用）----
  function toggleFullscreen() {
    const de = document.documentElement;
    const fsEl = document.fullscreenElement || document.webkitFullscreenElement;
    if (fsEl) {
      const ex = document.exitFullscreen || document.webkitExitFullscreen;
      if (ex) { const p = ex.call(document); if (p && p.catch) p.catch(() => {}); }
      return;
    }
    const fn = de.requestFullscreen || de.webkitRequestFullscreen;
    if (fn) { const p = fn.call(de); if (p && p.catch) p.catch(() => {}); }
  }

  window.DRRM = { toast, confirmDialog, onUnauthorized, toggleFullscreen };
})();