"""webui/disposition.py — 救援看板「现场处置」留痕（纯新增）。

风格对齐 data/communication_log.jsonl：本地 JSONL 追加日志，不加新表、不碰 src。
每行一条处置动作：到场(attend) / 完成(done)，附所在行人员的快照
（帧级 ID 在 V0.2 时序追踪上线前会漂移，故快照存 state/zone/risk 而非仅 ID）。

对外提供：record() / recent()
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

_LOGGER = logging.getLogger("webui.disposition")

_REPO_ROOT = Path(__file__).resolve().parent.parent
DISPOSITION_LOG_REL = "data/disposition_log.jsonl"

_lock = threading.Lock()
ACTIONS = ("attend", "done")


def record(action: str, person_snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """追加一条处置留痕；返回落库记录（含 id / created_at）。"""
    if action not in ACTIONS:
        action = "attend"
    entry: Dict[str, Any] = {
        "id": "D" + uuid.uuid4().hex[:10].upper(),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "action": action,
        "person_snapshot": person_snapshot or {},
    }
    log_path = _REPO_ROOT / DISPOSITION_LOG_REL
    with _lock:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                f.flush()
        except OSError as exc:
            _LOGGER.warning("处置留痕写入失败: %s", exc)
    return entry


def recent(limit: int = 30) -> List[Dict[str, Any]]:
    """读取最近 N 条处置留痕（新→旧）；损坏行跳过。"""
    log_path = _REPO_ROOT / DISPOSITION_LOG_REL
    if not log_path.exists():
        return []
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        _LOGGER.warning("处置留痕读取失败: %s", exc)
        return []
    out: List[Dict[str, Any]] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict):
            rec["_line"] = line
            out.append(rec)
    return out[-max(1, limit):][::-1]  # 最新在前