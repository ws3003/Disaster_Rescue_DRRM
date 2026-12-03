/* webui 顶层导航注入（D4/D5 七个业务页面共用）。 */
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const host = document.getElementById("navHost");
  if (!host) return;
  const cls = (p) => (location.pathname === p ? "nav-link active" : "nav-link");
  const links = [
    ["/", "实时监控"],
    ["/env", "环境数据"],
    ["/alerts", "告警中心"],
    ["/media", "取证档案"],
    ["/ai", "AI 决策"],
    ["/voice", "语音交互"],
    ["/system", "系统状态"],
  ];
  host.innerHTML =
    '<nav class="nav">' +
    links.map(([p, label]) =>
      '<a href="' + p + '" class="' + cls(p) + '">' + label + "</a>").join("") +
    '<span class="nav-spacer"></span>' +
    '<button id="logoutBtn" type="button" class="btn-nav" title="退出登录">退出</button>' +
    "</nav>";
  const btn = document.getElementById("logoutBtn");
  if (btn) {
    btn.addEventListener("click", async () => {
      try {
        await fetch("/api/logout", { method: "POST", cache: "no-store" });
      } catch (e) { /* 忽略 */ }
      location.href = "/login.html";
    });
  }
});