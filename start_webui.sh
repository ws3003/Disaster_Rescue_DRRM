#!/usr/bin/env bash
# start_webui.sh —— 一键启动 DRRM WebUI（D1 单进程：相机 + 感知 + FastAPI + MJPEG + E7 + Agent）
#
# 用法：
#   bash start_webui.sh                # 前台运行，Ctrl+C 停止
#   bash start_webui.sh --dry-run      # 只打印解析后的环境与将执行的命令，不真正启动
#
# 密钥优先级：项目外 env 文件 > 环境变量 > 内置缺省/从 ~/.bashrc 提取（不硬编码进仓库）
#   项目外 env 文件：~/.config/disaster-rescue/webui.env（chmod 600）可写：
#     WEBUI_PASSWORD=123456
#     X4_API_TOKEN=...
#     WEBUI_STORAGE_BASE_URL=http://192.168.0.2:8081   # 可选；缺省自动解析本机 IP
#     X4_LOG_INTERVAL=120
#   VLM_API_KEY / LLM_API_KEY 未提供时自动从 ~/.bashrc:129/130 提取。
#
# 环境变量均可单独 export 覆盖；VLM/LLM 未提供时自动从 ~/.bashrc:129/130 提取。

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO" || { echo "无法进入项目目录 $REPO" >&2; exit 1; }

DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

# ---- 1) 项目外 env 文件（若存在则加载；缺失用环境变量/缺省）----
ENV_FILE="$HOME/.config/disaster-rescue/webui.env"
if [ -f "$ENV_FILE" ]; then
  set -a; # shellcheck disable=SC1090
  . "$ENV_FILE"; set +a
  echo "[env] 已加载 $ENV_FILE"
else
  echo "[env] 未找到 $ENV_FILE（使用环境变量/内置缺省）"
fi

# ---- 2) 登录密码（弱口令缺省会提示；不设则每次随机并只在日志里）- 缺省 123456 ----
export WEBUI_PASSWORD="${WEBUI_PASSWORD:-123456}"

# ---- 2.5) 钉钉告警 webhook：env 已给则用；否则从 edge.env 提取（webui.env 不含）----
if [ -z "${DINGTALK_WEBHOOK:-}" ]; then
  DINGTALK_EDGE="$(sed -n 's/^DINGTALK_WEBHOOK=\(.*\)$/\1/p' \
    "$HOME/.config/disaster-rescue/edge.env" 2>/dev/null | head -1)"
  [ -n "$DINGTALK_EDGE" ] && export DINGTALK_WEBHOOK="$DINGTALK_EDGE"
fi
if [ -n "${DINGTALK_WEBHOOK:-}" ]; then
  echo "[dingtalk] DINGTALK_WEBHOOK 已就绪 —— 新高危告警将推送钉钉群（可在 webui 告警中心看送达回执）"
else
  echo "[!dingtalk] 未配置 DINGTALK_WEBHOOK —— 高危告警不推送钉钉，告警中心送达列留空"
fi

# ---- 3) VLM/LLM key：env 已给则用；否则从 ~/.bashrc 提取 ----
VLM_BASHRC="$(sed -n 's/^export VLM_API_KEY="\(.*\)"$/\1/p' "$HOME/.bashrc" 2>/dev/null)"
LLM_BASHRC="$(sed -n 's/^export LLM_API_KEY="\(.*\)"$/\1/p' "$HOME/.bashrc" 2>/dev/null)"
export VLM_API_KEY="${VLM_API_KEY:-$VLM_BASHRC}"
export LLM_API_KEY="${LLM_API_KEY:-${VLM_API_KEY:-$LLM_BASHRC}}"
if [ -n "${VLM_API_KEY:-}" ]; then
  echo "[vlm] VLM_API_KEY 已就绪（长度 ${#VLM_API_KEY}）"
else
  echo "[!vlm] 未配置 VLM_API_KEY —— 自动分析会失败，但实时画面/本地检测正常"
fi

# ---- 4) X4 云端 token（可选；缺失只影响云端推理，画面与本地检测照常）----
export X4_API_TOKEN="${X4_API_TOKEN:-}"
if [ -n "${X4_API_TOKEN:-}" ]; then
  echo "[x4] X4_API_TOKEN 已配置（长度 ${#X4_API_TOKEN}）—— 云端推理可用"
else
  echo "[!x4] 未配置 X4_API_TOKEN —— 不请求云端推理（自动转本地兜底）"
fi

# ---- 5) STORAGE_BASE_URL（snapshot 直链前缀）----
# 用专用覆盖键 WEBUI_STORAGE_BASE_URL（env 文件/环境变量）或本机 IP 解析；
# 忽略环境里可能残留的 STORAGE_BASE_URL（旧热点 IP 会带坏 snapshot 直链）。
PI_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
export STORAGE_BASE_URL="${WEBUI_STORAGE_BASE_URL:-http://${PI_IP}:8081}"

# ---- 6) X4 日志节流（秒/条；可选，默认 120）----
export X4_LOG_INTERVAL="${X4_LOG_INTERVAL:-120}"

# ---- 7) 语音 TTS/ASR：与 VLM 共用同一把 DashScope key；TTS 默认百炼 live，模型换代 qwen3-tts-flash ----
# 启动即固化，无需再手动 export TTS_MODEL/TTS_API_KEY（2026-11-28 修复）
export TTS_MODEL="${TTS_MODEL:-qwen3-tts-flash}"
export TTS_PROVIDER="${TTS_PROVIDER:-live}"
export VOICE_TTS_PROVIDER="${VOICE_TTS_PROVIDER:-live}"
export VOICE_ASR_PROVIDER="${VOICE_ASR_PROVIDER:-aliyun}"
export TTS_API_KEY="${TTS_API_KEY:-$VLM_API_KEY}"
export ASR_API_KEY="${ASR_API_KEY:-$VLM_API_KEY}"

URL="http://${PI_IP}:8081"
if [ -n "${X4_API_TOKEN:-}" ]; then CLOUD="on"; else CLOUD="off(本地兜底)"; fi
echo "== 将启动 DRRM WebUI：$URL  （登录密码：${WEBUI_PASSWORD}）"
echo "   感知 ~2.5fps | 云端:$CLOUD | X4日志节流 ${X4_LOG_INTERVAL}s/条"

if [ "$DRY" = 1 ]; then
  echo "== dry-run：仅打印，不启动 =="
  echo "  CWD: $REPO"
  echo "  ENV: WEBUI_PASSWORD=*** VLM_API_KEY=*** LLM_API_KEY=*** X4_API_TOKEN=*** STORAGE_BASE_URL=$STORAGE_BASE_URL X4_LOG_INTERVAL=$X4_LOG_INTERVAL"
  echo "  CMD: venv/bin/python -m webui.server --config config/edge.yaml --pipeline-config config/config.yaml --port 8081"
  exit 0
fi

# Refuse to start a second webui: two owners fight over the camera and GPIO.
if pgrep -f "venv/bin/python -m webui.server" >/dev/null 2>&1; then
  echo "[!] webui is already running; refusing to start a second instance." >&2
  echo "    Stop it first: pkill -9 -f 'venv/bin/python -m webui.server' && sleep 5" >&2
  exit 1
fi
if command -v ss >/dev/null 2>&1 && ss -lnt 2>/dev/null | grep -q ':8081'; then
  echo "[!] port 8081 is already in use; refusing to start." >&2
  exit 1
fi

exec venv/bin/python -m webui.server \
  --config config/edge.yaml \
  --pipeline-config config/config.yaml \
  --port 8081