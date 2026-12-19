# DRRM Cloud Service (P1 + P2)

Camera-free FastAPI process that serves the existing WebUI pages, reuses the
existing read-only `/api` routers, and polls OneNET product properties into
the shared SQLite database.

## Run locally

```bash
venv/Scripts/python.exe -m uvicorn cloud.app:app --host 127.0.0.1 --port 8090
```

Environment variables:

```text
WEBUI_PASSWORD               login password
DRRM_DB                      SQLite path (default: data/drrm.db)
ONENET_PRODUCT_ID            product id
ONENET_DEVICE_NAME           device name
ONENET_PRODUCT_ACCESS_KEY    product AccessKey (not the project KEY)
ONENET_API_BASE              default: https://iot-api.heclouds.com
ONENET_SENSOR_ID             default: ds18b20-01
ONENET_POLL_SECONDS          default: 10
ONENET_OFFLINE_SECONDS       default: 60
ONENET_HISTORY_HOURS         default: 48
```

The process loads `/etc/drrm-cloud.env` by default. Set `CLOUD_ENV_FILE` to
use a different file.

## P1 camera proxy

- The Pi runs its existing webui camera/perception service on port 8081.
- A temporary reverse SSH tunnel exposes the Pi to ECS on 127.0.0.1:19090.
- The cloud app proxies `/api/observe` and `/stream.mjpg` from the Pi.

Environment:

```text
PI_WEBUI_BASE=http://127.0.0.1:19090
PI_WEBUI_PASSWORD=<pi webui password>
```

## Fan control proxy

The Pi webui owns the physical GPIO pin (`webui/fan.py`, default BCM27,
override with `FAN_GPIO_PIN`) and exposes:

- `GET /api/fan` -> `{ok, available, on, pin, error}`
- `POST /api/fan` with body `{"on": true|false}`

The cloud app proxies both routes to the Pi through the same authenticated
`PiCameraProxy` session. When the Pi tunnel is down, the cloud returns HTTP
503 with `available=false`; the env page toggle shows `Unavailable` instead
of failing. The fan always powers up in the OFF state after a webui restart.

## P3 behavior

- Reuses `src/sensor/alarm.py:HighTempAlarm` state machine.
- Uses `config/edge.yaml` thresholds and confirmation counts.
- Writes `sensor_alerts` directly, without adding C4 outbox rows.
- Exposes alert counters and the last alert event in `/api/health`.

## P2 behavior

- On startup, backfill the last `ONENET_HISTORY_HOURS` of `temp_value`.
- Poll `query-device-property` every `ONENET_POLL_SECONDS`.
- Store values through `Database.save_reading` with the OneNET timestamp.
- Skip duplicate `(sensor_id, device_captured_at)` rows.
- Update `sensor_status` to online/offline based on `ONENET_OFFLINE_SECONDS`.
- The Java Pulsar consumer is not modified.

## Cloud behavior

- Existing static pages: `/`, `/env`, `/alerts`, `/media`, `/ai`, `/voice`, `/system`, `/screen`
- Existing read-only APIs: `/api/readings`, `/api/alerts`, `/api/media`, `/api/system`, etc.
- `/api/observe` returns an explicit offline placeholder.
- `/stream.mjpg` returns HTTP 503; a Pi-to-cloud stream is not part of P1/P2.
- `/screen-v2/` serves the built Nuxt artifacts when `screen/.output/public` exists;
  otherwise it redirects to `/env`.

## P1 + P2 acceptance

1. `GET /api/health` returns `status=ok`, `mode=cloud`, and an `ingest` block.
2. Login with `WEBUI_PASSWORD` succeeds.
3. `/env` opens with no camera/model and no HTTP 500.
4. `GET /api/readings`, `/api/alerts`, `/api/system` return HTTP 200.
5. A real OneNET run inserts readings and marks the sensor online/offline.
6. A second run inserts zero rows for the same timestamps.
7. Three consecutive readings above the level-1 threshold create one active `sensor_hightemp` alert.
8. The created alert is visible through `/api/alerts?category=sensor_environment`.
