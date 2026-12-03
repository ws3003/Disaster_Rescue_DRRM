/* D4 登录页（静态页公开；登录成功后签发 HttpOnly cookie 并直接进入新大屏 /screen-v2/）。 */
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("loginForm");
  const msg = document.getElementById("loginMsg");
  const pwd = document.getElementById("password");
  const btn = form.querySelector("button[type=submit]");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    msg.textContent = "";
    msg.className = "login-msg";
    btn.disabled = true;
    try {
      const r = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: pwd.value }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.ok) {
        // 直接进入新大屏（旧 WebUI 首页仍可通过 / 手动访问）
        location.href = "/screen-v2/";
        return;
      }
      msg.textContent = d.error || ("登录失败 HTTP " + r.status);
      msg.classList.add("err");
    } catch (err) {
      msg.textContent = "网络错误: " + err.message;
      msg.classList.add("err");
    } finally {
      btn.disabled = false;
      pwd.select();
    }
  });
  pwd.focus();
});