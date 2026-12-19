"""Non-blocking fan status cache and control proxy for the cloud app.

Cloudflare quick tunnels can stall while the cloud app waits on the Pi through
the reverse SSH tunnel.  Fan status is therefore served from a small in-memory
cache refreshed in the background; POST updates the cache immediately and
performs the Pi request in a worker thread.  The UI polls and reconciles.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Dict, Optional


class FanProxy:
    def __init__(self, camera: Any, interval: float = 5.0) -> None:
        self._camera = camera
        self._interval = max(1.0, float(interval))
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state: Dict[str, Any] = {
            "ok": True,
            "available": False,
            "on": False,
            "pin": 27,
            "error": "starting",
        }

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="fan-proxy", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            self._refresh()
            self._stop.wait(self._interval)

    def _normalize(self, payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return {
                "ok": False,
                "available": False,
                "on": False,
                "pin": 27,
                "pending": False,
                "error": getattr(self._camera, "last_error", None) or "Pi fan service is unavailable",
            }
        return {
            "ok": bool(payload.get("ok", True)),
            "available": bool(payload.get("available", False)),
            "on": bool(payload.get("on", False)),
            "pin": payload.get("pin", 27),
            "pending": False,
            "error": payload.get("error"),
        }

    def _refresh(self) -> None:
        payload = self._camera.get_json("/api/fan")
        state = self._normalize(payload)
        with self._lock:
            # Keep an optimistic pending state until its worker completes.
            if self._state.get("pending"):
                return
            self._state = state

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def set_on(self, on: bool) -> Dict[str, Any]:
        target = bool(on)
        with self._lock:
            self._state = {
                "ok": True,
                "available": True,
                "on": target,
                "pin": self._state.get("pin", 27),
                "pending": True,
                "error": None,
            }

        def worker() -> None:
            body = json.dumps({"on": target}).encode("utf-8")
            payload = self._camera.post_json("/api/fan", body, "application/json")
            with self._lock:
                if payload is not None:
                    self._state = self._normalize(payload)
                else:
                    self._state = {
                        "ok": False,
                        "available": False,
                        "on": False,
                        "pin": 27,
                        "pending": False,
                        "error": getattr(self._camera, "last_error", None) or "Pi fan service is unavailable",
                    }

        threading.Thread(target=worker, name="fan-set", daemon=True).start()
        return self.status()
