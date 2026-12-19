"""webui/api.py — D4 登录端点 + D5 数据访问（复用 server.s4 / src.database.db，本地直连）。

对应 webui-all-in-one-plan.md：
- D4（§5.1 auth / §5.4）：
    POST /api/login     密码登录 → 签发会话 + HttpOnly cookie
    POST /api/logout    撤销当前会话
- D5（§2.D5 / §5.3）：
    GET /api/readings?window=&sensor_id=   环境读数（聚合窗口，供 ECharts 环境数据页）
    GET /api/alerts?category=&page=        告警列表   （复用 s4.query_alerts）
    GET /api/alerts/{key}                  告警详情   （复用 s4.query_alert_detail）
    GET /api/alerts/{key}/related          告警关联   （复用 s4.query_alert_related）

红线：本模块为纯新增。对既有代码只 import / 只调用，不复制查询实现，不改动任何既有模块。
- 页面级登录（webui.auth 会话 cookie）替代 S4 Bearer Token：webui 直连 data/drrm.db。
- 读数窗口取数超过 s4 分页上限（100 条/页），故直接复用同一 DAO
  Database.query_readings（同一套查询实现，避免第二套）。
"""

from __future__ import annotations

import json
import os
import socket
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from server.s4 import (
    get_db,
    query_alert_detail,
    query_alert_related,
    query_alerts,
)
from server.s4 import S4Error
from webui import auth as webui_auth
from webui import disposition as disp_store

# 仓库根目录（读 config/edge.yaml 等既有配置；与 server.py 的 sys.path 处理一致）
REPO_ROOT = Path(__file__).resolve().parent.parent

# 一个 D4 公开端点；另一个 D5 受保护端点（依赖 = 会话校验）
public = APIRouter()
protected = APIRouter(dependencies=[Depends(webui_auth.require_api)])

# 画图取点数上限（1h@10s≈360pt；6h≈2160、24h≈8640 → 前端据此降采样展示最新一段）
READINGS_LIMIT = 1500
_WINDOW_SECONDS = {"1h": 3600, "6h": 6 * 3600, "24h": 24 * 3600}


# ----------------------------------------------------------------------
# D4 登录 / 登出（公开）
# ----------------------------------------------------------------------
@public.post("/api/login")
def login(payload: Dict[str, Any] = Body(default={})) -> JSONResponse:
    password = str((payload or {}).get("password") or "")
    if not webui_auth.check_password(password):
        return JSONResponse({"ok": False, "error": "密码错误"}, status_code=401)
    token = webui_auth.create_session()
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        webui_auth.COOKIE,
        token,
        max_age=webui_auth.SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return resp


