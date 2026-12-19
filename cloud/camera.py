"""Proxy the Pi webui camera stream and observation JSON into the cloud app."""

from __future__ import annotations

import http.cookiejar
import json
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Iterator, Optional


class PiCameraProxy:
    def __init__(self) -> None:
        self.base = (os.environ.get("PI_WEBUI_BASE") or "http://127.0.0.1:19090").rstrip("/")
        self.password = (os.environ.get("PI_WEBUI_PASSWORD") or "").strip()
        self.enabled = bool(self.password)
        self._lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._opener: Optional[urllib.request.OpenerDirector] = None
        self.last_error: Optional[str] = None

    def _login(self) -> urllib.request.OpenerDirector:
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        payload = json.dumps({"password": self.password}).encode("utf-8")
        request = urllib.request.Request(
            self.base + "/api/login",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(request, timeout=10) as response:
            body = response.read().decode("utf-8", "replace")
        data = json.loads(body)
        if not data.get("ok"):
            raise RuntimeError("Pi webui login rejected")
        self._opener = opener
        return opener

    def _open(self) -> urllib.request.OpenerDirector:
        with self._lock:
            if self._opener is None:
                return self._login()
            return self._opener

    def _reset(self) -> None:
        with self._lock:
            self._opener = None

    def post_json(self, path: str, body: bytes, content_type: str) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None
        for _ in range(2):
            try:
                opener = self._open()
                request = urllib.request.Request(
                    self.base + path,
                    data=body,
                    headers={"Content-Type": content_type},
                    method="POST",
                )
                with self._request_lock:
                    with opener.open(request, timeout=60) as response:
                        payload = response.read().decode("utf-8", "replace")
                self.last_error = None
                return json.loads(payload)
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    self._reset()
                    continue
                self.last_error = "HTTP %s" % exc.code
                return None
            except Exception as exc:
                self.last_error = "%s: %s" % (type(exc).__name__, exc)
                return None
        return None

    def get_json(self, path: str) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None
        for _ in range(2):
            try:
                opener = self._open()
                with self._request_lock:
                    with opener.open(self.base + path, timeout=10) as response:
                        body = response.read().decode("utf-8", "replace")
                self.last_error = None
                return json.loads(body)
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    self._reset()
                    continue
                self.last_error = "HTTP %s" % exc.code
                return None
            except Exception as exc:
                self.last_error = "%s: %s" % (type(exc).__name__, exc)
                return None
        return None

    def get_bytes(self, path: str, timeout: float = 10.0) -> Optional[bytes]:
        if not self.enabled:
            return None
        for _ in range(2):
            try:
                opener = self._open()
                with self._request_lock:
                    with opener.open(self.base + path, timeout=timeout) as response:
                        body = response.read()
                self.last_error = None
                return body
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    self._reset()
                    continue
                self.last_error = "HTTP %s" % exc.code
                return None
            except Exception as exc:
                self.last_error = "%s: %s" % (type(exc).__name__, exc)
                return None
        return None

    def observe(self) -> Optional[Dict[str, Any]]:
        return self.get_json("/api/observe")

    def open_response(self, path: str):
        if not self.enabled:
            return None
        for _ in range(2):
            try:
                opener = self._open()
                with self._request_lock:
                    response = opener.open(self.base + path, timeout=30)
                self.last_error = None
                return response
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    self._reset()
                    continue
                self.last_error = "HTTP %s" % exc.code
                return None
            except Exception as exc:
                self.last_error = "%s: %s" % (type(exc).__name__, exc)
                return None
        return None

    def iter_response(self, response) -> Iterator[bytes]:
        try:
            while True:
                chunk = response.read(8192)
                if not chunk:
                    break
                yield chunk
        finally:
            response.close()

    def stream_path(self, path: str) -> Iterator[bytes]:
        response = self.open_response(path)
        if response is None:
            return
        try:
            while True:
                chunk = response.read(8192)
                if not chunk:
                    break
                yield chunk
        finally:
            response.close()

    def stream(self) -> Iterator[bytes]:
        if not self.enabled:
            return
        while True:
            try:
                opener = self._open()
                with self._request_lock:
                    response = opener.open(self.base + "/stream.mjpg?profile=cloud", timeout=30)
                with response:
                    self.last_error = None
                    read_chunk = getattr(response, "read1", response.read)
                    while True:
                        # read1 returns available bytes instead of waiting for a full buffer.
                        chunk = read_chunk(65536)
                        if not chunk:
                            break
                        yield chunk
                time.sleep(1.0)
            except Exception as exc:
                self.last_error = "%s: %s" % (type(exc).__name__, exc)
                self._reset()
                time.sleep(2.0)

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "base": self.base,
            "logged_in": self._opener is not None,
            "last_error": self.last_error,
        }
