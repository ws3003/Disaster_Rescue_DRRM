"""webui/kiosk.py — webui 大屏桌面壳（WebKitGTK 内核 + pywebview 窗口/JS 桥）。方案①。

背景：PyQt5 内置 QtWebEngine（Chromium 87）在本机 Bookworm/arm64 渲染子进程必崩
（page_allocator_internals_posix.h Check failed: Invalid argument，社区定论需换 OS 才解，
见 /home/pi/Disaster_Rescue_DRRM_V4.4_B/webui/desktop.py 顶部说明）。故桌面壳改用
Debian 原生 WebKitGTK（渲染）+ pywebview（窗口与 JS 桥），体验对齐 desktop.py：

- 全屏无边框一体机窗口，加载 http://127.0.0.1:{port}（本机回环，录音/权限安全上下文满足）
- 自动拉起：端口未监听时后台执行 start_webui.sh，轮询就绪再连接；`--attach` 只连已运行服务
- 自动登录：页面内 fetch('/api/login') → 浏览器内核落 HttpOnly cookie → 跳 /，大屏免输密码
- F11 全屏/窗口化切换；F5 / Ctrl+R 刷新（webui 静态文件无 max-age，改后需刷新）；
  Ctrl+Q 退出壳程序（webui 服务默认保留，--stop-server-on-quit 才 SIGTERM）
  —— 用周期性幂等注入的页面 keydown 监听实现，任意页面/导航后都有效
- 快捷键/登录用 js_api 桥（pywebview 原生能力），不依赖任何 Qt

依赖：`pip install pywebview` + `sudo apt install gir1.2-webkit2-4.1`。

用法：
    python -m webui.kiosk                          # 全屏 + 自动拉起 + 自动登录
    python -m webui.kiosk --windowed --width 1280 --height 800
    python -m webui.kiosk --attach                 # 只连已运行服务
    python -m webui.kiosk --screenshot /tmp/k.png  # 自动登录后整屏截图并退出（验证用）

红线：纯新增，不 import webui.server / webui.api 及任何 PyQt，不影响既有进程热运行。
若 WebKitGTK 对某页渲染异常，可快速改用系统 Chromium kiosk
（chromium --kiosk --no-first-run http://192.168.0.x:8081/）作保底。
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse

from webui._shell_common import port_listening, resolve_password, spawn_server, wait_ready

_LOGGER = logging.getLogger("webui.kiosk")


# ----------------------------------------------------------------------
# 注入给页面的两类脚本（页面自身导航后会被清除，故用周期幂等重注入）
# ----------------------------------------------------------------------
def _login_script(password: str, landing: str = "/") -> str:
    """自动登录（返回 undefined，不产生 Promise 滞留）。成功后内核落 cookie 并跳 landing。"""
    return (
        "(function(){"
        "fetch('/api/login',{method:'POST',"
        "headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({password:" + json.dumps(password) + "}),"
        "credentials:'same-origin'})"
        ".then(function(r){if(r.ok){location.href=" + json.dumps(landing) + ";}"
        "else{document.title='DRRM-LOGIN-FAIL-'+r.status;}})"
        ".catch(function(){document.title='DRRM-LOGIN-ERR';});"
        "})();"
    )


_KEY_SCRIPT = (
    "(function(){"
    "if(window.__drrm_kbd){return;}window.__drrm_kbd=true;"
    "var api=window.pywebview&&window.pywebview.api;"
    "window.addEventListener('keydown',function(e){"
    "if(e.key==='F11'){e.preventDefault();if(api)api.toggle_fullscreen();}"
    "else if(e.key==='F5'||(e.ctrlKey&&(e.key==='r'||e.key==='R'))){e.preventDefault();location.reload();}"
    "else if(e.ctrlKey&&(e.key==='q'||e.key==='Q')){e.preventDefault();if(api)api.quit();}"
    "});"
    "})();"
)


# ----------------------------------------------------------------------
# js_api 桥：JS 侧 keydown / 退出请求回调到 Python
# ----------------------------------------------------------------------
class _Api:
    def __init__(self) -> None:
        self._window = None
        self._quit_requested = False

    def attach(self, window) -> None:  # noqa: ANN001
        self._window = window

    def toggle_fullscreen(self) -> bool:
        if self._window is not None:
            try:
                self._window.toggle_fullscreen()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("切换全屏失败：%s", exc)
        return True

    def quit(self) -> bool:
        self._quit_requested = True
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("销毁窗口失败：%s", exc)
        return True


# ----------------------------------------------------------------------
# 后台工作线程（evaluate_js 经 @_pywebview_ready_call 跨线程安全）
# ----------------------------------------------------------------------
def _auto_login_worker(window, password: str, landing: str = "/") -> None:
    time.sleep(1.5)  # 等 login.html 首帧 + 桥就绪
    for _ in range(5):
        try:
            window.evaluate_js(_login_script(password, landing))
            _LOGGER.info("已触发自动登录（fetch /api/login → 跳 %s）", landing)
            return
        except Exception as exc:  # noqa: BLE001 —— 重试几次
            _LOGGER.debug("自动登录脚本注入重试：%s", exc)
            time.sleep(1.5)
    _LOGGER.warning("自动登录脚本注入多次失败，请在登录页手动输入密码")


def _keys_worker(window) -> None:  # noqa: ANN001
    while True:
        try:
            window.evaluate_js(_KEY_SCRIPT)
        except Exception:  # noqa: BLE001 —— 页面未就绪等瞬态，下一轮再试
            pass
        time.sleep(3.0)


# ----------------------------------------------------------------------
# WebKitGTK 麦克风权限：仅麦克风、弹窗确认、其它权限一律拒绝
# （pywebview GTK 后端不处理 WebKit 'permission-request' 信号，若不挂处理器，
#   getUserMedia 永远无法获授 —— 页面只会收到 NotAllowedError / 一直未决。）
# ----------------------------------------------------------------------
# 会话级麦克风授权标记：仅当前 kiosk 进程/应用会话有效，不持久化到文件/数据库。
_MIC_CONSENT = {"enabled": False}
_CONSENT_DIALOG = {"busy": False}


def _import_webkit2():
    """带版本要求的 WebKit2 导入（避免 PyGIWarning / 版本错配）。"""
    import gi

    gi.require_version("WebKit2", "4.1")
    from gi.repository import WebKit2

    return WebKit2


def _import_gtk():
    """带版本要求的 Gtk 导入。"""
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    return Gtk


def _find_webkit2_view(widget):
    """在 GTK 容器树里递归查找 WebKit2.WebView。

    兼容 pywebview 的 window.native 指向 Gtk.Window（WebView 在其子树中），
    不依赖 `window.gui.webview` 等后端私有属性。
    """
    try:
        WebKit2 = _import_webkit2()
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("kiosk 无法加载 WebKit2: %s", exc)
        return None
    if widget is None:
        return None
    if isinstance(widget, WebKit2.WebView):
        return widget
    try:
        children = widget.get_children() if hasattr(widget, "get_children") else []
    except Exception:  # noqa: BLE001 —— 非容器/正在销毁等
        children = []
    for w in children:
        found = _find_webkit2_view(w)
        if found is not None:
            return found
    return None


def _is_mic_request(req) -> bool:
    """识别“媒体权限”请求：优先 WebKit2.UserMediaPermissionRequest 类型，
    兜底按 duck-type（兼容不同 WebKitGTK 版本，也便于代码级测试）。"""
    try:
        WebKit2 = _import_webkit2()
    except Exception:  # noqa: BLE001
        WebKit2 = None
    if WebKit2 is not None and isinstance(req, WebKit2.UserMediaPermissionRequest):
        return True
    return hasattr(req, "is_for_audio_device") and hasattr(req, "is_for_video_device")


def _deny_req(req) -> None:
    try:
        req.deny()
    except Exception as exc:  # noqa: BLE001 —— 请求可能已被 WebKit 回收
        _LOGGER.warning("拒绝权限请求失败: %s", exc)


def _allow_req(req) -> None:
    try:
        req.allow()
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("允许麦克风失败: %s", exc)


def _response_yes():
    try:
        return _import_gtk().ResponseType.YES
    except Exception:  # noqa: BLE001
        return "yes"


def _on_consent_response(dialog, resp) -> None:
    """启动确认结果：仅操作者点“启用麦克风”才置为会话已授权；否则保持未授权。"""
    try:
        dialog.destroy()
    except Exception:  # noqa: BLE001
        pass
    _CONSENT_DIALOG["busy"] = False
    if resp == _response_yes():
        _MIC_CONSENT["enabled"] = True
        _LOGGER.info("启动确认：本会话已启用麦克风（之后仅音频请求将同步获准；摄像头/投屏仍拒绝）")
    else:
        _LOGGER.info("启动确认：未启用麦克风（拒绝/关闭/Esc；本次会话语音输入保持不可用）")


def _show_consent_dialog() -> bool:
    """在 GTK 主线程显示启动一次性确认；任何失败都保持未授权（fail-closed）。"""
    try:
        Gtk = _import_gtk()
    except Exception as exc:  # noqa: BLE001
        _CONSENT_DIALOG["busy"] = False
        _LOGGER.warning("无法加载 Gtk，启动确认失败 → 麦克风保持未启用: %s", exc)
        return False
    try:
        dlg = Gtk.MessageDialog(
            text="启用麦克风？",
            secondary_text=(
                "选择“启用”后，本次 kiosk 会话内网页发起的“仅音频”权限请求将自动获准，"
                "无需再次确认；摄像头或投屏请求仍将拒绝。"
            ),
            buttons=Gtk.ButtonsType.NONE,
        )
        dlg.set_title("DRRM · 启用麦克风（一次）")
        dlg.add_buttons("不启用", Gtk.ResponseType.NO, "启用麦克风", Gtk.ResponseType.YES)
        dlg.set_default_response(Gtk.ResponseType.NO)  # 不默认选中“启用”，需明确点击
        dlg.set_modal(True)
        dlg.connect("response", _on_consent_response)
        dlg.show_all()
    except Exception as exc:  # noqa: BLE001
        _CONSENT_DIALOG["busy"] = False
        _LOGGER.warning("启动确认对话框构建失败 → 麦克风保持未启用: %s", exc)
    return False


def _ask_enable_mic_once() -> None:
    """壳启动时调用：显示一次“启用麦克风”确认；幂等，避免重复弹窗。"""
    if _CONSENT_DIALOG["busy"] or _MIC_CONSENT["enabled"]:
        return
    _CONSENT_DIALOG["busy"] = True
    try:
        from gi.repository import GLib
    except Exception as exc:  # noqa: BLE001 —— 调度失败 fail-closed，保持未启用
        _CONSENT_DIALOG["busy"] = False
        _LOGGER.warning("无法调度启动确认对话框 → 麦克风保持未启用: %s", exc)
        return
    GLib.idle_add(_show_consent_dialog)


# ----------------------------------------------------------------------
# WebKitGTK 媒体权限：精确分类 + fail-closed。
# 当前 PyGObject 未暴露 is_for_audio_device()/is_for_video_device()，
# 故用 ctypes 调 WebKitGTK 已导出 C 符号做 audio/video/display 分类；
# 只有“明确仅音频(且非视频、非投屏)”且本会话已启用麦克风时才同步授权。
# ----------------------------------------------------------------------
_CLASSIFIERS = {"ready": False, "error": "", "lib": None,
                "audio": None, "video": None, "display": None}


def _load_classifiers() -> bool:
    """解析并加载 WebKitGTK 的三个媒体分类函数（只加载，不在此决策）。"""
    if _CLASSIFIERS.get("ready"):
        return True
    try:
        import ctypes
        import ctypes.util
        import glob

        path = ctypes.util.find_library("webkit2gtk-4.1")
        candidates: list = []
        if path:
            candidates.append(path)
        for pat in (
            "/usr/lib/*/libwebkit2gtk-4.1.so*",
            "/usr/lib64/*/libwebkit2gtk-4.1.so*",
            "/lib/*/libwebkit2gtk-4.1.so*",
        ):
            candidates.extend(sorted(glob.glob(pat), reverse=True))
        lib = None
        for cand in candidates:
            try:
                lib = ctypes.CDLL(cand)
                break
            except Exception:  # noqa: BLE001
                continue
        if lib is None:
            _CLASSIFIERS["error"] = "no libwebkit2gtk-4.1 found"
            return False
        names = (
            "webkit_user_media_permission_is_for_audio_device",
            "webkit_user_media_permission_is_for_video_device",
            "webkit_user_media_permission_is_for_display_device",
        )
        funcs = []
        for name in names:
            fn = getattr(lib, name, None)
            if fn is None:
                _CLASSIFIERS["error"] = "missing symbol %s" % name
                return False
            fn.argtypes = [ctypes.c_void_p]  # WebKitUserMediaPermissionRequest*
            fn.restype = ctypes.c_int        # gboolean → 0/1
            funcs.append(fn)
        _CLASSIFIERS.update(ready=True, error="", lib=lib,
                            audio=funcs[0], video=funcs[1], display=funcs[2])
        _LOGGER.info("已解析 WebKitGTK 媒体分类符号（audio/video/display）")
        return True
    except Exception as exc:  # noqa: BLE001 —— 解析失败一律 fail-closed
        _CLASSIFIERS["error"] = "%r" % (exc,)
        _LOGGER.warning("WebKitGTK 分类符号加载失败（麦克风将 fail-closed 拒绝）：%r", exc)
        return False


def _gpointer_ptr(obj) -> int:
    """从 PyGObject 对象取 C 指针（PyCapsule → int）；失败返回 0。"""
    try:
        import ctypes
        cap = getattr(obj, "__gpointer__", None)
        if cap is None:
            return 0
        get_ptr = ctypes.pythonapi.PyCapsule_GetPointer
        get_ptr.restype = ctypes.c_void_p
        get_ptr.argtypes = [ctypes.py_object, ctypes.c_char_p]
        addr = get_ptr(cap, None)
        return int(addr or 0)
    except Exception:  # noqa: BLE001
        return 0


def _classify_user_media_is_audio(req) -> bool:
    """返回 True 仅当请求“明确为仅音频”；任何无法确证 → 抛 RuntimeError（调用方 fail-closed）。"""
    # 1) PyGObject 若暴露分类方法则优先使用
    try:
        if hasattr(req, "is_for_audio_device") and hasattr(req, "is_for_video_device"):
            a = bool(req.is_for_audio_device())
            v = bool(req.is_for_video_device())
            d = bool(req.is_for_display_device()) if hasattr(req, "is_for_display_device") else False
            return a and not v and not d
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("pygi media classification failed: %r" % (exc,)) from exc
    # 2) ctypes 调 WebKitGTK C API（精确分类）
    if not _load_classifiers():
        raise RuntimeError("webkit classify symbols unavailable: %s"
                           % (_CLASSIFIERS.get("error") or "?"))
    ptr = _gpointer_ptr(req)
    if not ptr:
        raise RuntimeError("no live C pointer for media request (NULL capsule)")
    import ctypes
    try:
        audio = _CLASSIFIERS["audio"](ctypes.c_void_p(ptr))
        video = _CLASSIFIERS["video"](ctypes.c_void_p(ptr))
        display = _CLASSIFIERS["display"](ctypes.c_void_p(ptr))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("ctypes classification call failed: %r" % (exc,)) from exc
    # gboolean 契约：只接受 0/1，未知值不得当作 True
    if audio not in (0, 1) or video not in (0, 1) or display not in (0, 1):
        raise RuntimeError("classification returned non-gboolean (%r/%r/%r)"
                           % (audio, video, display))
    return bool(audio) and not bool(video) and not bool(display)


def _on_permission_request(webview, req) -> None:
    """WebKitGTK 'permission-request'：仅“会话已启用 且 明确仅音频”时同步 allow，其余 fail-closed。"""
    if not _is_mic_request(req):
        _deny_req(req)
        _LOGGER.info("权限请求拒绝：非媒体权限（%s）", type(req).__name__)
        return
    try:
        audio_only = _classify_user_media_is_audio(req)
    except Exception as exc:  # noqa: BLE001 —— 分类失败绝不放行
        _deny_req(req)
        _LOGGER.warning("媒体权限分类失败 → fail-closed 拒绝：%r", exc)
        return
    if not audio_only:
        _deny_req(req)
        _LOGGER.info("媒体权限拒绝：非“仅音频”（视频/投屏/混合/未确认音频）")
        return
    if not _MIC_CONSENT["enabled"]:
        _deny_req(req)
        _LOGGER.info("仅音频权限请求拒绝：本会话尚未启用麦克风（启动确认未选“启用”）")
        return
    # 会话已确认：在回调内同步 allow（WebKitGTK 需尽快应答，不能等待新的对话框）
    _allow_req(req)
    _LOGGER.info("媒体权限：会话已启用麦克风，同步授权仅音频请求")


_BOUND_VIEWS: set = set()
_MAX_ATTACH_TRIES = 30


def _permission_attach_tick(window, state: dict) -> bool:
    """单次绑定尝试：找到并绑定 WebView；返回 True 表示需继续轮询（GLib timeout 保持）。"""
    native = getattr(window, "native", None) or None
    view = _find_webkit2_view(native)
    if view is None:
        state["tries"] += 1
        if state["tries"] < _MAX_ATTACH_TRIES:
            _LOGGER.debug("等待 WebKit2.WebView 就绪…（第 %d 次）", state["tries"])
            return True
        _LOGGER.warning("无法在 %d 次内定位 WebKit2.WebView：麦克风权限处理未启用", state["tries"])
        return False
    if id(view) in _BOUND_VIEWS:
        return False  # 已绑定：避免重复连接 / 失效引用
    try:
        view.connect("permission-request", _on_permission_request)
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("挂载 permission-request 失败：%r", exc)
        return False
    _BOUND_VIEWS.add(id(view))
    _LOGGER.info("kiosk 已接管 WebKitGTK 权限请求（仅“纯音频”弹窗确认，其它一律拒绝）")
    return False


def _install_media_permission(window) -> None:
    """壳启动后挂载权限处理器：GTK 主线程 + 轮询等待 create_window 建好 WebView。"""
    try:
        from gi.repository import GLib
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("kiosk 无法加载 GLib：麦克风权限处理未启用: %s", exc)
        return
    state = {"tries": 0}
    GLib.timeout_add(200, lambda: _permission_attach_tick(window, state))


def _watchdog_worker(port: int, svc: dict) -> None:
    """看护自己拉起的 webui：端口失联且进程已退出 → 自动重启（防崩溃死屏）。

    仅 auto-spawn 模式启用（attach 时不重启外部服务）。崩溃循环保护：
    60s 内同一端口重启 ≥3 次即停机告警，避免拉起即崩的死循环。
    """
    recent: list[float] = []

    def crash_loop() -> bool:
        cutoff = time.monotonic() - 60
        recent[:] = [t for t in recent if t > cutoff]
        return len(recent) >= 3

    while True:
        time.sleep(10)
        if svc.get("stop"):
            return
        if port_listening(port):
            continue
        proc = svc.get("proc")
        if proc is not None and proc.poll() is None:
            continue  # 进程还活着，只是端口暂不可达（可能在重启中）——轮询等它
        if crash_loop():
            _LOGGER.error(
                "看门狗：60s 内已在端口 %s 重启 %d 次，判定崩溃循环，停止自动重启（人工介入）",
                port, len(recent),
            )
            return
        _LOGGER.warning("看门狗：端口 %s 失联且进程已退出，自动重启 webui…", port)
        svc["proc"] = spawn_server(port)
        recent.append(time.monotonic())
        time.sleep(5)  # 避免端口未就绪时反复触发


def _screenshot_worker(window, api: _Api, path: str, timeout: float = 45.0) -> None:
    if shutil.which("scrot") is None:
        _LOGGER.warning("未找到 scrot，跳过截图（但 kiosk 正常运行）")
        api.quit()
        return
    current_url = ""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            current_url = window.get_current_url() or ""
        except Exception:  # noqa: BLE001
            current_url = ""
        pathpart = urllib.parse.urlparse(current_url).path
        if pathpart in ("/", "/index.html"):
            break
        time.sleep(1.0)
    if urllib.parse.urlparse(current_url).path not in ("/", "/index.html"):
        _LOGGER.warning("等待进入主页超时（%.0fs），当前 url=%s，仍将截图排查", timeout, current_url)
    time.sleep(6)  # 等 MJPEG 首帧 / echarts / DataV 渲染
    _LOGGER.info("整屏截图 -> %s", path)
    try:
        subprocess.run(["scrot", str(path)], check=False, timeout=30)
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("scrot 截图失败：%s", exc)
    else:
        _LOGGER.info("截图已保存：%s", path)
    api.quit()  # 截图验证模式：完成后退出


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DRRM webui 大屏桌面壳（WebKitGTK 内核）")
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
    parser.add_argument("--screenshot", default=None, metavar="PNG", help="自动登录后整屏截图并退出（验证用）")
    parser.add_argument(
        "--landing",
        default="/",
        metavar="PATH",
        help="自动登录后跳转路径（默认 /；feidu 大屏示例 --landing /screen-v2/）",
    )
    parser.add_argument(
        "--no-watchdog",
        action="store_true",
        help="关闭看门狗（自己拉起的 webui 崩溃时自动重启；默认 auto-spawn 模式开启）",
    )
    parser.add_argument("--debug", action="store_true", help="DEBUG 日志")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    # ---- 服务就绪检查 / 自动拉起 ----
    already = port_listening(args.port)
    svc: dict = {"proc": None, "stop": False}  # 本次进程管理（含看门狗重启后的新进程）
    if not already:
        if args.attach:
            _LOGGER.error("--attach 指定但端口 %s 未监听：请先启动 webui（start_webui.sh）", args.port)
            return 2
        svc["proc"] = spawn_server(args.port)
        if not wait_ready(args.port, timeout=120):
            _LOGGER.error("等待 webui 就绪超时（120s），排查：tail /tmp/webui_desktop_server.log")
            return 3
        _LOGGER.info("webui 已就绪（端口 %s）", args.port)
    else:
        _LOGGER.info("检测到端口 %s 已有 webui 在运行，直接连接", args.port)

    password = resolve_password(args.password)

    # ---- 桌面壳 ----
    import webview  # 仅 kiosk 进程内加载（避免拖 PyQt）

    api = _Api()
    full = not args.windowed
    window = webview.create_window(
        "DRRM 大屏终端",
        url=f"http://127.0.0.1:{args.port}/login.html",
        js_api=api,
        fullscreen=full,
        frameless=full,
        width=args.width,
        height=args.height,
        min_size=(800, 480),
        background_color="#0a0e1e",
        on_top=False,
        confirm_close=False,
        text_select=False,
    )
    if window is None:
        _LOGGER.error("pywebview 创建窗口失败（GTK/WebKitGTK 缺依赖？）")
        return 1
    api.attach(window)

    def boot() -> None:
        _install_media_permission(window)  # 主线程空闲时挂载 WebKitGTK 媒体权限处理器
        _ask_enable_mic_once()             # 启动一次性确认：会话内“仅音频”授权标记
        threading.Thread(
            target=_auto_login_worker, args=(window, password, args.landing), daemon=True
        ).start()
        threading.Thread(target=_keys_worker, args=(window,), daemon=True).start()
        if args.screenshot:
            threading.Thread(
                target=_screenshot_worker, args=(window, api, args.screenshot), daemon=True
            ).start()
        if not args.attach and not args.no_watchdog:
            threading.Thread(target=_watchdog_worker, args=(args.port, svc), daemon=True).start()
            _LOGGER.info(
                "看门狗已启用：自己拉起的 webui 崩溃会自动重启（--no-watchdog 可关）"
            )

    webview.start(func=boot, debug=args.debug)

    svc["stop"] = True  # 通知看门狗随壳退出
    if args.stop_server_on_quit and svc["proc"] is not None:
        _LOGGER.warning("按 --stop-server-on-quit SIGTERM 本次拉起的 webui（相机若挂起需 kill -9）")
        try:
            svc["proc"].terminate()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("终止 webui 失败：%s", exc)
    _LOGGER.info(
        "桌面壳退出（webui 服务%s）",
        "已停止" if (args.stop_server_on_quit and svc["proc"] is not None) else "保持运行",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())