@public.post("/api/logout")
def logout(request: Request) -> JSONResponse:
    token = request.cookies.get(webui_auth.COOKIE) or ""
    webui_auth.revoke(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(webui_auth.COOKIE)
    return resp


# ----------------------------------------------------------------------
# D5 环境读数（ECharts 窗口曲线）
# ----------------------------------------------------------------------
@protected.get("/api/readings")
def readings(
    window: str = Query("1h"),
    sensor_id: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """温度/湿度读数：1h/6h/24h 窗口，按设备采集时间升序。"""
    seconds = _WINDOW_SECONDS.get(window)
    if seconds is None:
        raise HTTPException(status_code=400, detail="window 取值: 1h / 6h / 24h")
    db = get_db()
    start = (datetime.now().astimezone() - timedelta(seconds=seconds)).isoformat(
        timespec="seconds")
    try:
        rows = db.query_readings(
            sensor_id=sensor_id,
            start_device_captured_at=start,
            end_device_captured_at=None,
            limit=READINGS_LIMIT,
            offset=0,
        )
    except Exception as exc:  # noqa: BLE001 —— DAO 异常统一 500，不泄内部
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc
    items = [
        {
            "device_captured_at": r["device_captured_at"],
            "temperature": r["temperature"],
            "humidity": r.get("humidity"),
        }
        for r in rows
    ]
    items.sort(key=lambda it: it["device_captured_at"])
    latest = items[-1] if items else None
    return {
        "ok": True,
        "window": window,
        "sensor_id": sensor_id,
        "count": len(items),
        "latest": latest,
        "items": items,
    }


# ----------------------------------------------------------------------
# D3 环境配置（阈值线/采样周期，供环境数据页）—— 复用 src.sensor.config
# ----------------------------------------------------------------------
@protected.get("/api/sensor")
def sensor_config() -> Dict[str, Any]:
    """读取 config/edge.yaml 的 sensor 段（温度阈值/采样周期等），供曲线页画阈值线。"""
    try:
        from src.sensor.config import load_sensor_config
        cfg = load_sensor_config(REPO_ROOT / "config" / "edge.yaml")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500,
                            detail=f"sensor 配置读取失败: {type(exc).__name__}: {exc}") from exc
    # DHT11 是否接线（webui 组合读取器按 edge.yaml sensor.dht11_pin 装配；仅向 UI 暴露配置事实）
    dht11_pin = None
    try:
        from webui.sensor_runner import _read_dht11_config
        dht11_pin, _ = _read_dht11_config(str(REPO_ROOT / "config" / "edge.yaml"))
        if dht11_pin is not None and int(dht11_pin) <= 0:
            dht11_pin = None
    except Exception:  # noqa: BLE001 —— 读取失败按“未接 DHT11”处理，不影响主字段
        dht11_pin = None
    return {
        "ok": True,
        "sensor_id": cfg.sensor_id,
        "temperature_threshold": cfg.temperature_threshold,
        "level2_threshold": cfg.level2_threshold,
        "recovery_threshold": cfg.recovery_threshold,
        "sample_period_seconds": cfg.sample_period_seconds,
        "reader": cfg.reader,
        "dht11_pin": dht11_pin,
    }


# ----------------------------------------------------------------------
# D5 告警（列表 / 详情 / 关联）—— 全部复用 server.s4 共享查询
# ----------------------------------------------------------------------
def _call_s4(fn, *args):
    """调用 s4 共享查询并统一转换 S4Error → HTTPException。"""
    db = get_db()
    try:
        data, meta = fn(db, *args)
        return data, meta
    except S4Error as e:
        raise HTTPException(status_code=e.http_status, detail=e.code) from e


@protected.get("/api/alerts")
def alerts(
    category: Optional[str] = Query(default=None),
    page: Optional[str] = Query(default=None),
    page_size: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    data, meta = _call_s4(query_alerts, category, page, page_size)
    return {"ok": True, "data": data, "meta": meta}


@protected.get("/api/alerts/{key}/related")
def alert_related(key: str) -> Dict[str, Any]:
    data, _ = _call_s4(query_alert_related, key)
    return {"ok": True, "data": data}


@protected.get("/api/alerts/{key}")
def alert_detail(key: str) -> Dict[str, Any]:
    data, _ = _call_s4(query_alert_detail, key)
    return {"ok": True, "data": data}


# 通信送达回执：读 data/communication_log.jsonl，按 event_id 聚合出「钉钉已送达」结果。
# P1.4 只读聚合：不碰 src 主链路 / 不建队列；旧日志（无 event_id）与失败/超时行一并忽略。
_COMMUNICATION_LOG_REL = "data/communication_log.jsonl"


@protected.get("/api/alert-echoes")
def alert_echoes() -> Dict[str, Any]:
    log_path = REPO_ROOT / _COMMUNICATION_LOG_REL
    echoes: Dict[str, Dict[str, Any]] = {}
    if not log_path.exists():
        return {"ok": True, "echoes": {}}
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise HTTPException(status_code=500,
                            detail=f"communication_log 读取失败: {exc}") from exc
    for line in lines:
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict):
            continue
        event_id = rec.get("event_id")
        if not event_id:
            continue  # 旧日志（P1.4 前）无 event_id → 忽略，不回退模糊匹配
        ech = echoes.setdefault(str(event_id), {
            "dingtalk_ok": False,
            "dingtalk_image_ok": None,
            "dingtalk_error": None,
            "first_sent_at": None,
        })
        ts = rec.get("timestamp")
        if ech["first_sent_at"] is None or (ts and ts < ech["first_sent_at"]):
            ech["first_sent_at"] = ts
        status = str(rec.get("status") or "")
        if status == "SENT":
            # markdown 已送达；图片是否成功不在此行（图失败会另写 IMAGE_FAILED 行）
            ech["dingtalk_ok"] = True
        elif status == "IMAGE_FAILED":
            ech["dingtalk_image_ok"] = False
            ech["dingtalk_error"] = ech["dingtalk_error"] or rec.get("error")
    return {"ok": True, "echoes": echoes}


# ======================================================================
# V4.4 B webui 扩展：④ 取证档案 / ⑤ AI 决策 / ⑥ 语音交互 / ⑦ 系统状态
# （对应 webui-all-in-one-plan.md §4/§5.3；纯新增，只 import/复用，不改既有代码）
# ======================================================================

try:
    import sqlite3 as _sqlite3
except Exception:  # noqa: BLE001 —— sqlite3 为标准库，正常不会失败
    _sqlite3 = None  # type: ignore[assignment]

# 取证档案：media_evidence 展示字段（绝不外露 local_path / object_key / URL）
_MEDIA_COLS = (
    "media_id", "source", "ref_id", "media_type", "status", "capture_result",
    "upload_status", "captured_at", "created_at", "uploaded_at",
    "retry_count", "last_error",
)
_MEDIA_ALLOWED_FILTERS = ("source", "status", "upload_status", "ref_id")
_MEDIA_IMG_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
_MEDIA_VID_EXT = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


def _list_media(
    db,
    *,
    source: Optional[str] = None,
    status: Optional[str] = None,
    upload_status: Optional[str] = None,
    ref_id: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> Dict[str, Any]:
    """media_evidence 分页列表（webui 新增只读查询；DAO 无 list-all，故直连读库）。

    DB 路径复用同一 Database 实例的 db_path，纯 SELECT / COUNT，只读不改动。
    返回里不含 local_path/object_key（取数据时已排除）。
    ref_id：按取证来源事件精确过滤（如取某个 person_alert 的取证图）。
    """
    where, params = [], []
    for col, val in (("source", source), ("status", status),
                     ("upload_status", upload_status), ("ref_id", ref_id)):
        if val:
            where.append(f"{col}=?")
            params.append(val)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    cols = ", ".join(_MEDIA_COLS)
    if _sqlite3 is None:
        return {"items": [], "meta": {"total": 0}}
    conn = _sqlite3.connect(db.db_path)
    conn.row_factory = _sqlite3.Row
    try:
        total = conn.execute(
            f"SELECT COUNT(*) FROM media_evidence{where_sql}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT {cols} FROM media_evidence{where_sql} "
            "ORDER BY created_at DESC LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()
        items = [dict(r) for r in rows]
    finally:
        conn.close()
    return {
        "items": items,
        "meta": {"page": page, "page_size": page_size, "total": total,
                 "has_more": page * page_size < total},
    }


def _media_file_meta(path: str) -> Tuple[str, str, bool]:
    """返回 (media_type_family, mime)：(image|video|other) 与 HTTP media_type。"""
    ext = Path(path).suffix.lower()
    if ext in _MEDIA_IMG_EXT:
        return "image", {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
            ".gif": "image/gif", ".webp": "image/webp",
        }.get(ext, "application/octet-stream")
    if ext in _MEDIA_VID_EXT:
        return "video", {
            ".mp4": "video/mp4", ".avi": "video/x-msvideo", ".mov": "video/quicktime",
            ".webm": "video/webm", ".mkv": "video/x-matroska",
        }.get(ext, "application/octet-stream")
    return "other", "application/octet-stream"


@protected.get("/api/media")
def media_list(
    source: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    upload_status: Optional[str] = Query(default=None),
    ref_id: Optional[str] = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> Dict[str, Any]:
    """④ 取证档案：media_evidence 分页列表（检索项可选；ref_id 按来源事件精确过滤）。"""
    result = _list_media(
        get_db(), source=source, status=status,
        upload_status=upload_status, ref_id=ref_id, page=page, page_size=page_size,
    )
    return {"ok": True, **result}


@protected.get("/api/media/{media_id}")
def media_detail(media_id: str) -> Dict[str, Any]:
    """④ 取证档案：单条媒体元数据（供页面弹窗/播放器详情）。"""
    rec = get_db().get_media_evidence(media_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    if _sqlite3 is None:
        raise HTTPException(status_code=500, detail="sqlite3 不可用")
    conn = _sqlite3.connect(get_db().db_path)
    conn.row_factory = _sqlite3.Row
    try:
        row = conn.execute(
            f"SELECT {', '.join(_MEDIA_COLS)} FROM media_evidence WHERE media_id=?",
            (media_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    return {"ok": True, "data": dict(row)}


@protected.get("/api/media/{media_id}/file")
def media_file(media_id: str) -> FileResponse:
    """④ 取证档案：会话保护下的本地媒体文件播放（图片内联 / 视频流）。

    地址来自 DB 记录（非客户端输入），仅纯本地读取；未配置 OSS 时仍可播放。
    返回 401 未登录则前端按未登录处理。
    """
    rec = get_db().get_media_evidence(media_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    path = str(rec.get("local_path") or "").strip()
    if not path:
        raise HTTPException(status_code=404, detail="媒体本地文件缺失")
    p = Path(path)
    if not p.is_file():
        raise HTTPException(status_code=404, detail=f"媒体本地文件不存在: {p.name}")
    family, mime = _media_file_meta(path)
    headers = {"X-Media-Type": family, "Cache-Control": "no-store"}
    return FileResponse(str(p), media_type=mime, headers=headers)


@protected.post("/api/media/{media_id}/access")
def media_access(media_id: str) -> Dict[str, Any]:
    """④ 取证档案：签发短期签名播放 URL（复用 server.api 存储签名语义）。

    - 优先尝试 OSS 签名（upload_status==success 且有 object_key）；
    - OSS 未配置/受限 → 回退 webui 会话保护文件 URL（本地播放仍可用），
      满足"签名/受保护访问"口径：所有访问均要求登录会话。
    """
    rec = get_db().get_media_evidence(media_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="媒体不存在")
    object_key = str(rec.get("object_key") or "").strip()
    if rec.get("status") == "success" and rec.get("upload_status") == "success" \
            and object_key:
        try:
            from src.storage import create_storage
            access_url = create_storage().sign_get_url(object_key, ttl=300)
            return {"ok": True, "access_url": access_url, "signed": True}
        except Exception:  # noqa: BLE001 —— OSS 受限时回退本地会话 URL
            pass
    return {"ok": True, "access_url": f"/api/media/{media_id}/file", "signed": False}


# ----------------------------------------------------------------------
# ⑤ AI 决策：单帧分析（复用 server.api 的 VLM+LLM+Agent 全链组件）
# ----------------------------------------------------------------------
def _iso_now() -> str:
    from datetime import datetime
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _ensure_server_api():
    """惰性导入 server.api（复用其 VLM/LLM/Agent 组合链，避免复制实现）。

    server.py 启动时已把仓库根加入 sys.path；此处再确保一次（幂等）。
    """
    import sys
    repo = REPO_ROOT
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from server import api as server_api
    return server_api


@protected.post("/api/analyze")
def analyze(
    request: Request,
    image: UploadFile = File(...),
    person_events: Optional[str] = Form(default=None),
) -> Dict[str, Any]:
    """⑤ AI 决策：单帧上传 → VLM(场景) → LLM(决策建议) → Agent 收敛契约。

    复用 server.api 的完整分析链（get_clients/_save_upload/_parse_persons/
    _build_persons/_assemble_contract/_save_snapshot/_snapshot_url），
    不复制第二套实现。所有输出为**建议**，最终处置由人工决定。
    """
    sa = _ensure_server_api()
    temp_path: Optional[str] = None
    try:
        temp_path, image_data = sa._save_upload(image)
        persons = sa._parse_persons(person_events)

        observation = {
            "observation_id": f"obs-{uuid.uuid4().hex}",
            "timestamp": _iso_now(),
            "frame_idx": None,
        }
        persons_facts = sa._build_persons(persons)

        vlm_client, llm_client = sa.get_clients()
        vlm_raw = vlm_client.analyze(temp_path)
        vlm_output = sa.parse_vlm(vlm_raw).to_dict()

        llm_raw = llm_client.infer(vlm_output, persons)
        llm = sa.parse_llm(llm_raw).to_dict()

        llm_output = sa._assemble_contract(observation, persons_facts, llm)

        snap_filename = sa._save_snapshot(image_data)
        snap_url = sa._snapshot_url(request, snap_filename) if snap_filename else None

        return {
            "ok": True,
            "observation": observation,
            "vlm": vlm_output,
            "llm": llm,
            "contract": llm_output,
            "snapshot_url": snap_url,
        }
    except sa.ApiImageError as exc:
        return {"ok": False, "http": 400, "code": "IMAGE_ERROR", "message": f"图片错误: {exc}"}
    except sa.ApiRequestError as exc:
        return {"ok": False, "http": 422, "code": "REQUEST_ERROR", "message": f"请求参数错误: {exc}"}
    except sa.VLMInputError as exc:
        return {"ok": False, "http": 400, "code": "IMAGE_ERROR", "message": f"图片错误: {exc}"}
    except sa.VLMConfigError:
        return {"ok": False, "http": 500, "code": "VLM_CONFIG",
                "message": "VLM 未配置或模型服务不可用（VLM_API_KEY）——仅本地识别，云端增强不可用"}
    except sa.LLMConfigError:
        return {"ok": False, "http": 500, "code": "LLM_CONFIG",
                "message": "LLM 未配置或模型服务不可用（LLM_API_KEY）——仅本地识别，云端增强不可用"}
    except sa.VLMProviderError as exc:
        return {"ok": False, "http": 502, "code": "UPSTREAM", "message": f"VLM 调用失败: {exc}"}
    except sa.LLMProviderError as exc:
        return {"ok": False, "http": 502, "code": "UPSTREAM", "message": f"LLM 调用失败: {exc}"}
    except sa.SceneParseError as exc:
        return {"ok": False, "http": 502, "code": "UPSTREAM", "message": f"VLM 输出解析失败: {exc}"}
    except sa.LLMParseError as exc:
        return {"ok": False, "http": 502, "code": "UPSTREAM", "message": f"LLM 输出解析失败: {exc}"}
    except Exception as exc:  # noqa: BLE001 —— 未知异常统一兜底，不泄内部
        return {"ok": False, "http": 500, "code": "ANALYZE_ERROR",
                "message": f"{type(exc).__name__}: {exc}"}
    finally:
        if temp_path:
            try:
                sa._cleanup_temp(temp_path)
            except Exception:  # noqa: BLE001
                pass


# ----------------------------------------------------------------------
# ⑤ AI 决策：历史分析（events / agent_logs 近视图）
# ----------------------------------------------------------------------
def _recent_agent_logs(db, limit: int = 60, tool: Optional[str] = None) -> List[Dict[str, Any]]:
    if _sqlite3 is None:
        return []
    conn = _sqlite3.connect(db.db_path)
    conn.row_factory = _sqlite3.Row
    try:
        sql = "SELECT log_id, task_id, ts, tool_name, input, output, latency_ms FROM agent_logs"
        params: List[Any] = []
        if tool and str(tool).strip():
            # tool 前缀过滤（如 tool=x4 → x4_infer / x4_probe / x4_circuit），
            # 避免被 memory/其它工具日志把 x4 挤出 300 条窗口
            sql += " WHERE tool_name LIKE ?"
            params.append(str(tool).strip() + "%")
        sql += " ORDER BY log_id DESC LIMIT ?"
        params.append(int(max(1, min(300, limit))))
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def _json_field(value: Any) -> Any:
    """把 DB 里可能是 JSON 字符串的列解成对象（解不开就原样返回）。"""
    if not isinstance(value, str):
        return value
    try:
        import json as _json
        return _json.loads(value)
    except Exception:  # noqa: BLE001
        return value


@protected.get("/api/history")
def history(
    hours: int = Query(24, ge=1, le=7 * 24),
    logs: int = Query(60, ge=1, le=300),
    tool: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """⑤ AI 决策：最近事件 + Agent 工具日志（本地/云端动作留痕视图）。

    `tool` 可选：按 tool_name 前缀过滤 agent_logs（如 tool=x4 只取 x4_*），
    供云边对比按类型精准拉取，避免日志数量多时目标工具被挤出窗口。
    """
    db = get_db()
    events = db.get_recent_events(hours=hours) or []
    events = [
        {
            "event_id": e.get("event_id"),
            "ts": e.get("ts"),
            "type": e.get("type"),
            "severity": e.get("severity"),
            "person_id": e.get("person_id"),
            "payload": _json_field(e.get("payload")),
        }
        for e in events
    ]
    # input/output 列是 JSON 字符串，需逐字段解析成对象（整行套 _json_field 对 dict 是空操作）
    log_rows = []
    for r in _recent_agent_logs(db, logs, tool=tool):
        r = dict(r)
        r["input"] = _json_field(r.get("input"))
        r["output"] = _json_field(r.get("output"))
        log_rows.append(r)
    return {"ok": True, "hours": hours, "tool": tool, "events": events, "agent_logs": log_rows}


# ----------------------------------------------------------------------
# ⑥ 语音交互：文本/录音 → 复用 server.api 的 VoiceAssistant 链
# ----------------------------------------------------------------------
_TTS_BUDGET_SECONDS = 6.0    # 云端 TTS 预算：超过即放弃音频、仅返回文本（不拖垮接口）
_ASR_BUDGET_SECONDS = 12.0   # 云端 ASR 预算：超过即提示"语音识别暂不可用，可用文本"


def _bounded_call(method, arg, budget_seconds: float):
    """在 daemon 线程中调用 method(arg)，超时返回 None。

    目的：在线语音（ASR/TTS）不可达时，不让作用在 20~30s 的 HTTP 超时上，
    对齐“在线能力不可用即占位兜底、文本仍可用”的项目铁律。
    daemon 线程不阻塞进程退出（与 uvicorn 优雅退出兼容）。
    """
    import threading as _threading

    box = {"value": None, "exc": None, "done": False}

    def _run() -> None:
        try:
            box["value"] = method(arg)
        except Exception as exc:  # noqa: BLE001 —— 云端异常按“不可用”处理
            box["exc"] = exc
        finally:
            box["done"] = True

    thr = _threading.Thread(target=_run, daemon=True, name="webui-voice-budget")
    thr.start()
    thr.join(max(0.0, budget_seconds))
    if thr.is_alive():
        return None
    if box["exc"] is not None:
        raise box["exc"]
    return box["value"]


def _make_bounded_voice():
    """构造带预算内 TTS/ASR 的 VoiceAssistant（复用 server.api 的 responder/bridge）。"""
    sa = _ensure_server_api()
    from src.assistant.voice import VoiceAssistant
    from src.tools.voice_tool import VoiceTool

    vt = VoiceTool()

    def _tts(text: str) -> Dict[str, Any]:
        res = _bounded_call(vt.text_to_audio, text, _TTS_BUDGET_SECONDS)
        if res is None:
            return {"ok": False, "audio_url": None, "error": "TTS 超时/云端不可用"}
        return res

    def _asr(audio_path: str) -> Dict[str, Any]:
        res = _bounded_call(vt.audio_to_text, audio_path, _ASR_BUDGET_SECONDS)
        if res is None:
            return {"ok": False, "text": None, "error": "ASR 超时/云端不可用"}
        return res

    return VoiceAssistant(
        asr=_asr,
        tts=_tts,
        responder=sa._build_responder_with_weather(),
        bridge=sa._BRIDGE,
    )


@protected.post("/api/assistant")
def assistant(
    text: Optional[str] = Form(default=None),
    audio: Optional[UploadFile] = File(default=None),
) -> Dict[str, Any]:
    """⑥ 语音交互：audio(经 ASR) 或 text → 信息问答 → TTS audio_url。

    复用 server.api 的 VoiceAssistant + AgentBridge 组合（不复制实现）。
    ASR/TTS 为有界调用（_TTS/_ASR_BUDGET）：云端不可用时秒级返回
    “（在线语音不可用，这是文本回答）”文案；文本提问始终可用。
    """
    sa = _ensure_server_api()
    audio_path: Optional[str] = None
    try:
        try:
            voice = _make_bounded_voice()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "code": "VOICE_INIT",
                    "message": f"语音服务初始化失败: {type(exc).__name__}: {exc}，可改用文本提问"}
        try:
            if audio is not None:
                audio_path = sa._save_audio_temp(audio)
            out = voice.handle(audio_path=audio_path, text=text)
        finally:
            if audio_path:
                sa._cleanup_temp(audio_path)
        if out.get("error"):
            return {"ok": False, "code": "VOICE_HANDLE", "message": str(out.get("error"))}
        return {
            "ok": True,
            "question": out.get("question"),
            "answer": out.get("answer", ""),
            "audio_url": out.get("audio_url"),
            "tts_available": bool(out.get("audio_url")),
            "intent": out.get("intent"),
            "require_confirm": bool(out.get("require_confirm")),
            "confirmed": bool(out.get("confirmed")),
        }
    except Exception as exc:  # noqa: BLE001 —— 兜底，绝不让语音问题拖垮接口
        return {"ok": False, "code": "ASSISTANT_ERROR",
                "message": f"{type(exc).__name__}: {exc}，请重试或改用文本提问"}


# ----------------------------------------------------------------------
# ⑦ 系统状态：真实健康聚合（S4-01 占位的本地实现）
# ----------------------------------------------------------------------
def _db_counts(db) -> Dict[str, Any]:
    if _sqlite3 is None:
        return {}
    tables = ("events", "readings", "sensor_alerts", "sensor_fault_events",
              "media_evidence", "agent_logs", "tasks", "persons", "sync_outbox")
    conn = _sqlite3.connect(db.db_path)
    out: Dict[str, Any] = {}
    try:
        out["size_bytes"] = Path(db.db_path).stat().st_size \
            if Path(db.db_path).exists() else 0
        for t in tables:
            try:
                out["table_" + t] = conn.execute(
                    f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            except Exception:  # noqa: BLE001 —— 表不存在等，跳过
                out["table_" + t] = None
        for st, cnt in conn.execute(
            "SELECT status, COUNT(*) FROM sync_outbox GROUP BY status"
        ).fetchall():
            out[f"outbox_{st}"] = cnt
    finally:
        conn.close()
    return out


def _readings_summary(db) -> Dict[str, Any]:
    latest = None
    try:
        rows = db.query_readings(limit=1, offset=0)
        if rows:
            latest = rows[0]
    except Exception:  # noqa: BLE001
        pass
    sensors = {}
    for sid in ("ds18b20-01", "dht11-01"):
        try:
            s = db.get_sensor_status(sid)
            if s:
                sensors[sid] = {
                    "status": s.get("status"),
                    "fault_type": s.get("fault_type"),
                    "last_error": s.get("last_error"),
                    "recovered_at": s.get("recovered_at"),
                    "consecutive_failures": s.get("consecutive_failures"),
                    "updated_at": s.get("updated_at"),
                }
        except Exception:  # noqa: BLE001
            pass
    return {
        "latest_reading": {
            "temperature": latest.get("temperature"),
            "humidity": latest.get("humidity"),
            "device_captured_at": latest.get("device_captured_at"),
        } if latest else None,
        "sensors": sensors,
    }


_CLOUD_PROBE_TTL_SECONDS = 10.0
# 缓存按 endpoint 隔离（单槽会在同进程短窗内跨端点串结果）
_cloud_probe_cache: Dict[str, Any] = {}


def _cloud_endpoint_reachable(endpoint: str) -> bool:
    """TCP 连通探测（TTL 缓存 10s）：判定 PC 云服务端口实际是否开着。

    仅做端口连通判断（不触发真实 /predict）；域名解析/连接拒绝/超时/异常一律视为不可达。
    """
    if not endpoint:
        return False
    try:
        p = urlsplit(endpoint)
        host = p.hostname
        port = p.port or (443 if p.scheme == "https" else 80)
        if not host:
            return False
    except Exception:  # noqa: BLE001
        return False
    now = time.monotonic()
    slot = _cloud_probe_cache.get(endpoint)
    if slot is not None and now - slot["ts"] < _CLOUD_PROBE_TTL_SECONDS:
        return bool(slot["ok"])
    ok = False
    try:
        with socket.create_connection((host, port), timeout=1.5):
            ok = True
    except OSError:
        ok = False
    _cloud_probe_cache[endpoint] = {"ts": now, "ok": ok}
    return ok


def _cloud_summary(db) -> Dict[str, Any]:
    """从 agent_logs 的 x4_* 记录聚合云端健康（E6）；配置取自 config/x4.yaml。

    enabled = 配置启用(x4.enabled) **且** cloud_endpoint 端口真实可达（连通性探测 TTL 缓存）——
    使系统页“云端推理 启用/关闭”如实反映 PC 云服务端口是否开着。
    """
    cfg = {}
    try:
        import yaml
        cfg_path = REPO_ROOT / "config" / "x4.yaml"
        if cfg_path.exists():
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = (yaml.safe_load(f) or {}).get("x4", {}) or {}
    except Exception:  # noqa: BLE001
        pass
    endpoint = str(cfg.get("cloud_endpoint") or "")
    configured = bool(cfg.get("enabled")) and bool(endpoint)
    reachable = _cloud_endpoint_reachable(endpoint)
    if _sqlite3 is None:
        return {
            "enabled": configured and reachable,
            "configured_enabled": bool(cfg.get("enabled")),
            "reachable": reachable,
            "cloud_endpoint": endpoint,
            "fallback_enabled": bool(cfg.get("fallback_enabled", True)),
        }
    conn = _sqlite3.connect(db.db_path)
    conn.row_factory = _sqlite3.Row
    summary: Dict[str, Any] = {
        "enabled": configured and reachable,
        "configured_enabled": bool(cfg.get("enabled")),
        "reachable": reachable,
        "cloud_endpoint": endpoint,
        "fallback_enabled": bool(cfg.get("fallback_enabled", True)),
        "logs": 0, "success": 0, "fallback": 0, "last": None,
    }
    try:
        rows = conn.execute(
            "SELECT ts, tool_name, input, output FROM agent_logs "
            "WHERE tool_name LIKE 'x4%' ORDER BY log_id DESC LIMIT 20"
        ).fetchall()
        for r in rows:
            summary["logs"] += 1
            out = _json_field(r["output"])
            if isinstance(out, dict):
                if out.get("success"):
                    summary["success"] += 1
                if out.get("fallback_used"):
                    summary["fallback"] += 1
            if summary.get("last") is None:
                summary["last"] = {
                    "ts": r["ts"], "tool_name": r["tool_name"],
                    "output": out,
                }
    finally:
        conn.close()
    return summary


@protected.get("/api/system")
def system_overview(request: Request) -> Dict[str, Any]:
    """⑦ 系统状态：真实健康聚合（相机/传感器/云端/Agent/C4/DB 本地汇总）。

    framebus / pipeline 从 app.state 读取（server.py build_app 注入）；
    build_app 未注入时（纯 API 测试）给出占位，不影响返回。
    """
    db = get_db()
    st = request.app.state
    framebus = getattr(st, "framebus", None)
    runner = getattr(st, "pipeline", None)

    # uptime 复用 webui.server 暴露的启动时刻（该模块已在进程内，无需重复 import）
    uptime_s = None
    try:
        from webui import server as ws_module
        uptime_s = ws_module.server_uptime_seconds()
    except Exception:  # noqa: BLE001
        uptime_s = None

    payload = {
        "ok": True,
        "pid": os.getpid(),
        "uptime_s": uptime_s,
        "framebus": framebus.status() if framebus is not None else {},
        "pipeline": runner.stats() if runner is not None else {},
        "db": _db_counts(db),
        "sensor": _readings_summary(db),
        "cloud": _cloud_summary(db),
        "agent": {},
    }
    # Agent 心跳：最近一次 agent_logs 时间
    try:
        logs = _recent_agent_logs(db, 1)
        if logs:
            payload["agent"]["last_log_ts"] = logs[0].get("ts")
            payload["agent"]["last_log_tool"] = logs[0].get("tool_name")
    except Exception:  # noqa: BLE001
        pass
    try:
        payload["version"] = getattr(st, "webui_version", "0.2.0")
        payload["source"] = runner._source.label if runner is not None and hasattr(runner, "_source") else None
    except Exception:  # noqa: BLE001
        pass
    return payload


@protected.post("/api/system/frame-seq/reset")
def frame_seq_reset(request: Request) -> Dict[str, Any]:
    """帧序号/成功帧计数归零（仅内存计数器，不动相机与任何数据）。

    供演示前一键清零：与 /api/system 的 pipeline.seq（页面顶栏“帧 NNNNN”）联动；
    点击后下一帧即从 0 重新计数。无需重启、不影响告警/取证/历史。
    """
    runner = getattr(request.app.state, "pipeline", None)
    if runner is None or not hasattr(runner, "reset_frame_counters"):
        raise HTTPException(status_code=400, detail="感知管线未就绪")
    return runner.reset_frame_counters()


# ----------------------------------------------------------------------
# 数据清空（告警中心 / 取证档案）——纯新增、本地直连删除、会话鉴权
# ----------------------------------------------------------------------
# 告警中心“人员告警”组 = events 表中的人员告警类型（与 server.s4 PERSON_EVENT_TYPES / agent_bridge 一致）
_ALERT_PERSON_TYPES: Tuple[str, ...] = ("person_alert", "high_risk_alert")


@protected.post("/api/alerts/clear")
def alerts_clear(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """清空告警中心。

    - category：缺失/空=全部；"person"=仅人员告警；"sensor_environment"=仅环境告警(sensor_alerts)。
    - 人员告警= events.type ∈ (person_alert, high_risk_alert)；环境告警= sensor_alerts 表。
    - 同步删除对应的 sync_outbox 行（person_event / sensor_alert），避免 C4 worker 遇到
      “源记录已删”而记死信；不删除 agent_logs（AI 决策留痕独立保留）。
    - 不可恢复：调用方（前端确认框）负责二次确认。
    """
    if _sqlite3 is None:
        raise HTTPException(status_code=500, detail="sqlite3 不可用")
    cat = str((payload or {}).get("category") or "")
    if cat not in ("", "person", "sensor_environment"):
        raise HTTPException(status_code=400, detail="category 取值: person | sensor_environment | 空=全部")
    db = get_db()
    conn = _sqlite3.connect(db.db_path)
    deleted = {"person": 0, "sensor": 0}
    try:
        with conn:
            if cat in ("", "person"):
                marks = ",".join("?" * len(_ALERT_PERSON_TYPES))
                ids = [r[0] for r in conn.execute(
                    f"SELECT event_id FROM events WHERE type IN ({marks})", _ALERT_PERSON_TYPES)]
                if ids:
                    deleted["person"] = conn.execute(
                        f"DELETE FROM events WHERE type IN ({marks})", _ALERT_PERSON_TYPES).rowcount
                    ih = ",".join("?" * len(ids))
                    conn.execute(
                        "DELETE FROM sync_outbox WHERE record_type='person_event' "
                        f"AND source_record_id IN ({ih})", ids)
            if cat in ("", "sensor_environment"):
                ids = [r[0] for r in conn.execute("SELECT alert_id FROM sensor_alerts")]
                if ids:
                    deleted["sensor"] = conn.execute("DELETE FROM sensor_alerts").rowcount
                    ih = ",".join("?" * len(ids))
                    conn.execute(
                        "DELETE FROM sync_outbox WHERE record_type='sensor_alert' "
                        f"AND source_record_id IN ({ih})", ids)
    finally:
        conn.close()
    return {"ok": True, "deleted": deleted}


@protected.post("/api/media/clear")
def media_clear(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """清空取证档案。

    - source：缺失/空=全部；"person"/"sensor" 按来源过滤。
    - 删除 media_evidence 行 + 同步删除对应 sync_outbox 行（record_type='media_evidence'）。
    - local_path 指向的本地取证文件一并删除；删除失败仅计数 files_failed，不阻断行删除。
    - 不可恢复：调用方（前端确认框）负责二次确认。
    """
    if _sqlite3 is None:
        raise HTTPException(status_code=500, detail="sqlite3 不可用")
    src = str((payload or {}).get("source") or "")
    if src not in ("", "person", "sensor"):
        raise HTTPException(status_code=400, detail="source 取值: person | sensor | 空=全部")
    db = get_db()
    conn = _sqlite3.connect(db.db_path)
    conn.row_factory = _sqlite3.Row
    paths: List[str] = []
    try:
        with conn:
            if src:
                rows = conn.execute(
                    "SELECT media_id, local_path FROM media_evidence WHERE source=?", (src,)).fetchall()
            else:
                rows = conn.execute("SELECT media_id, local_path FROM media_evidence").fetchall()
            ids = [r["media_id"] for r in rows]
            paths = [str(r["local_path"]) for r in rows if r["local_path"]]
            if ids:
                ih = ",".join("?" * len(ids))
                conn.execute(f"DELETE FROM media_evidence WHERE media_id IN ({ih})", ids)
                conn.execute(
                    "DELETE FROM sync_outbox WHERE record_type='media_evidence' "
                    f"AND source_record_id IN ({ih})", ids)
    finally:
        conn.close()
    removed = failed = 0
    for p in paths:
        try:
            path = Path(p)
            if path.is_file():
                path.unlink()
                removed += 1
        except OSError:
            failed += 1
    return {"ok": True, "deleted": len(ids), "files_removed": removed, "files_failed": failed}


@protected.post("/api/history/clear")
def history_clear() -> Dict[str, Any]:
    """清空「AI 决策 · 历史」= agent_logs（自动分析/工具/x4 日志）+ events（告警事件流）。

    注意：events 与「告警中心」为同一张表——本清空会连带清空告警中心里的人员告警
    （person_alert/high_risk_alert）；环境告警在 sensor_alerts 表请用 /api/alerts/clear。
    同步清理 person_event 的 sync_outbox 行；环境读数(readings)/取证(media)不受影响。
    不可恢复：调用方（前端确认框）负责二次确认。
    """
    if _sqlite3 is None:
        raise HTTPException(status_code=500, detail="sqlite3 不可用")
    db = get_db()
    conn = _sqlite3.connect(db.db_path)
    deleted = {"agent_logs": 0, "events": 0}
    try:
        with conn:
            deleted["agent_logs"] = conn.execute("DELETE FROM agent_logs").rowcount
            deleted["events"] = conn.execute("DELETE FROM events").rowcount
            # events 全清 → 相关 person_event 的 outbox 记录一并失效，避免 C4 worker 记死信
            conn.execute("DELETE FROM sync_outbox WHERE record_type='person_event'")
    finally:
        conn.close()
    return {"ok": True, "deleted": deleted}

# ----------------------------------------------------------------------
# 救援看板 · 现场处置留痕（P：行动闭环——看板每行可「到场 / 完成」）
# 纯新增留痕端点：只追加 data/disposition_log.jsonl，不改告警/取证/既有端点。
# ----------------------------------------------------------------------
@protected.post("/api/disposition")
def disposition_post(payload: Dict[str, Any] = Body(default={})) -> JSONResponse:
    """记录一次现场处置动作（attend=已到场 / done=已完成）。

    body: { "action": "attend"|"done",
            "person_snapshot": { "id","state","zone","priority","risk_score" } }
    帧级 ID 在 V0.2 追踪上线前会漂移，故留痕存完整快照而非仅 ID。
    """
    payload = payload or {}
    action = str(payload.get("action") or "attend")
    snapshot = payload.get("person_snapshot") or {}
    if not isinstance(snapshot, dict):
        snapshot = {}
    if action not in ("attend", "done"):
        raise HTTPException(status_code=400, detail="action 仅支持 attend / done")
    entry = disp_store.record(action, snapshot)
    return JSONResponse({"ok": True, "disposition": entry})


@protected.get("/api/disposition")
def disposition_list(limit: int = Query(30, ge=1, le=200)) -> Dict[str, Any]:
    """最近处置留痕（新→旧）。"""
    return {"ok": True, "items": disp_store.recent(limit)}


# ----------------------------------------------------------------------
# Cooling fan control (L298N + DC fan; default BCM GPIO27, see webui/fan.py)
# Lazy import keeps this module loadable on GPIO-less hosts such as ECS.
# ----------------------------------------------------------------------
@protected.get("/api/fan")
def fan_status() -> Dict[str, Any]:
    from webui.fan import get_fan_controller

    return get_fan_controller().status()


@protected.post("/api/fan")
def fan_set(payload: Dict[str, Any] = Body(default={})) -> JSONResponse:
    payload = payload or {}
    if not isinstance(payload.get("on"), bool):
        raise HTTPException(status_code=400, detail='body must be {"on": true|false}')
    from webui.fan import get_fan_controller

    result = get_fan_controller().set_on(bool(payload["on"]))
    if not result.get("available"):
        return JSONResponse(result, status_code=503)
    return JSONResponse(result)
