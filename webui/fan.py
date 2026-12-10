"""GPIO fan control for the L298N-driven DC fan.

The fan is wired through an L298N motor driver:

- Raspberry Pi GPIO (BCM, default 27) -> L298N IN1
- Raspberry Pi GND                    -> L298N IN2
- Raspberry Pi GND                    -> L298N power GND (common ground)
- ENA jumper kept in place (driver 5V logic enables the channel)
- Battery pack -> L298N +12V / GND only; never to the Pi GPIO header

The module is import-safe on machines without GPIO hardware (for example
the ECS cloud host or a Windows development laptop): GPIO initialization is
lazy and every hardware failure degrades to ``available=False`` instead of
raising into the webui process.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Dict, Optional


class FanController:
    """Process-wide singleton wrapping one GPIO output pin."""

    RETRY_SECONDS = 5.0

    def __init__(self, pin: Optional[int] = None) -> None:
        if pin is None:
            try:
                pin = int(os.environ.get("FAN_GPIO_PIN", "27"))
            except (TypeError, ValueError):
                pin = 27
        self.pin = pin
        self._lock = threading.RLock()
        self._device = None
        self._on = False
        self.available = False
        self.error: Optional[str] = None
        self._last_attempt = 0.0
        self._initialize()

    def _initialize(self) -> None:
        self._last_attempt = time.monotonic()
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None
        try:
            from gpiozero import DigitalOutputDevice
        except Exception as exc:  # ImportError or backend missing
            self.available = False
            self.error = "gpiozero unavailable: %s: %s" % (type(exc).__name__, exc)
            return
        try:
            self._device = DigitalOutputDevice(
                self.pin, initial_value=False, active_high=True
            )
            self._on = False
            self.available = True
            self.error = None
        except Exception as exc:  # not a Pi, permission denied, pin busy, ...
            self.available = False
            self._device = None
            self.error = "GPIO init failed: %s: %s" % (type(exc).__name__, exc)

    def _ensure_available(self) -> None:
        """Retry a failed GPIO claim (e.g. transient 'GPIO busy') on later calls."""
        if self.available:
            return
        if "gpiozero unavailable" in (self.error or ""):
            return
        if time.monotonic() - self._last_attempt < self.RETRY_SECONDS:
            return
        self._initialize()

    def set_on(self, on: bool) -> Dict[str, Any]:
        with self._lock:
            self._ensure_available()
            if not self.available or self._device is None:
                return self._status_payload()
            try:
                if on:
                    self._device.on()
                else:
                    self._device.off()
                self._on = bool(on)
                self.error = None
            except Exception as exc:
                self.available = False
                self.error = "GPIO write failed: %s: %s" % (type(exc).__name__, exc)
                try:
                    self._device.close()
                except Exception:
                    pass
                self._device = None
            return self._status_payload()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            self._ensure_available()
            return self._status_payload()

    def _status_payload(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "available": self.available,
            "on": self._on,
            "pin": self.pin,
            "error": self.error,
        }


_controller: Optional[FanController] = None
_controller_lock = threading.Lock()


def get_fan_controller() -> FanController:
    """Return the process-wide fan controller, creating it on first use."""

    global _controller
    with _controller_lock:
        if _controller is None:
            _controller = FanController()
        return _controller
