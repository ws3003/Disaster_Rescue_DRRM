#!/usr/bin/env python3
"""scripts/inject_demo.py —— 一键注入「演示危情」数据到 data/drrm.db（幂等，可重复跑）。

用途：答辩/演示前预置 2~3 条高危人员告警 + 取证图 + 自动分析卡 + 一条环境告警，
      让 告警中心 / 取证档案 / AI 决策 页面一刷新就能演示，不必等真实高危事件现场出现。

约束 / 语义：
- **只写 DB 与本地取证图**，不触发钉钉推送 / 语音示警 / Agent（演示数据是静态快照，
  不污染真实告警链；送达列对演示数据留空属预期）。
- 幂等：存在任一 `E-DEMO-%` 事件即跳过，重复运行安全。
- 清空：与正式告警一样可用「告警中心 → 清空告警」/「取证档案 → 清空档案」删除；
  或用 sqlite 删 `WHERE event_id LIKE 'E-DEMO-%' OR media_id LIKE 'M-DEMO-%' OR task_id LIKE 'DEMO-%'`。
- 说明：云边对比卡需要真实云端 X4 留痕，本脚本**不注入假云端日志**（避免演示时与真实云端状态混淆）。

运行：venv/bin/python scripts/inject_demo.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parent.parent
DB_PATH = REPO / "data" / "drrm.db"
EVIDENCE_DIR = REPO / "data" / "person-evidence"

# 演示人物事件（state / risk / priority / scene 文案）
DEMO_PERSONS = [
    {
        "person_id": 1, "state": "Fall", "risk_score": 0.82, "priority": "HIGH",
        "summary": "检测到一人跌倒且姿态异常，符合静态倒地高危特征，请立即前往现场确认。",
        "scene": "室内过道，一人躺倒在地",
        "hazards": ["人员倒地", "长期静止", "地面湿滑"],
    },
    {
        "person_id": 2, "state": "static lying", "risk_score": 0.76, "priority": "HIGH",
        "summary": "一人长时间静止躺卧，未见活动迹象，存在伤情风险。",
        "scene": "楼梯拐角处，一人侧躺",
        "hazards": ["人员倒地", "长时间静止"],
    },
    {
        "person_id": 3, "state": "Help-Waving", "risk_score": 0.66, "priority": "HIGH",
        "summary": "一人举手呼救，处于求救状态，建议优先安排救援车辆与医护人员。",
        "scene": "开阔区域，一人站立举手",
        "hazards": ["求救动作"],
    },
]


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _make_evidence_image(media_id: str, label: str, color: tuple[int, int, int]) -> Path:
    """生成一张演示取证图（深色背景 + 人物示意框 + 标签），不含真实人物画面。"""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    img = _placeholder_scene()
    h, w = img.shape[:2]
    # 示意人物框
    x1, y1, x2, y2 = w // 4, h // 4, (w * 3) // 4, (h * 3) // 4
    cv2.rectangle(img, (x1, y1), (x2, y2), color, 3)
    cv2.rectangle(img, (x1 + 6, y1 + 6), (x2 - 6, y2 - 6), color, 1)
    cv2.line(img, (w // 2, y2), (w // 2 - 30, y2), color, 2)
    # 标签
    cv2.putText(img, "DEMO  " + label, (16, 40), cv2.FONT_HERSHEY_SIMPLEX,
                0.9, (0, 220, 255), 2, cv2.LINE_AA)
    cv2.putText(img, media_id, (16, h - 24), cv2.FONT_HERSHEY_SIMPLEX,
                0.6, (120, 180, 220), 1, cv2.LINE_AA)
    cv2.putText(img, _now(), (16, h - 4), cv2.FONT_HERSHEY_SIMPLEX,
                0.5, (120, 180, 220), 1, cv2.LINE_AA)
    out = EVIDENCE_DIR / f"{media_id}.jpg"
    cv2.imwrite(str(out), img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return out


def _placeholder_scene() -> np.ndarray:
    img = 60 * np.ones((480, 640, 3), dtype=np.uint8)
    img[:, :] = (18, 22, 28)  # 深色底
    # 简单地面分隔线
    cv2.line(img, (0, 320), (640, 320), (40, 46, 56), 2)
    return img


def main() -> int:
    if not DB_PATH.exists():
        print(f"[err] 数据库不存在: {DB_PATH}（先启动过 webui 才会有）")
        return 1
    conn = sqlite3.connect(DB_PATH)
    try:
        exists = conn.execute(
            "SELECT 1 FROM events WHERE event_id LIKE 'E-DEMO-%' LIMIT 1").fetchone()
        if exists:
            print("[skip] 已存在演示数据（E-DEMO-*），幂等跳过。")
            print("       如需重新注入：先清空（清空告警/清空档案），或 SQL 删除 E-DEMO/M-DEMO/DEMO-* 行。")
            return 0

        now_ms = _now()
        ts_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        n_evt = n_media = n_agent = 0
        with conn:
            for i, p in enumerate(DEMO_PERSONS, start=1):
                eid = f"E-DEMO-{i:03d}"
                mid = f"M-DEMO-{i:03d}"
                # 1) 人员告警事件
                payload = {
                    "state": p["state"], "risk_score": p["risk_score"],
                    "priority": p["priority"], "timestamp": now_ms,
                }
                conn.execute(
                    "INSERT INTO events (event_id, ts, type, severity, person_id, payload) "
                    "VALUES (?,?,?,?,?,?)",
                    (eid, now_ms, "person_alert", "HIGH", p["person_id"],
                     json.dumps(payload, ensure_ascii=False)))
                n_evt += 1
                # 2) 取证图 + media_evidence
                img_path = _make_evidence_image(mid, f"person#{p['person_id']} {p['state']}",
                                                (46, 204, 113) if p["risk_score"] >= 0.7 else (255, 165, 0))
                conn.execute(
                    "INSERT INTO media_evidence (media_id, source, ref_id, media_type, local_path, "
                    "status, capture_result, captured_at, created_at, retry_count) "
                    "VALUES (?,?,?,?,?,?,?,?,?,0)",
                    (mid, "person", eid, "image", str(img_path), "success", "ok", ts_iso, ts_iso))
                n_media += 1
                # 3) auto_analysis 留痕（AI 决策页卡片）
                out = {
                    "media_id": mid,
                    "vlm": {
                        "overall_severity": "HIGH",
                        "scene_type": p["scene"],
                        "hazards": p["hazards"],
                        "environment_note": "（演示数据）环境温度偏高，存在持续移动障碍可能。",
                    },
                    "contract": {
                        "event_summary": p["summary"],
                        "risk_explanations": [
                            f"人员 {p['person_id']} 处于 {p['state']} 状态，风险 {p['risk_score']:.2f}，按 DRRM 规则判定 HIGH。",
                            "人员长时间静止/求救，救援优先级应高于一般行走人员。",
                        ],
                        "rescue_suggestions": [
                            "指派 1 组救援人员携急救包到现场确认伤情。",
                            "同步告警至调度中心，安排救护车待命。",
                        ],
                        "task_proposals": [
                            {"action": "dispatch_team", "target": f"person:{p['person_id']}"},
                            {"action": "notify_hospital", "target": None},
                        ],
                    },
                    "llm": {"rescue_suggestions": [], "risk_explanations": []},
                }
                conn.execute(
                    "INSERT INTO agent_logs (task_id, ts, tool_name, input, output, latency_ms) "
                    "VALUES (?,?,?,?,?,?)",
                    (f"DEMO-{eid}", now_ms, "auto_analysis", "{}",
                     json.dumps(out, ensure_ascii=False), 420 + i * 37))
                n_agent += 1
            # 4) 一条环境告警（告警中心 → 环境告警 tab）
            conn.execute(
                "INSERT INTO sensor_alerts (type, severity, temperature, humidity, threshold, status, "
                "occurred_at, device_captured_at, received_at, reading_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,NULL)",
                ("temperature", "HIGH", 52.3, None, 50.0, "open", now_ms, now_ms, now_ms))
        print(f"[ok] 已注入演示数据（幂等）：")
        print(f"       人员告警   {n_evt} 条（E-DEMO-001..{n_evt:03d}，HIGH）")
        print(f"       取证图片   {n_media} 张 -> {EVIDENCE_DIR}")
        print(f"       AI 分析卡  {n_agent} 条（auto_analysis / DEMO-*）")
        print(f"       环境告警   1 条（温度 52.3℃ > 阈值 50℃，HIGH）")
        print("       刷新页面查看：告警中心 / 取证档案 / AI 决策。送达列留空属预期（未走钉钉）。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())