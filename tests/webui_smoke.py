"""webui 部署冒烟（`tests/webui_smoke.py`）—— 不是单元测试，是对**运行中实例**的端到端体检。

链路：health → 未登录 401 → 登录(Cookie) → observe / system / history?tool / alerts
      → 静态资源 no-cache 头 → MJPEG 流头。

前置：
- webui 已在本机运行（start_webui.sh），默认基址 http://127.0.0.1:8081；
  未运行则**整模块 skip**，不影响其它测试。
配置（环境变量）：
- WEBUI_SMOKE_BASE      基址，默认 http://127.0.0.1:8081
- WEBUI_SMOKE_PASSWORD  登录密码，默认 123456

运行：
    venv/bin/python -m pytest tests/webui_smoke.py -v
"""
from __future__ import annotations

import os

import pytest
import requests

BASE = os.environ.get("WEBUI_SMOKE_BASE", "http://127.0.0.1:8081").rstrip("/")
PASSWORD = os.environ.get("WEBUI_SMOKE_PASSWORD", "123456")


def _reachable() -> bool:
    try:
        return requests.get(BASE + "/api/health", timeout=2).status_code == 200
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(
    not _reachable(), reason=f"webui 未在 {BASE} 运行，跳过部署冒烟")


@pytest.fixture(scope="module")
def session() -> requests.Session:
    s = requests.Session()
    r = s.post(BASE + "/api/login", json={"password": PASSWORD}, timeout=10)
    assert r.status_code == 200, f"登录 HTTP {r.status_code}: {r.text[:200]}"
    body = r.json()
    assert body.get("ok") is True, body
    assert "drrm_session" in (r.headers.get("set-cookie") or ""), "应下发 drrm_session HttpOnly cookie"
    return s


def test_health_public():
    r = requests.get(BASE + "/api/health", timeout=5)
    assert r.status_code == 200
    assert r.json().get("status") == "ok"


def test_api_requires_session():
    r = requests.get(BASE + "/api/observe", timeout=5)
    assert r.status_code in (401, 403, 307), "未登录访问业务 API 应被拦"


def test_login_sets_session(session):
    assert len(session.cookies.get("drrm_session") or "") >= 8, "会话 token 已下发"


def test_observe_schema(session):
    r = session.get(BASE + "/api/observe", timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d.get("persons"), list)
    assert isinstance(d.get("ranking"), list)
    assert d.get("source") in ("real", "demo", "video", "image")


def test_system_healthy(session):
    r = session.get(BASE + "/api/system", timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d.get("ok") is True, "系统状态应回 ok 信封（顶层为 ok:true）"
    pipe = d.get("pipeline") or {}
    assert pipe.get("source") in ("real", "demo", "video", "image", None)
    assert (pipe.get("fps") or 0) >= 0


def test_history_tool_filter(session):
    r = session.get(BASE + "/api/history?hours=24&logs=8&tool=x4", timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert d.get("ok") is True
    assert d.get("tool") == "x4", "后端应回显 tool 参数"
    for log in d.get("agent_logs", []):
        assert str(log.get("tool_name") or "").startswith("x4"), f"tool=x4 应只返回 x4_*，实际 {log}"


def test_alerts_ok(session):
    r = session.get(BASE + "/api/alerts?category=person&page_size=5", timeout=10)
    assert r.status_code == 200
    d = r.json()
    assert "data" in d and isinstance(d.get("data"), list)


def test_static_no_cache(session):
    r = session.get(BASE + "/static/style.css", timeout=10)
    assert r.status_code == 200
    assert r.headers.get("Cache-Control") == "no-cache", "静态资源应带 Cache-Control: no-cache（改 UI 无需硬刷）"


def test_stream_headers(session):
    with session.get(BASE + "/stream.mjpg", stream=True, timeout=(5, 5)) as r:
        assert r.status_code == 200
        assert "multipart/x-mixed-replace" in (r.headers.get("Content-Type") or ""), \
            "MJPEG 流 Content-Type 应为 multipart/x-mixed-replace"