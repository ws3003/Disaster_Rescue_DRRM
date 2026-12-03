"""webui/framehub.py — 线程安全单帧缓冲（D1 架构核心；D2 视频流数据源）。

设计（对应 webui-all-in-one-plan.md §5.1）：
- `put(frame_bgr, meta)`：感知线程每推理完一帧调用一次，写入"最新帧"；
  同时做一次 JPEG 编码并缓存。多个 MJPEG 客户端共读同一份 JPEG，
  满足 D2 "Pi 只做 JPEG 编码（消耗小），不重复编码"。
- `get_latest()`：读取最新帧条目；无帧返回 None。
- `wait_newer(last_seq, timeout)`：阻塞至出现比 last_seq 更新的帧（同步消费者用；
  MJPEG 生成器走异步轮询，见 stream.py）。

线程安全：put/get 同一把锁 + Condition；编码在锁外完成，尽量缩短持锁时间。
"""

from __future__ import annotations

import time
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import cv2
import numpy as np


@dataclass
class FrameEntry:
    """一帧的最新快照：标注图(BGR) + 一次性 JPEG + 结构化结果 meta。"""

    seq: int
    ts: float  # monotonic，写入时刻
    width: int
    height: int
    frame_bgr: Optional[np.ndarray]
    jpeg_bytes: Optional[bytes]
    meta: Dict[str, Any] = field(default_factory=dict)


class FrameHub:
    """单帧缓冲：丢弃旧帧、只保留最新；put 可并发调用。

    -
    """

    def __init__(self, jpeg_quality: int = 85) -> None:
        self._jpeg_quality = int(max(1, min(100, jpeg_quality)))
        self._cond = threading.Condition(threading.Lock())
        self._entry: Optional[FrameEntry] = None
        self._seq = 0
        self._put_count = 0

    # ------------------------------------------------------------------
    # put
    # ------------------------------------------------------------------
    def put(self, frame_bgr: Optional[np.ndarray], meta: Optional[Dict[str, Any]] = None) -> FrameEntry:
        """写入最新一帧（编码在锁外完成）。返回新条目。"""
        jpeg = self._encode(frame_bgr)
        if frame_bgr is not None and getattr(frame_bgr, "ndim", None) == 3:
            h, w = frame_bgr.shape[:2]
        else:
            w = h = 0
        with self._cond:
            self._seq += 1
            self._put_count += 1
            entry = FrameEntry(
                seq=self._seq,
                ts=time.monotonic(),
                width=w,
                height=h,
                frame_bgr=frame_bgr,
                jpeg_bytes=jpeg,
                meta=dict(meta or {}),
            )
            self._entry = entry
            self._cond.notify_all()
        return entry

    def _encode(self, frame_bgr: Optional[np.ndarray]) -> Optional[bytes]:
        """单次 JPEG 编码（失败返回 None，不抛——流循环对异常健壮）。"""
        if frame_bgr is None:
            return None
        try:
            ok, buf = cv2.imencode(
                ".jpg", frame_bgr,
                [int(cv2.IMWRITE_JPEG_QUALITY), self._jpeg_quality],
            )
            return buf.tobytes() if ok else None
        except Exception:  # noqa: BLE001 —— 编码失败不应杀死感知线程
            return None

    # ------------------------------------------------------------------
    # get + wait
    # ------------------------------------------------------------------
    def get_latest(self) -> Optional[FrameEntry]:
        with self._cond:
            return self._entry

    def latest_seq(self) -> int:
        with self._cond:
            return self._seq if self._entry is not None else -1

    def wait_newer(self, last_seq: int, timeout: float) -> Optional[FrameEntry]:
        """阻塞至出现新帧（seq > last_seq）或超时；返回时始终是最新帧。"""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._entry is None or self._entry.seq <= last_seq:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self._entry
                self._cond.wait(remaining)
            return self._entry

    # ------------------------------------------------------------------
    # 状态（/api/health 用）
    # ------------------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        with self._cond:
            e = self._entry
            return {
                "has_frame": e is not None,
                "seq": e.seq if e else -1,
                "put_count": self._put_count,
                "last_ts": e.ts if e else None,
                "frame_width": e.width if e else 0,
                "frame_height": e.height if e else 0,
                "jpeg_bytes": len(e.jpeg_bytes) if (e and e.jpeg_bytes) else 0,
            }