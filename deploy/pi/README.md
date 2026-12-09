# Pi OneNET uploader

Lightweight scripts that run on the Raspberry Pi and publish DS18B20
temperature readings to OneNET over MQTT.

## Files

- `onenet_publish_loop.py`: reads the configured sensor and publishes one
  reading per sample period. Run it from the repository root so `src`
  imports resolve.
- `start_onenet_upload.sh`: loads
  `/home/pi/.config/disaster-rescue/edge.env` and starts the uploader with
  the Pi virtual environment.

## Environment

The real env file stays outside the repository and must not be committed.
See `deploy/systemd/edge.env.example` for the variable names.

## Run manually

```bash
cd /home/pi/Disaster_Rescue_DRRM_V4.4_B
bash /home/pi/start_onenet_upload.sh
```

Copy the two scripts to `/home/pi/` first. The shell script expects the
repository at `/home/pi/Disaster_Rescue_DRRM_V4.4_B`.
