"""webui/_shell_common.py — desktop.py 与 kiosk.py 共用的桌面壳工具（纯新增）。

不含任何渲染库导入，保证：
- kiosk(WebKitGTK) 进程不会因此把 PyQt/QtWebEngine 拖进内存；
- 服务拉起 / 密码解析 / 端口就绪检查逻辑只有一份。

对外提供：resolve_password / port_listening / wait_ready / spawn_server
"""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import time
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_LOGGER = logging.getLogger("webui.shell_common")

SERVER_LOG = Path("/tmp/webui_desktop_server.log")


def resolve_password(cli_password: str | None) -> str:
    """密码解析链与 start_webui.sh 对齐：--password > env WEBUI_PASSWORD
    > ~/.config/disaster-rescue/webui.env > 内置缺省 123456。"""
    if cli_password:
        return cli_password
    pwd = os.environ.get("WEBUI_PASSWORD", "").strip()
    if pwd:
        return pwd
    env_file = Path.home() / ".config/disaster-rescue/webui.env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("WEBUI_PASSWORD="):
                return line.split("=", 1)[1].strip().strip("\"'")
    return "123456"


def port_listening(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_ready(port: int, timeout: float = 120.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_listening(port):
            return True
        time.sleep(1.0)
    return False


def spawn_server(port: int) -> subprocess.Popen:
    """后台拉起 start_webui.sh（独立进程组），日志追加 SERVER_LOG。"""
    out = open(SERVER_LOG, "a", buffering=1, encoding="utf-8")
    env = os.environ.copy()
    env.setdefault("WEBUI_PASSWORD", resolve_password(None))
    _LOGGER.info("端口 %s 未监听，后台启动 %s（日志 %s）", port, _REPO / "start_webui.sh", SERVER_LOG)
    return subprocess.Popen(
        ["bash", str(_REPO / "start_webui.sh")],
        cwd=str(_REPO),
        env=env,
        stdout=out,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )