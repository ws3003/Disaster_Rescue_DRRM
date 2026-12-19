#!/usr/bin/env bash
# Manually started Pi -> ECS reverse tunnel with reconnect loop.
# This does not install a systemd unit or start at boot.
set -u

KEY="$HOME/.ssh/drrm_tunnel_ed25519"
ECS_HOST="${DRRM_ECS_HOST:-root@47.103.48.92}"
REMOTE_PORT="${DRRM_TUNNEL_PORT:-19090}"
PI_WEBUI_PORT="${DRRM_PI_WEBUI_PORT:-8081}"

while true; do
  echo "[$(date -Is)] connecting reverse tunnel 127.0.0.1:${REMOTE_PORT} -> 127.0.0.1:${PI_WEBUI_PORT}" >&2
  ssh -N -T \
    -i "$KEY" \
    -o IdentitiesOnly=yes \
    -o BatchMode=yes \
    -o ExitOnForwardFailure=yes \
    -o ServerAliveInterval=30 \
    -o ServerAliveCountMax=3 \
    -o StrictHostKeyChecking=accept-new \
    -R "127.0.0.1:${REMOTE_PORT}:127.0.0.1:${PI_WEBUI_PORT}" \
    "$ECS_HOST"
  echo "[$(date -Is)] tunnel exited; reconnecting in 5 seconds" >&2
  sleep 5
done
