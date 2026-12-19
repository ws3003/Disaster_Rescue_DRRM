"""webui/server.py — D1 单进程一体化装配入口。

启动方式（对应 webui-all-in-one-plan.md §7）：
    python -m webui.server --config config/edge.yaml --port 8080
    python -m webui.server --demo                  # 无摄像头演示模式（合成帧源）

单进程内装配（互不干扰、背压取决）：
    CameraService(唯一摄像头) ── FrameReader → PipelineRunner(感知线程)
        ├ 感知线程 → FrameHub(标注图 + observe) → /stream.mjpg (D2) + /api/observe
    FastAPI(app) ── 静态页 + /api/health（登录鉴权/告警/曲线/媒体等页面属后续里程碑 D4/M0~M5）

红线：本模块为纯新增，不改动既有功能代码；对既有代码仅导入复用。
sys.path 处理：src 模块间使用裸导入（如 `import detector`），且部分代码用
`from src.xxx import ...`，因此把「仓库根目录」与「src/」都加入 sys.path。
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

_LOGGER = logging.getLogger("webui.server")

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"

import time as _time_module  # noqa: E402  (health 的 uptime 计算用)
_SERVER_START = _time_module.monotonic()


def server_uptime_seconds() -> float:
    """进程启动以来经过的秒数（供 /api/system 聚合）。"""
    return _time_module.monotonic() - _SERVER_START


def _setup_sys_path() -> Path:
    """把仓库根与 src/ 加入 sys.path（幂等），返回仓库根路径。"""
    for p in (_REPO_ROOT, _SRC_DIR):
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
    return _REPO_ROOT


# ----------------------------------------------------------------------
# 感知链装配（复用 V4.3 推理器；与 src/main.py::run 一致）
# ----------------------------------------------------------------------
def build_chain(pipeline_config: str):
    from src.detector import Detector, load_config, resolve_device
    from src.pose import PoseEstimator
    from src.risk import Riskevaluator
    from src.state import StateClassifier

    cfg = load_config(pipeline_config)
    det = Detector(pipeline_config)
    pe = PoseEstimator(pipeline_config)
    clf = StateClassifier()
    rk = Riskevaluator(pipeline_config)
    device = resolve_device(cfg)
    return cfg, det, pe, clf, rk, device


class _ThrottledX4Db:
    """节流版 agent_logs 写壳：只放行「每 min_interval_seconds 一条 x4_infer」，稀有事件(x4_circuit/x4_probe)照常转发。

    仅代理 Database.save_agent_log（src/x4.logging 只调这一个接口）；节流丢弃返回 None，
    上游 record_inference 视为 ok=True/log_id=None，不影响服务行为。不改 src/x4。
    """

    def __init__(self, real, min_interval_seconds: float):
        self._real = real
        self._min = max(1.0, float(min_interval_seconds))
        self._lock = threading.Lock()
        self._last = 0.0

    def save_agent_log(self, *args, **kwargs):
        tool = args[1] if len(args) >= 2 else kwargs.get("tool_name")
        if str(tool).startswith("x4_infer"):
            now = _time_module.monotonic()
            with self._lock:
                if now - self._last < self._min:
                    return None  # 节流：丢弃本次逐帧推理日志
                self._last = now
        return self._real.save_agent_log(*args, **kwargs)


def _maybe_wrap_x4(det, x4_config_path: Optional[str] = None):
    """X4 云边协同：把本地 det 包成「云端优先 / 边缘兜底」检测器（复用 src/x4 现成服务）。

    - 仅当 config/x4.yaml `enabled` 且 `cloud_endpoint` 非空时才接入；否则原样返回 det。
    - 复用已加载的本地 det 作为 edge_detect（云端失败回退到同一份本地 YOLO，不重复加载）。
    - 日志节流：X4DetectionService 默认逐帧写 agent_logs（webui ~2.5fps ≈150 条/分钟），
      会刷爆 Agent 工具日志/DB；故用 _ThrottledX4Db 把 x4_infer 压到每 X4_LOG_INTERVAL（默认
      120s）一条，系统页仍能看到云端真实留痕但不刷屏（x4_circuit/x4_probe 稀有事件照常入库）。
    - 云端 Bearer token 由进程环境变量 X4_API_TOKEN 提供（src/x4.http_transport 自行读取）。
    """
    try:
        from src.database.db import Database
        from src.x4.composition import build_x4_perception
        from src.x4.config import load_x4_config

        x4_path = x4_config_path or str(_REPO_ROOT / "config" / "x4.yaml")
        x4cfg = load_x4_config(x4_path)
        if not (getattr(x4cfg, "enabled", False)
                and str(getattr(x4cfg, "cloud_endpoint", "") or "").strip()):
            _LOGGER.info("X4 未启用/未配置云端端点，保持纯本地检测")
            return det
        try:
            log_interval = float(os.environ.get("X4_LOG_INTERVAL", "120") or "120")
        except ValueError:
            log_interval = 120.0
        svc = build_x4_perception(
            cfg=x4cfg,
            edge_detect=lambda frame: det.detect_frame(frame),  # edge_detect 契约：(frame)->List
            det_only=True, record=True,
            db=_ThrottledX4Db(Database(db_path=str(_REPO_ROOT / "data" / "drrm.db")),
                              min_interval_seconds=log_interval),
        )
        _LOGGER.info(
            "X4 云边协同已接入：cloud=%s（失败自动回退本地；推理日志节流 %.0fs/条）",
            x4cfg.cloud_endpoint, log_interval,
        )
        return svc
    except Exception as exc:  # noqa: BLE001 —— X4 装配失败绝不影响 webui 启动
        _LOGGER.warning("X4 装配失败，保持纯本地检测: %s", exc)
        return det


# ----------------------------------------------------------------------
# 帧源创建
# ----------------------------------------------------------------------
def _make_source(repo: Path, demo: bool, width: int, height: int, fps: float,
                 no_camera: bool = False):
    """返回 (source, camera_service|None)。

    - no_camera=True: 完全不碰摄像头，直接离线占位帧源（网页照常服务，画面显示
      "FRAME SOURCE OFFLINE"，右上角相机离线）；
    - demo=True: 样例图演示帧源；
    - 否则真实模式，摄像头启动失败自动降级 demo → offline（不给白屏）。
    """
    from webui.sources import CameraSource, DemoSource, OfflineSource

    if no_camera:
        return OfflineSource("摄像头已由 --no-camera 关闭（去掉此参数重启即可恢复）"), None

    if demo:
        return DemoSource(pattern=str(repo / "data" / "test_images" / "*.jpg")), None

    from src.camera_service import CameraService

    try:
        service = CameraService(width=width, height=height, fps=fps, queue_size=24)
        service.start()
        if service.fault():
            raise RuntimeError(f"CameraService 故障: {service.fault()}")
        source = CameraSource(service, width, height, fps)
        _LOGGER.info("摄像头就绪：%dx%d @ %.0ffps（唯一所有权 CameraService）", width, height, fps)
        return source, service
    except Exception as exc:  # noqa: BLE001 —— 无摄像头/启动失败：自动降级 demo 演示
        reason = f"真实摄像头启动失败: {type(exc).__name__}: {exc}"
        if service is not None:
            try:
                service.stop()
                service.close()
            except Exception:  # noqa: BLE001
                pass
        _LOGGER.warning("%s —— 已自动降级为 demo 合成帧源", reason)
        demo_src = DemoSource(pattern=str(repo / "data" / "test_images" / "*.jpg"))
        if demo_src.online:
            return demo_src, None
        return OfflineSource(reason), None


# ----------------------------------------------------------------------
# FastAPI 装配
# ----------------------------------------------------------------------
def build_app(framebus, runner) -> "FastAPI":
    from fastapi import Depends, FastAPI
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    from webui.api import protected as api_protected
    from webui.api import public as api_public
    from webui.auth import require_api, require_page
    from webui.stream import latest_jpeg, make_streaming_response

    static_dir = Path(__file__).resolve().parent / "static"
    app = FastAPI(title="DRRM WebUI", version="0.2.0", docs_url=None, redoc_url=None)

    # 供 /api/system 聚合的运行时状态（build 时注入；会话由 webui.auth 管理）
    from webui import __version__ as _webui_version
    app.state.framebus = framebus
    app.state.pipeline = runner
    app.state.webui_version = _webui_version

    # 静态资源（css/js/vendor）公开；业务页面走下方受保护路由
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # P0-2：静态资源 no-cache —— 改 css/js 后普通刷新即生效（配合 etag 304 仍省带宽，
    # 避免反复出现的「改了界面看不到新版本、必须 Ctrl+Shift+R 硬刷」问题）。
    # 只对 /static/ 路径设置响应头；其余路径（尤其 /stream.mjpg MJPEG 流式响应）
    # 纯透传、不触碰响应体，避免中间件干扰流式输出。
    @app.middleware("http")
    async def static_cache_ctl(request, call_next):
        if not request.url.path.startswith("/static/"):
            return await call_next(request)
        response = await call_next(request)
        if response is not None:
            response.headers["Cache-Control"] = "no-cache"
        return response

    # D4 登录页为唯一公开页面（未登录 307 跳转目标）
    @app.get("/login.html")
    def login_page():
        return FileResponse(str(static_dir / "login.html"))

    # D4 登录/登出 + D5 数据 API（受保护端点经 require_api 校验会话）
    app.include_router(api_public)
    app.include_router(api_protected)

    # D4：业务页面全部要求会话；未登录 307 → /login.html
    _PAGE_ROUTES = {
        "/": "index.html",            # ① 实时监控
        "/env": "env.html",           # ② 环境数据
        "/alerts": "alerts.html",     # ③ 告警中心
        "/media": "media.html",       # ④ 取证档案
        "/ai": "ai.html",             # ⑤ AI 决策
        "/voice": "voice.html",       # ⑥ 语音交互
        "/system": "system.html",     # ⑦ 系统状态
        "/screen": "screen.html",     # ⑧ 作战指挥大屏（DataV 投屏展示）
    }
    for _path, _name in _PAGE_ROUTES.items():
        def _make_page(name: str = _name):
            def _page():
                return FileResponse(str(static_dir / name))
            return _page
        app.get(_path, dependencies=[Depends(require_page)])(_make_page())

    # ======================================================================
    # feidu 新大屏 /screen-v2（静态构建产物 screen/.output/public；旧 /screen DataV 不受影响）
    # - /screen-v2/_nuxt、/screen-v2/imgs：静态资源（同 /static 一致，公开挂载）
    # - /screen-v2、/screen-v2/：HTML 入口，会话保护（未登录 307 → /login.html）
    # - /screen-v2/favicon.ico：单独资源路由
    # 产物未构建时入口返回 503 提示，不影响其它路由。
    # ======================================================================
    _screen_dist: Optional[Path] = None
    for _cand in (
        Path(__file__).resolve().parent.parent / "screen" / ".output" / "public",
        Path(__file__).resolve().parent.parent / "screen" / "dist",
    ):
        if _cand.is_dir() and (_cand / "index.html").is_file():
            _screen_dist = _cand
            break
    _screen_dist = _screen_dist or (
        Path(__file__).resolve().parent.parent / "screen" / ".output" / "public"
    )
    for _sub in ("_nuxt", "imgs"):
        _d = _screen_dist / _sub
        if _d.is_dir():
            app.mount(
                f"/screen-v2/{_sub}",
                StaticFiles(directory=str(_d)),
                name=f"screen_{_sub}",
            )

    _screen_index = _screen_dist / "index.html"
    _screen_fav = _screen_dist / "favicon.ico"

    @app.get("/screen-v2", dependencies=[Depends(require_page)])
    @app.get("/screen-v2/", dependencies=[Depends(require_page)])
    def screen_v2_page():
        from fastapi.responses import JSONResponse
        if _screen_index.is_file():
            return FileResponse(str(_screen_index))
        return JSONResponse(
            {"ok": False, "error": "screen-v2 尚未构建：cd screen && npm run generate（或执行 scripts/build_screen.sh）"},
            status_code=503,
        )

    @app.get("/screen-v2/favicon.ico")
    def screen_v2_favicon():
        from fastapi.responses import JSONResponse
        if _screen_fav.is_file():
            return FileResponse(str(_screen_fav))
        return JSONResponse({"ok": False, "error": "not found"}, status_code=404)

    @app.get("/stream.mjpg", dependencies=[Depends(require_api)])
    def stream(profile: str = "lan"):
        """D2：MJPEG over HTTP；profile=cloud is a low-bitrate WAN substream."""
        return make_streaming_response(framebus, profile=profile)

    @app.get("/api/frame.jpg", dependencies=[Depends(require_api)])
    def frame_jpg(profile: str = "cloud"):
        """One latest JPEG for snapshot polling; avoids slow-client stream backlog."""
        from fastapi.responses import JSONResponse, Response

        jpeg = latest_jpeg(framebus, profile=profile)
        if not jpeg:
            return JSONResponse({"ok": False, "error": "no frame"}, status_code=404)
        return Response(
            content=jpeg,
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    @app.get("/api/observe", dependencies=[Depends(require_api)])
    def observe():
        """最近一帧结构化结果：person 列表/状态/风险/排序/帧信息。"""
        entry = framebus.get_latest()
        if entry is None:
            return {"ok": False, "source": None, "error": "尚无任何帧", "persons": [], "ranking": []}
        return entry.meta

    @app.get("/api/health")
    def health():
        st = {}
        try:
            st = runner.stats() if runner is not None else {}
            st.update(framebus.status())
        except Exception as exc:  # noqa: BLE001
            st = {"error": f"{type(exc).__name__}: {exc}"}
        return {
            "status": "ok",
            "pid": os.getpid(),
            "uptime_s": round(_time_module.monotonic() - _SERVER_START, 1),
            "framebus": st,
        }

    @app.get("/favicon.ico")
    def favicon():
        return FileResponse(str(static_dir / "favicon.svg"), media_type="image/svg+xml")

    return app


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="webui.server",
        description="DRRM 树莓派本地 Web UI —— D1 单机一体化 + D2 MJPEG",
    )
    p.add_argument("--config", default=str(_REPO_ROOT / "config" / "edge.yaml"),
                   help="边缘配置（camera 分辨率等；默认 config/edge.yaml）")
    p.add_argument("--pipeline-config", default=str(_REPO_ROOT / "config" / "config.yaml"),
                   help="V0.1.5 感知配置（模型/可视化；默认 config/config.yaml）")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--demo", action="store_true",
                   help="演示模式：合成帧源（无需真实摄像头/不占用相机）")
    p.add_argument("--no-camera", action="store_true",
                   help="完全禁用摄像头：不开相机，直接离线占位帧源（网页照常服务）。"
                        "与 --demo 混用时本参数优先")
    p.add_argument("--jpeg-quality", type=int, default=85, help="MJPEG JPEG 质量 0-100")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


def _load_camera_cfg(config_path: str) -> Tuple[int, int, float]:
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            edge = yaml.safe_load(f) or {}
        cam = edge.get("camera", {}) or {}
        w = int(cam.get("width", 1280))
        h = int(cam.get("height", 720))
        fps = float(cam.get("fps", 15.0))
        return w, h, fps
    except FileNotFoundError:
        _LOGGER.warning("未找到配置 %s，使用默认摄像头参数", config_path)
        return 1280, 720, 15.0


def run(args: argparse.Namespace) -> int:
    repo = _setup_sys_path()

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    width, height, cam_fps = _load_camera_cfg(args.config)

    # 感知链装配（模型加载约需数秒）
    _LOGGER.info("装配感知链（模型加载中）...")
    cfg, det, pe, clf, rk, device = build_chain(args.pipeline_config)
    det = _maybe_wrap_x4(det)          # X4 云边协同（config/x4.yaml 未启用则原样返回）
    _LOGGER.info("感知链就绪：device=%s", device)

    from webui.agent_bridge import AgentBridge
    from webui.framehub import FrameHub
    from webui.pipeline import PipelineRunner
    from webui.sensor_runner import start_sensor_sampling, stop_sensor_sampling

    framebus = FrameHub(jpeg_quality=args.jpeg_quality)
    source, camera_service = _make_source(repo, args.demo, width, height, cam_fps,
                                          no_camera=args.no_camera)
    # 实时感知 → Agent 自动决策闭环（告警落库/取证/自动云端分析；纯新增复用 src.agent）
    agent_bridge: Optional[AgentBridge] = None
    runner = None
    if True:  # 恒真块仅为让 closure 安全引用尚未赋值的 runner
        # presence_provider：当前帧检出人员快照（环境巡检判断"有人在场"）。
        # 从 framebus 最新 meta 读 persons；无帧 → 空（无人）。
        def _latest_persons() -> List[dict]:
            entry = framebus.get_latest()
            meta = entry.meta if entry is not None else {}
            return meta.get("persons") if isinstance(meta, dict) else []
        agent_bridge = AgentBridge(
            frame_provider=lambda: (runner.last_raw_frame if runner is not None else None),
            presence_provider=_latest_persons,
        )
    runner = PipelineRunner(source, framebus, cfg, det, pe, clf, rk, device,
                            agent_bridge=agent_bridge)
    runner.start()
    agent_bridge.start()

    # E7 真实采样（DS18B20）→ 同库 readings；失败返回 None 不影响 webui 本体
    sampler = start_sensor_sampling(args.config)

    app = build_app(framebus, runner)

    _LOGGER.info("uvicorn 启动：http://%s:%d  （source=%s, E7=%s）", args.host, args.port,
                 source.label, "on" if sampler is not None else "off")
    _LOGGER.info("D2 流端点: /stream.mjpg    接口: /api/observe  /api/health  /api/readings")

    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port,
                                           log_level=args.log_level.lower()))

    def _sig(signum, frame):
        _LOGGER.info("收到信号 %s，优雅退出...", signum)
        server.should_exit = True

    try:
        signal.signal(signal.SIGINT, _sig)
        signal.signal(signal.SIGTERM, _sig)
    except ValueError:
        pass  # 非主线程等环境可能不允许注册信号

    try:
        server.run()
    finally:
        _LOGGER.info("清理资源...")
        runner.shutdown()
        if agent_bridge is not None:
            agent_bridge.stop()
        try:
            source.close()
        except Exception:  # noqa: BLE001
            pass
        stop_sensor_sampling(sampler)
        if camera_service is not None:
            try:
                camera_service.stop()
                camera_service.close()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("CameraService 释放异常（忽略）: %s", exc)
        _LOGGER.info("webui 已退出")
    return 0


def main(argv=None) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())