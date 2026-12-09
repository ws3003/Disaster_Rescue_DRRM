#!/usr/bin/env bash
set -e
cd /home/pi/Disaster_Rescue_DRRM_V4.4_B
set -a
. /home/pi/.config/disaster-rescue/edge.env
set +a
exec ./venv/bin/python -B /home/pi/onenet_publish_loop.py
