"""webui/sources.py — 帧源抽象与实现（D1 单机一体化里的"帧来源"）。

webui 绝不另开摄像头：真实模式复用 CameraService 的唯一所有权，经
`src.camera_lifecycle.RunCameraSharedReader` 订阅取帧（与 E8/EdgeClient
完全一致的多订阅者广播，互不干扰）。demo 模式为演示用途的合成帧源，
用于无摄像头/不希望启动相机的场景下验证 D2 流链路。

统一接口（鸭子类型，pipeline.py 只依赖这些）：
    label     : str
    online    : bool
    fault()   : Optional[str]
    next_frame() -> Optional[BGR ndarray]   （无帧返回 None）
    close()
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from src.camera_lifecycle import RunCameraSharedReader

_LOGGER = logging.getLogger("webui.sources")


class CameraSource:
    """真实摄像头帧源：订阅唯一 CameraService（不创建第二个摄像头）。

    复用 RunCameraSharedReader 的既有语义：ROTATE_180（V4.3 安装方向修正）+ copy。
    """

    def __init__(self, service, width: int, height: int, fps: float) -> None:
        self._reader = RunCameraSharedReader(service, width, height, fps)
        self._iter = self._reader.iter_frames(1)  # 每帧都处理（背压取决）
        self._fault: Optional[str] = None

    @property
    def label(self) -> str:
        return "real"

    @property
    def online(self) -> bool:
        return self._fault is None

    def fault(self) -> Optional[str]:
        return self._fault

    def next_frame(self) -> Optional[np.ndarray]:
        try:
            _idx, _ts, frame = next(self._iter)
            return frame
        except StopIteration:
            self._fault = self._fault or "摄像头订阅结束（服务关闭或故障）"
        except Exception as exc:  # noqa: BLE001
            self._fault = f"{type(exc).__name__}: {exc}"
            _LOGGER.exception("摄像头取帧异常")
        return None

    def close(self) -> None:
        try:
            self._reader.release()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("CameraSource release 异常（忽略）", exc_info=True)


class DemoSource:
    """合成演示帧源：循环播放数据目录样例图，叠加随帧变化的时间/序号条带。

    目的：无真实摄像头时仍可验证 D1 装配 + D2 流 + 感知叠加全链。
    在样例图上叠加变化的条带后，画面呈"实时推进"感（每帧时间不同）。
    """

    _STRIP_H = 44

    def __init__(self, pattern: str = "data/test_images/*.jpg", max_height: int = 480) -> None:
        self._paths: List[Path] = sorted(
            p for p in Path(pattern).resolve().parent.glob(Path(pattern).name)
            if p.is_file()
        ) if pattern else []
        self._imgs: List[np.ndarray] = []
        self._nominal: List[str] = []
        for p in self._paths:
            try:
                img = cv2.imread(str(p))
                if img is None:
                    continue
                img = self._downscale(img, max_height)
                self._imgs.append(img)
                self._nominal.append(p.name)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("跳过样例图 %s: %s", p, exc)
        self._idx = 0
        self._frame = 0
        self._t0 = time.monotonic()
        if self._imgs:
            _LOGGER.info("DemoSource 载入 %d 张样例图: %s", len(self._imgs), ", ".join(self._nominal))
        else:
            _LOGGER.warning("DemoSource 无可用样例图（pattern=%s）", pattern)

    @staticmethod
    def _downscale(img: np.ndarray, max_height: int) -> np.ndarray:
        h, w = img.shape[:2]
        if h <= max_height:
            return img
        scale = max_height / h
        return cv2.resize(img, (max(1, int(w * scale)), max_height))

    @property
    def label(self) -> str:
        return "demo"

    @property
    def online(self) -> bool:
        return bool(self._imgs)

    def fault(self) -> Optional[str]:
        return None if self._imgs else f"样例图目录无可用图片（pattern={self._paths}）"

    def next_frame(self) -> Optional[np.ndarray]:
        if not self._imgs:
            return None
        self._frame += 1
        if self._frame % 30 == 0:
            self._idx = (self._idx + 1) % len(self._imgs)  # 30 帧后切换到下一组
        frame = self._imgs[self._idx].copy()
        # 叠加"实时感"条带：持续变化的时间戳 + 帧序号 + DEMO 标记
        now = time.time() - self._t0
        h, w = frame.shape[:2]
        cv2.rectangle(frame, (0, 0), (w, self._STRIP_H), (22, 22, 22), -1)
        text = (
            f"DEMO SOURCE  frame={self._frame:05d}  "
            f"t={int(now) // 60:02d}:{int(now) % 60:02d}  sample={self._nominal[self._idx]}"
        )
        cv2.putText(frame, text, (8, self._STRIP_H - 12), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, (0, 200, 255), 1, cv2.LINE_AA)
        cv2.line(frame, (0, self._STRIP_H), (w, self._STRIP_H), (90, 90, 90), 1)
        return frame

    def close(self) -> None:
        pass


class OfflineSource:
    """离线占位帧源：任何原因导致无帧可用时的兜底（next_frame 恒返回 None）。

    pipeline.py 会据此周期性地写入"摄像头离线"占位帧，保证 /stream.mjpg
    与 /api/observe 始终有内容（对齐"不给白屏"）。
    """

    def __init__(self, reason: str) -> None:
        self._reason = reason

    @property
    def label(self) -> str:
        return "offline"

    @property
    def online(self) -> bool:
        return False

    def fault(self) -> Optional[str]:
        return self._reason

    def next_frame(self) -> Optional[np.ndarray]:
        return None

    def close(self) -> None:
        pass