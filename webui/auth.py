"""webui/auth.py — D4 轻量登录鉴权（纯新增，不改既有服务端）。

对应 webui-all-in-one-plan.md §2.D4 与 §5.4：
- 单一密码：环境变量 ``WEBUI_PASSWORD``（不落 git）。未设置时启动生成随机临时密码并打印日志；
  （进程重启即失效，配置后固定）。
- 登录成功签发随机 Session Token（secrets，内存保存 + HttpOnly cookie 下发，HttpOnly/SameSite=lax）。
- 保护面：除 ``/api/login`` 与静态登录页外，所有 API、``/stream.mjpg``、业务页面均要求会话；
  未登录的页面请求 307 → 登录页，非页面请求 401。
- 复杂度匹配"局域网小工具"：单一密码，不做用户体系、不搞找回。

线程安全：Session 表用锁保护；过期 token 在读写时惰性清理。
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
import threading
import time

from fastapi import HTTPException, Request

_LOGGER = logging.getLogger("webui.auth")

COOKIE = "drrm_session"
SESSION_TTL_SECONDS = 8 * 3600  # 8 小时；局域网工具，够长也不至于永久有效

# token -> 过期时间(monotonic)。单进程内存态即可（D1 一体化进程），多客户端可共存。
_sessions: dict[str, float] = {}
_lock = threading.Lock()

# 启动时解析一次；未配置则本次进程内固定为生成的临时密码（可通过 env 固定）。
_PASSWORD = (os.environ.get("WEBUI_PASSWORD") or "").strip()
if not _PASSWORD:
    _PASSWORD = secrets.token_urlsafe(6)
    _LOGGER.warning(
        "WEBUI_PASSWORD 未设置，本次启动临时登录密码: %s  （设置环境变量 WEBUI_PASSWORD 可固定）",
        _PASSWORD,
    )


def _now() -> float:
    return time.monotonic()


def _prune_locked() -> None:
    now = _now()
    expired = [k for k, e in _sessions.items() if e <= now]
    for k in expired:
        _sessions.pop(k, None)


def check_password(plain: str) -> bool:
    """恒定时间比对；空/None 一律 False。"""
    if not plain:
        return False
    return hmac.compare_digest(plain.encode("utf-8"), _PASSWORD.encode("utf-8"))


def create_session() -> str:
    """签发新 Session，返回明文 token（调用方负责 set_cookie 下发）。"""
    token = secrets.token_urlsafe(32)
    with _lock:
        _prune_locked()
        _sessions[token] = _now() + SESSION_TTL_SECONDS
    return token


def revoke(token: str) -> None:
    with _lock:
        _sessions.pop(token, None)


def valid(token: str) -> bool:
    if not token:
        return False
    with _lock:
        expiry = _sessions.get(token)
        if expiry is None:
            return False
        if expiry <= _now():
            _sessions.pop(token, None)
            return False
        return True


def require_api(request: Request) -> str:
    """API / 流 依赖：无有效会话 -> 401（前端 <img>/fetch 可感知，不 redirect）。"""
    token = request.cookies.get(COOKIE) or ""
    if valid(token):
        return token
    raise HTTPException(status_code=401, detail="未登录；请先访问 /login.html 登录")


def require_page(request: Request) -> None:
    """页面依赖：无有效会话 -> 307 跳登录页。"""
    token = request.cookies.get(COOKIE) or ""
    if valid(token):
        return
    raise HTTPException(
        status_code=307,
        headers={"Location": "/login.html"},
    )