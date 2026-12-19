"""OneNET product-property poller for the cloud database.

The poller uses the product AccessKey from the legacy OneNET secure-auth
scheme (version 2018-10-31, resource products/{product_id}, HMAC-SHA1).
It keeps the Java Pulsar consumer untouched.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import math
import os
import sys
import threading
import time
from dataclasses import replace
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for path in (REPO_ROOT, SRC_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from src.database.db import Database
from src.sensor.alarm import ALERT_TYPE, HighTempAlarm, STATE_ACTIVE
from src.sensor.config import load_sensor_config


class _CloudHighTempAlarm(HighTempAlarm):
    """Reuse the E7 state machine, but write the alert without a C4 outbox row."""

    def __init__(self, cfg, db) -> None:
        super().__init__(cfg, db)
        active = self.db.query_sensor_alerts(status="active", type=ALERT_TYPE, limit=1)
        if active:
            self.state = STATE_ACTIVE
            self.active_id = active[0].get("alert_id")
            self.active_level = 1

    def _create_alert(self, temp: float, captured_at: str, threshold: float) -> str:
        occurred_at = datetime.now().astimezone().isoformat()
        return self.db.save_sensor_alert(
            type=ALERT_TYPE,
            temperature=float(temp),
            threshold=float(threshold),
            device_captured_at=captured_at,
            occurred_at=occurred_at,
        )

_LOG = logging.getLogger("cloud.ingest")


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _float_or_none(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _iso_from_ms(value: Any) -> Optional[str]:
    try:
        ms = int(value)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ms / 1000.0).astimezone().isoformat(timespec="seconds")


def _ms_from_iso(value: str) -> int:
    return int(datetime.fromisoformat(value).timestamp() * 1000)


class OneNetIngestor:
    def __init__(self) -> None:
        self.product_id = _env("ONENET_PRODUCT_ID")
        self.device_name = _env("ONENET_DEVICE_NAME")
        self.access_key = _env("ONENET_PRODUCT_ACCESS_KEY")
        self.sensor_id = _env("ONENET_SENSOR_ID", "ds18b20-01")
        self.api_base = _env("ONENET_API_BASE", "https://iot-api.heclouds.com").rstrip("/")
        self.poll_seconds = float(_env("ONENET_POLL_SECONDS", "10") or "10")
        self.offline_seconds = float(_env("ONENET_OFFLINE_SECONDS", "60") or "60")
        self.history_hours = float(_env("ONENET_HISTORY_HOURS", "48") or "48")
        self.db_path = _env("DRRM_DB", str(REPO_ROOT / "data" / "drrm.db"))

        self.enabled = bool(self.product_id and self.device_name and self.access_key)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._db = Database(db_path=self.db_path) if self.enabled else None

        self._last_error: Optional[str] = None
        self._last_poll: Optional[str] = None
        self._last_temp: Optional[float] = None
        self._last_ts: Optional[str] = None
        self._last_online: Optional[bool] = None
        self._inserted = 0
        self._backfilled = False
        self._alerts_created = 0
        self._alerts_upgraded = 0
        self._alerts_resolved = 0
        self._last_alert_event: Optional[Dict[str, Any]] = None
        self._lock = threading.Lock()

        self._alarm: Optional[HighTempAlarm] = None
        if self._db is not None:
            try:
                cfg = load_sensor_config(REPO_ROOT / "config" / "edge.yaml")
                threshold = os.environ.get("ONENET_ALARM_THRESHOLD")
                level2 = os.environ.get("ONENET_ALARM_LEVEL2")
                if threshold:
                    cfg = replace(cfg, temperature_threshold=float(threshold))
                if level2:
                    cfg = replace(cfg, level2_threshold=float(level2))
                self._alarm = _CloudHighTempAlarm(cfg, self._db)
            except Exception as exc:
                self._last_error = "alarm init: %s: %s" % (type(exc).__name__, exc)
                _LOG.warning("High temperature alarm init failed: %s", self._last_error)

    # ------------------------------------------------------------------
    # OneNET request and signature
    # ------------------------------------------------------------------
    def _key_bytes(self) -> bytes:
        try:
            return base64.b64decode(self.access_key, validate=True)
        except Exception:
            return self.access_key.encode("utf-8")

    def _authorization(self) -> str:
        et = int(time.time()) + 3600
        resource = "products/%s" % self.product_id
        source = "%d\nsha1\n%s\n2018-10-31" % (et, resource)
        key = self._key_bytes()
        signature = base64.b64encode(
            hmac.new(key, source.encode("utf-8"), hashlib.sha1).digest()
        ).decode("ascii")
        return "version=2018-10-31&res=%s&et=%d&method=sha1&sign=%s" % (
            urllib.parse.quote(resource, safe=""),
            et,
            urllib.parse.quote(signature, safe=""),
        )

    def _get_json(self, path: str, params: Dict[str, Any]) -> Dict[str, Any]:
        query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        url = "%s%s?%s" % (self.api_base, path, query)
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": self._authorization(),
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=12) as response:
            body = response.read().decode("utf-8", "replace")
        data = json.loads(body)
        if data.get("code") != 0:
            raise RuntimeError("OneNET error: code=%s msg=%s" % (data.get("code"), data.get("msg")))
        return data

    def _latest(self) -> Optional[Dict[str, Any]]:
        data = self._get_json(
            "/thingmodel/query-device-property",
            {"product_id": self.product_id, "device_name": self.device_name},
        )
        items = data.get("data") or []
        if not isinstance(items, list):
            return None
        for item in items:
            if not isinstance(item, dict) or item.get("identifier") != "temp_value":
                continue
            if "value" not in item or "time" not in item:
                continue
            return item
        return None

    def _history(self) -> List[Dict[str, Any]]:
        end_ms = int(time.time() * 1000)
        start_ms = end_ms - int(self.history_hours * 3600 * 1000)
        data = self._get_json(
            "/thingmodel/query-device-property-history",
            {
                "product_id": self.product_id,
                "device_name": self.device_name,
                "identifier": "temp_value",
                "start_time": start_ms,
                "end_time": end_ms,
                "limit": 100,
                "sort": 1,
            },
        )
        body = data.get("data")
        if isinstance(body, dict):
            items = body.get("list") or []
        else:
            items = body or []
        return [item for item in items if isinstance(item, dict) and "value" in item and "time" in item]

    # ------------------------------------------------------------------
    # Database writes
    # ------------------------------------------------------------------
    def _exists(self, captured_at: str) -> bool:
        if self._db is None:
            return False
        rows = self._db.query_readings(
            sensor_id=self.sensor_id,
            start_device_captured_at=captured_at,
            end_device_captured_at=captured_at,
            limit=5,
            offset=0,
        )
        return any(str(row.get("device_captured_at")) == captured_at for row in rows)

    def _store(self, item: Dict[str, Any]) -> bool:
        if self._db is None:
            return False
        captured_at = _iso_from_ms(item.get("time"))
        temperature = _float_or_none(item.get("value"))
        if captured_at is None or temperature is None:
            return False
        if self._exists(captured_at):
            return False
        self._db.save_reading(
            sensor_id=self.sensor_id,
            temperature=temperature,
            humidity=None,
            device_captured_at=captured_at,
            edge_received_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        )
        with self._lock:
            self._inserted += 1
        self._advance_alarm(temperature, captured_at)
        return True

    def _advance_alarm(self, temperature: float, captured_at: str) -> None:
        if self._alarm is None:
            return
        try:
            event = self._alarm.process(temperature, None, captured_at)
        except Exception as exc:
            self._last_error = "alarm: %s: %s" % (type(exc).__name__, exc)
            _LOG.warning("High temperature alarm process failed: %s", self._last_error)
            return
        if not event:
            return
        event_type = event.get("type")
        with self._lock:
            if event_type == "alert_created":
                self._alerts_created += 1
            elif event_type == "alert_upgraded":
                self._alerts_upgraded += 1
            elif event_type == "alert_resolved":
                self._alerts_resolved += 1
            self._last_alert_event = {
                key: event.get(key)
                for key in ("type", "alert_id", "level", "temperature",
                            "threshold", "occurred_at", "device_captured_at")
            }
        _LOG.info("High temperature alarm event: %s", self._last_alert_event)

    def _update_status(self, item: Dict[str, Any]) -> None:
        if self._db is None:
            return
        captured_at = _iso_from_ms(item.get("time"))
        temperature = _float_or_none(item.get("value"))
        if captured_at is None or temperature is None:
            return
        try:
            age = time.time() - datetime.fromisoformat(captured_at).timestamp()
        except ValueError:
            return
        online = age <= self.offline_seconds
        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        if online != self._last_online:
            if online:
                self._db.save_sensor_status(sensor_id=self.sensor_id, status="online", updated_at=now_iso)
            else:
                self._db.save_sensor_status(
                    sensor_id=self.sensor_id,
                    status="offline",
                    fault_type="no_data",
                    last_error="no recent OneNET reading",
                    updated_at=now_iso,
                )
            self._last_online = online
        with self._lock:
            self._last_temp = temperature
            self._last_ts = captured_at

    # ------------------------------------------------------------------
    # Poll lifecycle
    # ------------------------------------------------------------------
    def backfill(self) -> None:
        if not self.enabled:
            return
        try:
            for item in self._history():
                self._store(item)
            with self._lock:
                self._backfilled = True
            _LOG.info("OneNET history backfill complete: inserted=%d", self._inserted)
        except Exception as exc:
            self._last_error = "%s: %s" % (type(exc).__name__, exc)
            _LOG.warning("OneNET history backfill failed: %s", self._last_error)

    def poll_once(self) -> None:
        if not self.enabled:
            return
        try:
            item = self._latest()
            if item is not None:
                self._store(item)
                self._update_status(item)
            self._last_error = None
            self._last_poll = datetime.now().astimezone().isoformat(timespec="seconds")
        except Exception as exc:
            self._last_error = "%s: %s" % (type(exc).__name__, exc)
            _LOG.warning("OneNET poll failed: %s", self._last_error)

    def _run(self) -> None:
        self.backfill()
        while not self._stop.is_set():
            self.poll_once()
            self._stop.wait(max(1.0, self.poll_seconds))

    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="onenet-ingest", daemon=True)
        self._thread.start()
        _LOG.info("OneNET ingestor started: product=%s device=%s interval=%ss",
                  self.product_id, self.device_name, self.poll_seconds)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "product_id": self.product_id or None,
            "device_name": self.device_name or None,
            "sensor_id": self.sensor_id,
            "last_poll": self._last_poll,
            "last_temp": self._last_temp,
            "last_ts": self._last_ts,
            "online": self._last_online,
            "inserted": self._inserted,
            "backfilled": self._backfilled,
            "alerts_created": self._alerts_created,
            "alerts_upgraded": self._alerts_upgraded,
            "alerts_resolved": self._alerts_resolved,
            "last_alert_event": self._last_alert_event,
            "last_error": self._last_error,
        }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from cloud.env import load_env_file

    load_env_file()
    ingestor = OneNetIngestor()
    ingestor.backfill()
    ingestor.poll_once()
    print(json.dumps(ingestor.status(), ensure_ascii=False, indent=2))
