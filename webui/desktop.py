"""webui/desktop.py — PyQt5 桌面壳（方案 A：QWebEngineView 嵌入现有 webui）。

把整个 webui（登录页 + 7 个业务页 + DataV 大屏皮肤）装进树莓派本机一个
全屏无边框 Qt 窗口，气质 = 一体化大屏终端：

- 加载 http://127.0.0.1:{port}（本机回环，浏览器录音/权限属安全上下文可满足）
- 自动拉起：端口未监听时后台执行 start_webui.sh（含 env 文件/密钥/密码解析），
  轮询就绪再连接；`--attach` 只连已运行服务、不自动拉起
- 自动登录：密码解析链与 start_webui.sh 一致（--password > env WEBUI_PASSWORD
  > ~/.config/disaster-rescue/webui.env > 123456），调 POST /api/login 取 HttpOnly
  会话 cookie 注入本地 store → 直进大屏主页面，免输密码
- F11 全屏/窗口化切换；F5 / Ctrl+R 刷新（webui 静态文件无 max-age，改后需刷新）；
  Ctrl+Q 或关窗退出壳程序（webui 服务默认保留，--stop-server-on-quit 才 SIGTERM）

用法：
    python -m webui.desktop                           # 全屏 + 自动拉起 + 自动登录
    python -m webui.desktop --windowed --width 1280 --height 800
    python -m webui.desktop --attach                   # 只连已运行服务，不自动拉起
    python -m webui.desktop --screenshot /tmp/s.png    # 首帧截图后退出（验证用）
    python -m webui.desktop --debug                    # 详细日志

红线：纯新增模块，不 import webui.server / webui.api，不影响既有进程热运行。
平台要点：树莓派 QtWebEngine 需 --no-sandbox --disable-dev-shm-usage --disable-gpu
（软渲染；DataV 皮肤为 SVG/DOM 不需 WebGL），MJPEG、语音页均可用。
环境变量 QTWEBENGINE_CHROMIUM_FLAGS 可整体覆盖默认标志。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from webui._shell_common import port_listening, resolve_password, spawn_server, wait_ready

# ---- 必须在 QtWebEngineWidgets 导入前设置（Chromium 进程参数）----
# 树莓派 QtWebEngine 必需：
#   --no-sandbox            找不到自家 setuid sandbox → 子进程 page_allocator 崩溃
#   --disable-dev-shm-usage 规避 weak shm 场景
#   --disable-gpu           软渲染，防黑屏（DataV 皮肤是 SVG/DOM，不需要 WebGL）
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-dev-shm-usage --disable-gpu"
)

from PyQt5.QtCore import Qt, QTimer, QUrl  # noqa: E402
from PyQt5.QtGui import QKeySequence  # noqa: E402
from PyQt5.QtWebEngineWidgets import (  # noqa: E402
    QWebEnginePage,
    QWebEngineSettings,
    QWebEngineView,
)
from PyQt5.QtWidgets import QApplication, QMainWindow, QShortcut  # noqa: E402

_LOGGER = logging.getLogger("webui.desktop")


# ----------------------------------------------------------------------
# 主窗口
# ----------------------------------------------------------------------
class DesktopWindow(QMainWindow):
    def __init__(self, base_url: str, password: str, screenshot: str | None = None):
        super().__init__()
        self.base_url = base_url.rstrip("/")
        self.password = password
        self._screenshot = screenshot
        self._login_attempted = False

        self.setWindowTitle("DRRM 大屏终端")
        self.setMinimumSize(800, 500)

        self.view = QWebEngineView(self)
        self.setCentralWidget(self.view)

        st = self.view.settings()
        st.setAttribute(QWebEngineSettings.JavascriptEnabled, True)
        st.setAttribute(QWebEngineSettings.LocalStorageEnabled, True)
        st.setAttribute(QWebEngineSettings.PluginsEnabled, True)

        # 一体机：浏览器录音/摄像头/通知权限一律放行
        # （语音页走 http://127.0.0.1 安全上下文，麦克风可直接授权）
        page = self.view.page()
        page.featurePermissionRequested.connect(
            lambda url, feature: page.setFeaturePermission(
                url, feature, QWebEnginePage.PermissionGrantedByUser
            )
        )

        # 快捷键
        QShortcut(QKeySequence(Qt.Key_F11), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence("F5"), self, activated=self.view.reload)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.view.reload)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)

        # 自动登录：页面（含 307 跳登录页）加载完成后跑一次性登录脚本。
        # 用 fetch /api/login 让浏览器自己接收 Set-Cookie（HttpOnly 由内核写 cookie），
        # 成功即 location.href='/' → 大屏主页；失败留在登录页手动输入。
        self._login_script = (
            "(async () => {try {"
            "const r = await fetch('/api/login',{method:'POST',"
            "headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({password:" + json.dumps(password) + "}),"
            "credentials:'same-origin'});"
            "if (r.ok){location.href='/';}"
            "else{document.title='DRRM-LOGIN-FAIL';}"
            "}catch(e){document.title='DRRM-LOGIN-FAIL';}"
            "})()"
        )
        self.view.loadFinished.connect(self._on_load_finished)

        if self._screenshot:
            self._screenshot_polls = 0
            self._snap_timer = QTimer(self)
            self._snap_timer.timeout.connect(self._maybe_snap)

        # 先设根路径：无会话 cookie 时服务端 307 → /login.html，随后由登录脚本接管
        self.view.setUrl(QUrl(self.base_url))

    # ---- 页面/登录逻辑 ----
    # noqa: ANN001 —— Qt signal 回调用位置参数，忽略注解检查
    def _on_load_finished(self, ok: bool) -> None:  # noqa: ANN001
        if not ok:
            _LOGGER.warning("页面加载异常（网络/服务端仍可能在恢复）")
        if self._login_attempted:
            return
        self._login_attempted = True
        self.view.page().runJavaScript(self._login_script)
        _LOGGER.info("已执行自动登录脚本（fetch /api/login → 跳 /）")
        if self._screenshot:
            self._snap_timer.start(1000)

    # ---- 窗口行为 ----
    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _maybe_snap(self) -> None:
        self._screenshot_polls += 1
        path = self.view.url().path()
        if path in ("/", "/index.html"):
            self._snap_timer.stop()
            QTimer.singleShot(2500, self._snap_now)
        elif self._screenshot_polls > 30:
            # 30s 仍未到主页（登录失败/加载慢），照拍以便排查
            self._snap_timer.stop()
            QTimer.singleShot(500, self._snap_now)

    def _snap_now(self) -> None:
        self.grab().save(self._screenshot)
        _LOGGER.info("首帧截图已保存：%s", self._screenshot)
        app = QApplication.instance()
        if app is not None:
            app.quit()


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DRRM webui PyQt5 桌面壳")
    parser.add_argument("--port", type=int, default=8081, help="webui 端口（默认 8081）")
    parser.add_argument("--attach", action="store_true", help="只连已运行服务，不自动拉起")
    parser.add_argument("--password", default=None, help="登录密码（缺省按解析链解析）")
    parser.add_argument("--windowed", action="store_true", help="窗口化启动（默认全屏无边框）")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument(
        "--stop-server-on-quit",
        action="store_true",
        help="退出时 SIGTERM 掉「本次拉起」的 webui（慎用：相机释放可能挂起，需 kill -9）",
    )
    parser.add_argument("--screenshot", default=None, metavar="PNG", help="首帧截图后退出（验证用）")
    parser.add_argument("--debug", action="store_true", help="DEBUG 日志")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    # ---- 服务就绪检查 / 自动拉起 ----
    already = port_listening(args.port)
    spawned: subprocess.Popen | None = None
    if not already:
        if args.attach:
            _LOGGER.error("--attach 指定但端口 %s 未监听：请先启动 webui（start_webui.sh）", args.port)
            return 2
        spawned = spawn_server(args.port)
        if not wait_ready(args.port, timeout=120):
            _LOGGER.error("等待 webui 就绪超时（120s），排查：tail /tmp/webui_desktop_server.log")
            return 3
        _LOGGER.info("webui 已就绪（端口 %s）", args.port)
    else:
        _LOGGER.info("检测到端口 %s 已有 webui 在运行，直接连接", args.port)

    password = resolve_password(args.password)

    # ---- Qt 起动 ----
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication([sys.argv[0]])
    # 默认：关窗即退出壳程序（webui 服务是否保留由 --stop-server-on-quit 决定）

    base_url = f"http://127.0.0.1:{args.port}"
    win = DesktopWindow(base_url, password, screenshot=args.screenshot)
    if args.windowed:
        win.resize(args.width, args.height)
        win.show()
    else:
        win.showFullScreen()

    rc = app.exec_()

    if args.stop_server_on_quit and spawned is not None:
        _LOGGER.warning("按 --stop-server-on-quit SIGTERM 本次拉起的 webui（相机若挂起需 kill -9）")
        try:
            spawned.terminate()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("终止 webui 失败：%s", exc)
    _LOGGER.info(
        "桌面壳退出（webui 服务%s）",
        "已停止" if (args.stop_server_on_quit and spawned is not None) else "保持运行",
    )
    return rc


if __name__ == "__main__":
    sys.exit(main())