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
from typing import Any

from .framehub import FrameHub


async def mjpeg_generator(
    framebus: FrameHub,
    boundary: str = "frame",
    poll_seconds: float = 0.05,
):
    """MJPEG 帧生成器：仅在 FrameHub 有新帧时吐出一个完整 multipart 帧边界。"""
    last_seq: int = -1
    while True:
        entry = framebus.get_latest()
        if entry is None or entry.seq == last_seq:
            await asyncio.sleep(max(0.01, poll_seconds))
            continue
        if entry.jpeg_bytes:
            head = (
                f"--{boundary}\r\n"
                "Content-Type: image/jpeg\r\n"
                f"Content-Length: {len(entry.jpeg_bytes)}\r\n"
                "\r\n"
            ).encode("utf-8")
            yield head
            yield entry.jpeg_bytes
            yield b"\r\n"
        last_seq = entry.seq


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