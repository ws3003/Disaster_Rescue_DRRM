"""webui/stream.py — MJPEG over HTTP（D2 实时视频流）。

实现 `multipart/x-mixed-replace` 生成器，交给 FastAPI StreamingResponse：
- 浏览器/终端客户端 `<img src="/stream.mjpg">` 即可直接播放，零插件。
- 帧来自 FrameHub（感知线程每帧写入的标注图 BGR，JPEG 已缓存，见 framehub.py）。
- 异步生成器 + `asyncio.sleep` 轮询：不阻塞 FastAPI 事件循环，
  多客户端/其他 API 端点互不影响。
- 无新帧时不产生任何数据块，连接保持；新帧到达即推一帧。延迟 <0.1s。

示例首帧报文：
    --frame\r\n
    Content-Type: image/jpeg\r\n
    Content-Length: <n>\r\n
    \r\n
    <jpeg bytes>\r\n
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Optional

import cv2

from .framehub import FrameEntry, FrameHub


def _cloud_jpeg(entry: FrameEntry, max_width: int = 480, quality: int = 32) -> Optional[bytes]:
    """Encode a small WAN-friendly JPEG from the latest annotated frame."""
    frame = entry.frame_bgr
    if frame is None:
        return entry.jpeg_bytes
    try:
        height, width = frame.shape[:2]
        if width > max_width:
            new_height = max(1, int(round(height * max_width / float(width))))
            frame = cv2.resize(frame, (max_width, new_height), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(
            ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
        )
        return buf.tobytes() if ok else entry.jpeg_bytes
    except Exception:
        return entry.jpeg_bytes


async def mjpeg_generator(
    framebus: FrameHub,
    boundary: str = "frame",
    poll_seconds: float = 0.05,
    profile: str = "lan",
):
    """MJPEG generator; cloud profile downsizes and throttles to 2fps."""
    cloud = profile == "cloud"
    min_interval = 0.5 if cloud else 0.0
    last_seq: int = -1
    last_sent = 0.0
    while True:
        entry = framebus.get_latest()
        if entry is None or entry.seq == last_seq:
            await asyncio.sleep(max(0.01, poll_seconds))
            continue
        now = time.monotonic()
        if now - last_sent < min_interval:
            await asyncio.sleep(max(0.01, min_interval - (now - last_sent)))
            continue
        jpeg = _cloud_jpeg(entry) if cloud else entry.jpeg_bytes
        if jpeg:
            head = (
                f"--{boundary}\r\n"
                "Content-Type: image/jpeg\r\n"
                f"Content-Length: {len(jpeg)}\r\n"
                "\r\n"
            ).encode("utf-8")
            yield head
            yield jpeg
            yield b"\r\n"
        last_seq = entry.seq
        last_sent = time.monotonic()


def latest_jpeg(framebus: FrameHub, profile: str = "cloud") -> Optional[bytes]:
    """Return one current JPEG for snapshot polling (no stale stream backlog)."""
    entry = framebus.get_latest()
    if entry is None:
        return None
    if profile == "cloud":
        return _cloud_jpeg(entry)
    return entry.jpeg_bytes


def make_streaming_response(framebus: FrameHub, **kwargs: Any):
    """构造 D2 端点响应对象（FastAPI 侧调用）。"""
    from fastapi.responses import StreamingResponse

    return StreamingResponse(
        mjpeg_generator(framebus, **kwargs),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, max-age=0, must-revalidate",
            "Pragma": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )