#!/usr/bin/env bash
# start_desktop.sh —— 启动 DRRM webui 的桌面壳（大屏一体机窗口）。
#
#   桌面壳逻辑在 webui/kiosk.py（WebKitGTK 内核）。
#   注意：PyQt5 的 QtWebEngine 在本机 Bookworm/arm64 渲染子进程必崩，
#         webui/desktop.py 仅作记录，实际入口是本脚本调度的 kiosk。
#   参数原样透传（详见 `venv/bin/python -m webui.kiosk --help`）。
#
# 用法：
#   bash start_desktop.sh                   # 全屏 + 自动拉起 webui + 自动登录
#   bash start_desktop.sh --windowed        # 窗口化
#   bash start_desktop.sh --attach          # 只连已运行服务
#   bash start_desktop.sh --screenshot /tmp/s.png   # 自动登录后整屏截图退出（验证用）
#
# 注意：桌面显示需要 LXDE/X11 桌面；SSH 等无 DISPLAY 的环境要提前
#   export DISPLAY=:0

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO" || { echo "无法进入项目目录 $REPO" >&2; exit 1; }

exec venv/bin/python -m webui.kiosk "$@"