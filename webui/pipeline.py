"""webui/pipeline.py — 感知线程（D1 单进程装配的核心环节）。

职责：帧源 → 复用 V4.3 视觉全链（`src.main.process_one`，YOLO→姿态→状态→
风险→排序→可视化）→ 将「标注图 BGR + observe 结构化结果 JSON」写入 FrameHub。

设计约束（对齐红线）：
- 本线程是 CameraService 的一个**订阅者**，复用既有感知链路，不复制任何算法；
- 单帧失败不中断流：降级为「原始帧 + 失败原因覆盖层」继续推流（不给白屏）；
- 帧源整体离线时，周期性写入「源离线占位帧」，/stream.mjpg 与 /api/observe
  始终有内容，前端可据 meta 展示原因。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict, List, Optional

import cv2
import numpy as np

from webui.framehub import FrameHub

_LOGGER = logging.getLogger("webui.pipeline")

_PLACEHOLDER_W = 1280
_PLACEHOLDER_H = 720

_LOWEST_PRIORITY = {"HIGH": 1, "MEDIUM": 2, "LOW": 3}


class PipelineRunner(threading.Thread):
    """逐帧跑感知管线并写 FrameHub 的守护线程。"""

    def __init__(
        self,
        source,
        framebus: FrameHub,
        cfg: Dict[str, Any],
        det,
        pe,
        clf,
        rk,
        device: str,
        jpeg_quality: int = 85,
        fps_window_seconds: float = 5.0,
        agent_bridge: Any = None,
    ) -> None:
        super().__init__(name="webui-pipeline", daemon=True)
        self._source = source
        self._bus = framebus
        # 实时感知 → Agent/取证/自动分析桥（可选；仅成功帧喂入，缺失时空转不炸）
        self._agent_bridge = agent_bridge
        # 最近一次原始帧（供告警取证采集现场图；证据图用原始画面，不带标注）
        self._last_raw_frame: Optional[np.ndarray] = None
        self._cfg = cfg
        self._det = det
        self._pe = pe
        self._clf = clf
        self._rk = rk
        self._device = device
        self._fps_window = float(fps_window_seconds)

        self._stop_event = threading.Event()
        self._seq = 0
        self._frame_count = 0          # 成功处理的帧数
        self._n_ok = 0
        self._n_fallback = 0
        self._last_ok_ts = 0.0
        self._times: Deque[float] = deque()
        self._fps = 0.0
        self._last_placeholder_ts = 0.0
        self._last_error: Optional[str] = None

    # ------------------------------------------------------------------
    # 外部控制
    # ------------------------------------------------------------------
    def shutdown(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        self.join(timeout=timeout)

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------
    def run(self) -> None:
        _LOGGER.info("感知线程启动：source=%s", self._source.label)
        while not self._stop_event.is_set():
            frame = self._safe_next()
            if frame is None:
                self._publish_placeholder()
                self._stop_event.wait(1.0)  # 源离线/停止：低频兜底，不空转
                continue
            self._process_frame(frame)
        _LOGGER.info("感知线程停止：ok=%d fallback=%d fps=%.1f",
                     self._n_ok, self._n_fallback, self._fps)

    def _safe_next(self):
        try:
            return self._source.next_frame()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.exception("帧源 next_frame 异常")
            self._last_error = f"{type(exc).__name__}: {exc}"
            return None

    # ------------------------------------------------------------------
    # 逐帧处理
    # ------------------------------------------------------------------
    def _process_frame(self, frame: np.ndarray) -> None:
        self._seq += 1
        self._frame_count += 1
        label = self._source.label
        self._last_raw_frame = frame.copy()
        try:
            # 复用 V4.3 全链（process_one 已含检测/姿态/状态/风险/排序/可视化）
            annot, payload, records = self._run_pipeline(label, frame)
            meta = self._compose_meta(annot, payload, records, ok=True)
            self._bus.put(annot, meta)
            self._n_ok += 1
            self._last_ok_ts = time.monotonic()
            self._last_error = None
            # 成功帧：把 person_events 接入 Agent 闭环（非阻塞；与 src/main.py --agent 同构）
            self._feed_agent(payload)
        except Exception as exc:  # noqa: BLE001 —— 单帧失败不中断流
            _LOGGER.warning("单帧感知失败（降级推原始帧）: %s", exc)
            self._last_error = f"{type(exc).__name__}: {exc}"
            annot = self._annotate_failure(frame, self._last_error)
            meta = self._compose_meta(annot, None, None, ok=False, error=self._last_error)
            self._bus.put(annot, meta)
            self._n_fallback += 1
        self._tick()

    def _run_pipeline(self, label: str, frame: np.ndarray):
        # 惰性 import：只有真正要跑感知时才拉 src.main（mediapipe 较重）
        from src.main import process_one

        annot, payload, records = process_one(
            self._cfg, frame, self._det, self._pe, self._clf, self._rk,
            f"webui:{label}", self._device, verbose=False,
        )
        return annot, payload, records

    def _feed_agent(self, payload) -> None:
        """成功帧：payload.persons → person_events → AgentBridge.feed（非阻塞）。

        镜像 src/main.py 相机模式（不含 image_path，避免逐帧落盘）；
        id 为帧内编号（V0.2-M0 无跟踪器），去重/冷却由 Agent 内部保证。
        """
        if self._agent_bridge is None:
            return
        try:
            persons = payload.get("persons", []) if isinstance(payload, dict) else []
            person_events = [
                {
                    "person_id": p.get("id"),
                    "state": p.get("state"),
                    "risk_score": p.get("risk_score"),
                    "priority": p.get("priority"),
                }
                for p in persons or []
                if p.get("id") is not None
            ]
            if person_events:
                self._agent_bridge.feed(person_events)
        except Exception as exc:  # noqa: BLE001 —— 桥上异常不得影响感知流
            _LOGGER.warning("Agent 桥喂入异常（忽略）: %s", exc)

    # ------------------------------------------------------------------
    # 最近原始帧（Agent 桥取证采集用）
    # ------------------------------------------------------------------
    @property
    def last_raw_frame(self) -> Optional[np.ndarray]:
        return self._last_raw_frame

    # ------------------------------------------------------------------
    # observe meta 组装
    # ------------------------------------------------------------------
    def _compose_meta(self, annot, payload, records, ok: bool, error: Optional[str] = None) -> Dict[str, Any]:
        h = int(getattr(annot, "shape", (0, 0))[0]) if annot is not None else 0
        w = int(getattr(annot, "shape", (0, 0))[1]) if annot is not None else 0
        return {
            "ok": ok,
            "source": self._source.label,
            "camera": {"online": self._source.online, "fault": self._source.fault()},
            "width": w,
            "height": h,
            "ts": datetime.now().isoformat(timespec="seconds"),
            "frame_seq": self._seq,
            "frame_count": self._frame_count,
            "fps": round(self._fps, 2),
            "persons": self._persons_json(payload, records),
            "ranking": self._ranking_json(payload, records),
            "error": error,
        }

    def _persons_json(self, payload, records) -> List[Dict[str, Any]]:
        if not payload:
            return []
        by_pid = {r.get("pid"): r for r in (records or [])} if records else {}
        out = []
        for p in payload.get("persons", []):
            rec = by_pid.get(p.get("id"), {})
            out.append({
                "id": p.get("id"),
                "class_name": p.get("class_name"),
                "state": p.get("state"),
                "confidence": _round4(p.get("confidence")),
                "risk_score": _round4(p.get("risk_score")),
                "priority": p.get("priority"),
                "rank": p.get("rank"),
                "det_conf": _round4(rec.get("det_conf")),
                "bbox": _bbox_list(rec.get("bbox")),
            })
        return out

    def _ranking_json(self, payload, records) -> List[Dict[str, Any]]:
        persons = self._persons_json(payload, records)
        persons.sort(key=lambda it: (it.get("rank") is None, it.get("rank") or 10**9))
        return persons[:5]

    # ------------------------------------------------------------------
    # 占位/失败画面
    # ------------------------------------------------------------------
    def _publish_placeholder(self) -> None:
        """源离线：低频写入占位帧 + 原因，保证流/接口不白屏。"""
        now = time.monotonic()
        if now - self._last_placeholder_ts < 1.5:
            return
        self._last_placeholder_ts = now
        self._seq += 1
        reason = self._source.fault() or "帧源不可用"
        frame = _placeholder_frame(reason)
        entry = self._bus.put(
            frame,
            {
                "ok": False,
                "source": self._source.label,
                "camera": {"online": False, "fault": reason},
                "width": _PLACEHOLDER_W,
                "height": _PLACEHOLDER_H,
                "ts": datetime.now().isoformat(timespec="seconds"),
                "frame_seq": self._seq,
                "frame_count": self._frame_count,
                "fps": 0.0,
                "persons": [],
                "ranking": [],
                "error": reason,
            },
        )
        _LOGGER.debug("已推送离线占位帧 seq=%d reason=%s", entry.seq, reason)

    def _annotate_failure(self, frame: np.ndarray, reason: str) -> np.ndarray:
        annot = frame.copy()
        overlay = annot.copy()
        cv2.rectangle(overlay, (6, 6), (annot.shape[1] - 6, 46), (35, 25, 25), -1)
        cv2.addWeighted(overlay, 0.55, annot, 0.45, 0, annot)
        cv2.putText(annot, "PERCEPTION FAILED - showing raw frame", (14, 32),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 1, cv2.LINE_AA)
        cv2.putText(annot, str(reason)[:80], (14, annot.shape[0] - 14),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1, cv2.LINE_AA)
        return annot

    # ------------------------------------------------------------------
    # 统计
    # ------------------------------------------------------------------
    def _tick(self) -> None:
        now = time.monotonic()
        self._times.append(now)
        while self._times and now - self._times[0] > self._fps_window:
            self._times.popleft()
        span = now - self._times[0]
        self._fps = (len(self._times) - 1) / span if span > 0 else 0.0

    def stats(self) -> Dict[str, Any]:
        return {
            "seq": self._seq,
            "frame_count": self._frame_count,
            "ok_frames": self._n_ok,
            "fallback_frames": self._n_fallback,
            "fps": round(self._fps, 2),
            "last_error": self._last_error,
            "source": self._source.label,
            "source_online": self._source.online,
        }

    def reset_frame_counters(self) -> Dict[str, Any]:
        """重置帧序号/成功帧计数为 0（仅内存计数器，不动帧源与任何数据）。

        供演示前一键归零（页面顶部常显示到上万）；感知线程随后继续从 0 计数。
        """
        self._seq = 0
        self._frame_count = 0
        return {"ok": True, "seq": self._seq, "frame_count": self._frame_count}


# ----------------------------------------------------------------------
# 工具
# ----------------------------------------------------------------------
def _round4(v) -> Optional[float]:
    return round(float(v), 4) if v is not None else None


def _bbox_list(bbox) -> Optional[List]:
    if not bbox:
        return None
    try:
        return [round(float(v), 1) for v in bbox]
    except (TypeError, ValueError):
        return None


def _placeholder_frame(reason: str, w: int = _PLACEHOLDER_W, h: int = _PLACEHOLDER_H) -> np.ndarray:
    """离线占位帧：深色底 + 居中文字（cv2 字体不支持中文，使用英文）。"""
    frame = np.full((h, w, 3), (20, 20, 20), np.uint8)
    cv2.line(frame, (0, 30), (w, 30), (60, 60, 60), 1)
    cv2.putText(frame, "DRRM WEBUI  -  FRAME SOURCE OFFLINE", (w // 2 - 250, 120),
                cv2.FONT_HERSHEY_DUPLEX, 0.8, (0, 150, 255), 1, cv2.LINE_AA)
    cv2.putText(frame, reason[:110], (w // 2 - 300, h // 2 + 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (240, 240, 240), 1, cv2.LINE_AA)
    cv2.putText(frame, "Awaiting new source... (stream stays alive)", (w // 2 - 240, h // 2 + 56),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (150, 150, 150), 1, cv2.LINE_AA)
    return frame