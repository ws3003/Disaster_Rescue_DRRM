#!/usr/bin/env bash
# build_screen.sh —— 构建新大屏(screen/)静态产物 → screen/dist
#
# 用法：
#   bash scripts/build_screen.sh                # 首次：npm install + nuxt generate（较慢）
#   bash scripts/build_screen.sh --skip-install # 已安装依赖时只重新 generate
#
# 产物被现有 WebUI 挂载在 /screen-v2/；构建后需重启 webui（start_webui.sh）。
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO/screen"

if [ "${1:-}" != "--skip-install" ]; then
  echo "[build_screen] npm install（首次较慢，约 3~6 分钟）..."
  npm install --no-audit --no-fund
else
  echo "[build_screen] 跳过 npm install"
fi

echo "[build_screen] nuxt generate ..."
npm run generate

echo "[build_screen] 完成 → $(pwd)/.output/public"
echo "[build_screen] 重启 webui 后访问：http://<Pi-IP>:8081/screen-v2/"