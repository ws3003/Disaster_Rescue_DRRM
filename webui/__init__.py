"""webui — 树莓派本地 Web UI（V4.4 B：D1 单机一体化 … D6 摄像头接入）。

设计决策落地（webui-all-in-one-plan.md §2）：
- D1 部署形态：本包是"单进程一体化"模块，由 `python -m webui.server` 启动，
  在一个进程内装配 CameraService + 感知管线 + FrameHub + FastAPI + MJPEG 流。
- D2 实时视频流：FrameHub 缓存最新帧（BGR + 一次性 JPEG 编码），
  `GET /stream.mjpg` 以 `multipart/x-mixed-replace` 推给前端 `<img>`。
- D3 图表库：`static/vendor/echarts.min.js` 本地 vendored（不引公网 CDN），
  环境数据页 ECharts 双轴温湿度曲线 + 阈值线。
- D4 鉴权：`webui/auth.py` 单密码登录（WEBUI_PASSWORD）+ HttpOnly 会话 cookie，
  保护全部 API / 流 / 业务页面；未登录页面 307 → /login.html。
- D5 数据访问：`webui/api.py` 复用 server.s4 只读查询与 src.sensor.config，
  本地直连 data/drrm.db，不走 S4 Bearer（页面级登录替代 token）。
- D6 摄像头接入：webui 只订阅唯一 CameraService（RunCameraSharedReader），
  绝不另开摄像头；`--no-camera` 时完全不实例化 CameraService（离线占位帧源）。

红线约束：本包为**纯新增**，不改动既有功能代码。对既有代码只做导入复用：
- src.camera_service / src.camera_lifecycle ：摄像头唯一所有权
- src.main.process_one（及 detector/pose/state/risk/ranking） ：视觉感知全链
- server.s4 / src.sensor.config ：共享查询与传感器配置（只读）

感知线程是独立订阅者（相机服务天然多路分发），不会抢占 E8 录像 / EdgeClient。
"""

__version__ = "0.2.0"
__all__ = ["FrameHub", "mjpeg_generator", "build_app"]


# webui 选项默认值（命令行参数可覆盖；不写回任何既有配置文件）
DEFAULTS = {
    "host": "0.0.0.0",
    "port": 8080,
    "jpeg_quality": 85,          # D2: MJPEG JPEG 编码质量 (0-100)
    "stream_poll": 0.05,         # MJPEG 生成器轮询间隔（无新帧时）
    "camera_width": 1280,
    "camera_height": 720,
    "camera_fps": 15.0,
}