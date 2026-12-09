import os, sys, time
sys.path.insert(0, os.getcwd())
from src.sensor.config import load_sensor_config
from src.sensor.runner import build_sensor_reader
from src.onenet import OneNetMqttPublisher, load_onenet_config

cfg = load_sensor_config('config/edge.yaml')
publisher = OneNetMqttPublisher(load_onenet_config(os.environ['ONENET_CONFIG']))
publisher.start()
reader = build_sensor_reader(cfg)
print('uploader started: sensor=%s period=%ss' % (cfg.sensor_id, cfg.sample_period_seconds), flush=True)
while True:
    try:
        reading = reader.read()
        ok = publisher.publish_reading(
            sensor_id=cfg.sensor_id,
            temperature=reading.temperature_c,
            humidity=reading.humidity_pct,
            captured_at=reading.captured_at,
        )
        print('published temp=%s at=%s queued=%s' % (reading.temperature_c, reading.captured_at, ok), flush=True)
    except Exception as exc:
        print('upload error: %s: %s' % (type(exc).__name__, exc), flush=True)
    time.sleep(float(cfg.sample_period_seconds))
