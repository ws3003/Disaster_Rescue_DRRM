"""webui/agent_bridge.py — D1 实时感知 → Agent 自动决策桥（纯新增，不改既有模块）。

把 webui 感知线程的 person_events 接进既有 `src.agent` 生产闭环
（Trigger/Memory/Planner/Executor/DB 全复用，冷却/去重由 Agent 内部保证），并对
**新落库** 的 person_alert 自动联动三件事：

  1) 取证：取最新一帧现场图 → `media_evidence`(source='person', type='image') → ④取证档案；
  2) 自动云端分析：复用 `server.api` 既有 VLM(qwen3-vl-plus) → LLM(qwen-plus) → 契约
     全链分析该帧，结果写 `agent_logs` → ⑤AI 决策页历史可见；
  3) （Agent 自身）告警中心 events 表 / C4 outbox / 冷却。

与 `src/main.py` 的 `--agent` 模式同构；不复制任何 Agent/分析实现。

线程模型：单一 daemon worker 线程消费"最新" person_events（高频帧自动合并），
所有 Agent/云端调用都在 worker 内，感知线程只做内存交换，绝不阻塞实时流。
任何 Agent/云端异常只落日志或写一条带错误信息的 agent_logs，不回退、不炸线程。

可注入（测试用）：db_path / database / frame_provider / evidence_dir。
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import cv2

_LOGGER = logging.getLogger("webui.agent_bridge")

# 证据图片目录（相对仓库根；启动后显式 mkdir）
_DEFAULT_EVIDENCE_DIR = "data/person-evidence"

# 告警中心人员告警事件类型（与 server/s4.py PERSON_EVENT_TYPES 一致）
_PERSON_ALERT_TYPES = ("person_alert", "high_risk_alert")

# DAO save_media_evidence(source='person') 只认 ref 事件为 person_alert；
# 现行 Agent 落的是 high_risk_alert，取证时对 non-person_alert 用同格式直插。
_DAO_PERSON_EVENT_TYPE = "person_alert"


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _loads(value: Any) -> Optional[dict]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        data = json.loads(value)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# 语音示警（自动播报）hook：检到 Fall / high_risk 告警时，音箱播放 TTS 警告。
# 复用 src.tools.voice_tool（qwen3-tts-flash，与语音页同链）：
#   新告警 → TTS → 下载 wav → paplay 默认音箱（USB Audio）。
# 铁律：在线 TTS 不可用 / 播报失败一律记日志静默跳过，绝不拖垮告警链路。
# 开关：环境变量 VOICE_ALERT_ENABLED=0 可关闭（默认开）。
# ---------------------------------------------------------------------------
_VOICE_ALERT_ENABLED = os.environ.get("VOICE_ALERT_ENABLED", "1").strip().lower() \
    in ("1", "true", "yes", "on")
_TTS_BUDGET_SECONDS = 8.0      # 单次 TTS 有界调用上限（在线语音不可用即兜底）
_DL_BUDGET_SECONDS = 10.0      # 下载 TTS 音频超时上限
_PLAY_BUDGET_SECONDS = 30.0    # paplay 播放超时上限
_VOICE_ALERT_STATES = ("fall", "static lying")   # 触发示警的状态（小写）
_VOICE_ALERT_DIR = "data/voice-alert"            # 播报临时音频目录

# 钉钉告警 hook：新高危 person_alert 落库后，经 CommunicationTool(dingtalk) 实际推送到钉钉群。
# 与语音示警同理：全有界 + 容错，失败仅记日志，绝不拖垮告警/取证/分析链。
# 开关：环境变量 DINGTALK_ALERT_ENABLED=0 可关闭（默认开）；webhook 必须已配
# DINGTALK_WEBHOOK（start_webui.sh 会从 edge.env 兜底注入），缺失则跳过并记日志。
_DINGTALK_ALERT_ENABLED = os.environ.get("DINGTALK_ALERT_ENABLED", "1").strip().lower() \
    in ("1", "true", "yes", "on")
_DINGTALK_BUDGET_SECONDS = 25.0   # 钉钉 markdown+图（含 OSS 上传）单次有界调用上限

# 环境高风险周期巡检（规则2：照片有人、但无人员告警、且场景危险 → 发环境高风险报警）。
# 开关：ENV_SCAN_ENABLED=0 关闭（默认开）；间隔 ENV_SCAN_INTERVAL（默认 30s）；
# 同等级冷却 ENV_SCAN_COOLDOWN（默认 300s），避免场景持续高危时刷屏。
_ENV_SCAN_ENABLED = os.environ.get("ENV_SCAN_ENABLED", "1").strip().lower() \
    in ("1", "true", "yes", "on")
_ENV_SCAN_INTERVAL = float(os.environ.get("ENV_SCAN_INTERVAL", "30"))
_ENV_SCAN_COOLDOWN = float(os.environ.get("ENV_SCAN_COOLDOWN", "300"))
_ENV_SCAN_BUDGET = 25.0           # VLM 场景分析 + 临时落盘单次有界上限
_ENV_HIGH_SEVERITIES = {"high", "critical"}
_ENV_EVENT_ID_PREFIX = "env-"
_ENV_SCAN_DIR = "data/scene-scan" # 巡检临时现场图目录（VLM 输入，发送钉钉后即删）


def _bounded_call(method, arg, budget_seconds: float):
    """daemon 线程中有界调用：在线语音不可达时秒级返回，不阻塞 worker。

    与 webui/api.py 同名列同构（该项目在线语音铁律）；此处自带一份以保持
    agent_bridge 可独立导入（不引入 FastAPI 依赖）。
    """
    box = {"value": None, "exc": None, "done": False}

    def _run() -> None:
        try:
            box["value"] = method(arg)
        except Exception as exc:  # noqa: BLE001 —— 云端异常按“不可用”处理
            box["exc"] = exc
        finally:
            box["done"] = True

    thr = threading.Thread(target=_run, daemon=True, name="voice-alert-budget")
    thr.start()
    thr.join(max(0.0, budget_seconds))
    if thr.is_alive():
        return None
    if box["exc"] is not None:
        raise box["exc"]
    return box["value"]


def _import_server_api():
    """惰性获取 server.api（与 webui/api.py 的 _ensure_server_api 一致）。"""
    import sys

    repo = _repo_root()
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import server.api as sa

    return sa


class AgentBridge:
    """感知线程 → Agent 生产闭环 + 新告警取证/自动分析。"""

    def __init__(
        self,
        frame_provider: Callable[[], Optional[Any]],
        config_path: str = "config/config.yaml",
        db_path: Optional[str] = None,
        database: Any = None,
        evidence_dir: Optional[str] = None,
        presence_provider: Optional[Callable[[], List[dict]]] = None,
    ) -> None:
        self._frame_provider = frame_provider
        self._cfg_path = config_path
        self._evidence_dir = Path(evidence_dir) if evidence_dir else _repo_root() / _DEFAULT_EVIDENCE_DIR
        self._db_path = db_path
        self._db = database
        # 当前帧检出人员快照（供环境巡检判断"有人在场"）；缺省「无人」。
        self._presence_provider = presence_provider or (lambda: [])

        self._pending: Optional[List[dict]] = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._env_thread: Optional[threading.Thread] = None
        self._env_last_sent_ts = 0.0

        # 惰性装配（首次 feed 时构建）
        self._agent: Optional[Any] = None
        self._vision: Optional[Any] = None
        self._enabled = False
        self._init_done = False

        # 已处理告警基线（本次启动前已存在的 person_alert 不补证/不重复分析）
        self._known_alert_ids: set = set()

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._worker, name="webui-agent", daemon=True)
        self._thread.start()
        if _ENV_SCAN_ENABLED:
            self._env_thread = threading.Thread(target=self._env_scan_loop,
                                                name="webui-env-scan", daemon=True)
            self._env_thread.start()
            _LOGGER.info("环境巡检已启动 interval=%.0fs cooldown=%.0fs",
                         _ENV_SCAN_INTERVAL, _ENV_SCAN_COOLDOWN)
        _LOGGER.info("Agent 桥 worker 已启动")

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        if self._env_thread is not None:
            self._env_thread.join(timeout=timeout)
            self._env_thread = None

    # ------------------------------------------------------------------
    # 感知线程调用（非阻塞，绝不抛异常）
    # ------------------------------------------------------------------
    def feed(self, person_events: List[dict]) -> None:
        if not isinstance(person_events, list) or not person_events:
            return
        try:
            with self._lock:
                self._pending = [dict(e) for e in person_events]
            self._wake.set()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("feed 入队异常（忽略）: %s", exc)

    # ------------------------------------------------------------------
    # 惰性装配
    # ------------------------------------------------------------------
    def _ensure(self) -> bool:
        if self._init_done:
            return self._enabled
        self._init_done = True
        try:
            from src.agent.agent import Agent
            from src.agent.config import load_config as load_agent_config
            from src.database.db import Database
            from src.tools.vision_tool import VisionTool

            bcfg = load_agent_config(self._cfg_path)
            dbp = self._db_path or bcfg.get("db", {}).get("path", "data/drrm.db")
            if self._db is None:
                self._db = Database(db_path=dbp)
            self._db_path = dbp
            # db_path 显式传入：Executor/Memory 均沿用该路径（测试可整体重定 db）
            # 关键：把这个内嵌 agent 的通信通道强制 mock，避免它与下方 _dingtalk_alert/
            # _env_scan_once hook 各发一次钉钉（用户实测过“灾害报警连发两次”、且 MEDIUM
            # 状态变更被误发）。Executor 在 Agent() 构造时按 COMMUNICATION_CHANNEL 或
            # config 解析通道，此处构造期间临时置 mock，构造完即恢复；webui 的钉钉发送
            # 只由本桥的显式 dingtalk hook 负责。语音侧 _BRIDGE 是运行时独立构建，不受影响。
            _saved_chan = os.environ.get("COMMUNICATION_CHANNEL")
            os.environ["COMMUNICATION_CHANNEL"] = "mock"
            try:
                self._agent = Agent(config=bcfg, db_path=dbp)
            finally:
                if _saved_chan is None:
                    os.environ.pop("COMMUNICATION_CHANNEL", None)
                else:
                    os.environ["COMMUNICATION_CHANNEL"] = _saved_chan
            self._vision = VisionTool(
                snapshot_path=bcfg.get("vision", {}).get("snapshot_path", "data/latest_vision.json"),
                recent_path=bcfg.get("vision", {}).get("recent_path", "data/vision_snapshots.jsonl"),
            )
            # 基线：本次启动前的既有告警只记 event_id，不再补证（避免回溯行为）
            self._known_alert_ids = {
                r.get("event_id") for r in self._scan_person_alerts() if r.get("event_id") is not None
            }
            self._enabled = True
            _LOGGER.info(
                "Agent 桥就绪：db=%s evidence=%s 基线告警=%d",
                dbp, self._evidence_dir, len(self._known_alert_ids),
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error(
                "Agent 桥初始化失败（自动告警/分析停用，仅本地识别/可视化）: %s",
                f"{type(exc).__name__}: {exc}",
            )
            self._enabled = False
        return self._enabled

    # ------------------------------------------------------------------
    # worker 主循环（唯一串行消费者）
    # ------------------------------------------------------------------
    def _worker(self) -> None:
        while not self._stop.is_set():
            if not self._ensure():
                # 初始化失败：低频等待（避免空转刷日志），仍可被 stop 打断
                self._wake.wait(30.0)
                self._wake.clear()
                continue
            # 等待新 feed；1s 空转上限保证 stop 及时
            if not self._wake.wait(timeout=1.0):
                continue
            self._wake.clear()
            if self._stop.is_set():
                break
            with self._lock:
                evts = self._pending
                self._pending = None
            if not evts:
                continue
            self._feed_sync(evts)
            try:
                self._collect_new_alerts()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("新告警取证/分析处理异常（忽略）: %s", exc)

    # ------------------------------------------------------------------
    # 喂入 Agent（与 src/main.py _feed_agent 同构）
    # ------------------------------------------------------------------
    def _feed_sync(self, evts: List[dict]) -> None:
        try:
            from src.agent.input_adapter import person_events_to_frame_record
            from src.tools.vision_adapter import to_snapshot

            self._vision.run(action="update_snapshot", snapshot=to_snapshot(evts))
            frame_record = person_events_to_frame_record(evts)
            self._agent.process_frame(frame_record)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Agent process_frame 异常（忽略，不影响实时流）: %s", exc)

    # ------------------------------------------------------------------
    # 新 person_alert → 取证 + 自动分析
    # ------------------------------------------------------------------
    def _collect_new_alerts(self) -> None:
        for row in self._scan_person_alerts():
            if row.get("event_id") in self._known_alert_ids:
                continue
            self._known_alert_ids.add(row.get("event_id"))
            self._handle_new_alert(row)

    def _scan_person_alerts(self) -> List[dict]:
        try:
            conn = sqlite3.connect(str(self._db_path))
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("连接告警库失败: %s", exc)
            return []
        try:
            conn.row_factory = sqlite3.Row
            placeholders = ",".join("?" for _ in _PERSON_ALERT_TYPES)
            rows = conn.execute(
                f"SELECT event_id, ts, type, severity, person_id, payload "
                f"FROM events WHERE type IN ({placeholders}) "
                f"ORDER BY rowid DESC LIMIT 200",
                _PERSON_ALERT_TYPES,
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("读取人员告警事件失败: %s", exc)
            return []
        finally:
            conn.close()

    def _handle_new_alert(self, event: dict) -> None:
        event_id = event.get("event_id")
        payload = _loads(event.get("payload")) or {}
        # 语音示警 hook：新告警先出声（TTS→下载→播报，全有界+容错，失败静默）
        self._voice_alert(event, payload)
        person_id = event.get("person_id")
        persons: List[dict] = []
        if person_id is not None and str(person_id) != "":
            persons = [{
                "person_id": person_id,
                "state": payload.get("state"),
                "risk_score": payload.get("risk_score"),
                "priority": payload.get("priority", "HIGH"),
            }]

        media_id: Optional[str] = None
        photo_path: Optional[Path] = None
        try:
            media_id, photo_path = self._capture_photo(event_id)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("取证照片采集失败 event=%s（跳过取证）: %s", event_id, exc)

        if photo_path is not None:
            try:
                self._register_media(event, media_id, photo_path)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("取证登记失败 event=%s: %s", event_id, exc)

        self._dingtalk_alert(event, payload, photo_path)
        self._run_analysis(event_id, persons, photo_path, media_id)

    # ------------------------------------------------------------------
    # 语音示警：新告警 → 音箱自动播报（云 TTS，失败静默）
    # ------------------------------------------------------------------
    @staticmethod
    def _alert_message(payload: dict, event_type: str, severity: str) -> Optional[str]:
        """按 状态/事件类型/严重度 生成示警文案；非 Fall/高危 → None（不播）。"""
        state_norm = str(payload.get("state") or "").strip().lower()
        is_fall = state_norm in _VOICE_ALERT_STATES
        sev_norm = str(severity or "").strip().upper()
        is_high = event_type == "high_risk_alert" or sev_norm in ("HIGH", "HIGH_RISK", "CRITICAL")
        if not (is_fall or is_high):
            return None
        if is_fall:
            return "警告！检测到人员跌倒，高风险，请立即前往现场处理。"
        return "警告！检测到高危害人员，请立即查看告警中心。"

    def _voice_alert(self, event: dict, payload: dict) -> None:
        """新告警 → 音箱自动语音示警（TTS→下载→paplay，全有界 + 容错）。

        在 Agent worker 线程内串行：单次最多约 TTS 8s + 下载 10s + 播放 30s；
        云 TTS 不可用/播报失败一律记日志静默跳过，绝不影响后续取证/分析。
        """
        if not _VOICE_ALERT_ENABLED:
            return
        event_id = event.get("event_id") or "?"
        severity = str(event.get("severity") or payload.get("severity") or "")
        message = self._alert_message(payload, str(event.get("type") or ""), severity)
        if not message:
            return
        path: Optional[Path] = None
        try:
            from src.tools.voice_tool import VoiceTool

            res = _bounded_call(VoiceTool().text_to_audio, message, _TTS_BUDGET_SECONDS)
            audio_url = (res or {}).get("audio_url") if (res or {}).get("ok") else None
            if not audio_url:
                _LOGGER.warning("语音示警跳过 event=%s：TTS 不可用/超时", event_id)
                return
            path = self._download_audio(event_id, audio_url)
            self._play_audio(path)
            _LOGGER.info("语音示警已播报 event=%s message=%s", event_id, message)
        except Exception as exc:  # noqa: BLE001 —— 示警失败绝不影响告警链路
            _LOGGER.warning("语音示警失败 event=%s（忽略，不影响取证/分析）: %s",
                            event_id, exc)
        finally:
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except Exception:  # noqa: BLE001
                    pass

    def _download_audio(self, event_id: str, audio_url: str) -> Path:
        """下载 TTS 音频到临时目录并返回路径（时间戳粒度防文件名碰撞）。"""
        out_dir = _repo_root() / _VOICE_ALERT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        import hashlib
        import time as _time

        safe_id = hashlib.sha1(str(event_id).encode("utf-8")).hexdigest()[:8]
        path = out_dir / f"{safe_id}-{int(_time.time() * 1000)}.wav"
        import requests

        resp = requests.get(audio_url, timeout=_DL_BUDGET_SECONDS)
        resp.raise_for_status()
        path.write_bytes(resp.content)
        return path

    def _play_audio(self, path: Path) -> None:
        """paplay 到默认音箱（USB Audio）。播放失败抛异常，由调用方兜底。"""
        import subprocess

        proc = subprocess.run(
            ["paplay", str(path)], check=False, capture_output=True,
            timeout=_PLAY_BUDGET_SECONDS,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"paplay rc={proc.returncode}: "
                f"{proc.stderr.decode('utf-8', 'replace').strip()[:120]}"
            )

    def _dingtalk_alert(self, event: dict, payload: dict,
                        photo_path: Optional[Path]) -> None:
        """新高危告警 → 钉钉群推送（markdown + 现场图，带 event_id 写入通信日志）。

        触发规则与语音示警一致（Fall/static lying 或 high_risk_alert、severity HIGH）；
        在 Agent worker 线程串行但有界 + 容错：webhook 缺失/网络/超时一律记日志跳过，
        绝不阻断取证/分析。开关：DINGTALK_ALERT_ENABLED=0 关闭（默认开）。
        """
        if not _DINGTALK_ALERT_ENABLED:
            return
        event_id = event.get("event_id") or "?"
        severity = str(event.get("severity") or payload.get("severity") or "")
        if self._alert_message(payload, str(event.get("type") or ""), severity) is None:
            return  # 非高危不推钉钉
        webhook = os.environ.get("DINGTALK_WEBHOOK", "").strip()
        if not webhook:
            _LOGGER.warning("钉钉告警跳过 event=%s：DINGTALK_WEBHOOK 未配置", event_id)
            return
        person_id = event.get("person_id")
        try:
            from src.tools.communication_tool import CommunicationTool
            ct = CommunicationTool(channel="dingtalk", webhook_url=webhook)
            kwargs = {
                "action": "send_alert",
                "severity": "HIGH",
                "title": "High-Risk Personnel Alert",
                "message": "检测到高危人员，请立即查看现场。",
                "person_id": person_id,
                "event_id": event_id,
                "state": payload.get("state"),
                "priority": payload.get("priority") or payload.get("person_priority") or "HIGH",
                "risk_score": payload.get("risk_score"),
                "image_path": str(photo_path) if photo_path is not None else None,
            }
            res = _bounded_call(lambda _x: ct.run(**kwargs), None, _DINGTALK_BUDGET_SECONDS)
            if res is None:
                _LOGGER.warning("钉钉告警超时 event=%s（跳过，不影响取证/分析）", event_id)
            elif res.get("ok"):
                _LOGGER.info("钉钉告警已发送 event=%s msgid=%s image_sent=%s",
                             event_id, res.get("msgid"), res.get("image_sent"))
            else:
                _LOGGER.warning("钉钉告警失败 event=%s: %s",
                                event_id, res.get("error") or res.get("status"))
        except Exception as exc:  # noqa: BLE001 —— 钉钉失败绝不影响告警链路
            _LOGGER.warning("钉钉告警异常 event=%s（忽略，不影响取证/分析）: %s",
                            event_id, exc)

    # ------------------------------------------------------------------
    # 规则2：环境高风险周期巡检（照片有人、无人员告警、但场景危险 → 环境高风险报警）
    # ------------------------------------------------------------------
    def _env_scan_loop(self) -> None:
        """独立 daemon 线程：每 interval 空闲触发一次场景巡检。"""
        while not self._stop.is_set():
            self._stop.wait(_ENV_SCAN_INTERVAL)
            if self._stop.is_set():
                break
            try:
                self._env_scan_once()
            except Exception as exc:  # noqa: BLE001 —— 巡检异常绝不影响主链路
                _LOGGER.warning("环境巡检异常（忽略）: %s", exc)

    def _env_scan_once(self) -> None:
        """一次巡检：有人 & 无高危人员 & VLM 判定场景 high/critical → 发钉钉环境报警。

        触发条件严格对齐用户规则2：
          - 照片中有人（presence_provider 非空）；
          - 这些人不触发人员告警（无 Fall/static lying / HIGH，避免与规则1重复）；
          - VLM 场景严重度 high/critical（_apply_alarm_fusion 同判 HIGH）。

        有界：单次巡检 ≤ _ENV_SCAN_BUDGET；同等级冷却 _ENV_SCAN_COOLDOWN 内不重发；
        全程 try/except，失败/无 webhook/无 key 一律记日志静默跳过。
        """
        if not _ENV_SCAN_ENABLED:
            return
        persons = self._presence_provider() or []
        if not persons:
            return  # 规则2要求照片有人
        # 无人员告警：若任一在场人员本身危险（Fall/static lying / 高危），交规则1人员告警处置
        for p in persons:
            state = str(p.get("state") or "").strip().lower()
            prio = str(p.get("priority") or "").upper()
            if state in _VOICE_ALERT_STATES or prio == "HIGH":
                return
        webhook = os.environ.get("DINGTALK_WEBHOOK", "").strip()
        if not webhook:
            _LOGGER.warning("环境巡检跳过：DINGTALK_WEBHOOK 未配置")
            return
        frame = self._frame_provider()
        if frame is None:
            return
        photo_path: Optional[Path] = None
        try:
            sa = _import_server_api()
            photo_path = self._dump_scan_frame(frame)
            if photo_path is None:
                return
            vlm_raw = _bounded_call(
                lambda _x: sa.get_clients()[0].analyze(str(photo_path)), None, _ENV_SCAN_BUDGET)
            if vlm_raw is None:
                _LOGGER.warning("环境巡检跳过：VLM 分析超时")
                return
            vlm_output = sa.parse_vlm(vlm_raw).to_dict()
            sev = str(vlm_output.get("overall_severity") or "").lower()
            if sev not in _ENV_HIGH_SEVERITIES:
                _LOGGER.info("环境巡检：场景严重度=%s（非 high/critical，不报警）", sev or "?")
                return
            now = time.monotonic()
            if now - self._env_last_sent_ts < _ENV_SCAN_COOLDOWN:
                _LOGGER.info("环境巡检命中但冷却中（剩 %.0fs），跳过重发",
                             _ENV_SCAN_COOLDOWN - (now - self._env_last_sent_ts))
                return
            event_id = f"{_ENV_EVENT_ID_PREFIX}{uuid.uuid4().hex[:12]}"
            try:
                from src.tools.communication_tool import CommunicationTool
                ct = CommunicationTool(channel="dingtalk", webhook_url=webhook)
                res = _bounded_call(lambda _x: ct.run(**{
                    "action": "send_alert",
                    "alert_type": "environment",
                    "environment_severity": "HIGH",
                    "severity": "HIGH",
                    "title": "环境高风险报警",
                    "message": "检测到高危险灾害环境，请关注现场情况",
                    "event_id": event_id,
                    "image_path": str(photo_path) if photo_path is not None else None,
                }), None, _DINGTALK_BUDGET_SECONDS)
                if res is None:
                    _LOGGER.warning("环境巡检：钉钉发送超时 event=%s", event_id)
                elif res.get("ok"):
                    self._env_last_sent_ts = time.monotonic()
                    _LOGGER.info("环境高风险报警已发送 event=%s msgid=%s image_sent=%s",
                                 event_id, res.get("msgid"), res.get("image_sent"))
                else:
                    _LOGGER.warning("环境高风险报警发送失败 event=%s: %s",
                                    event_id, res.get("error") or res.get("status"))
            except Exception as exc:  # noqa: BLE001 —— 钉钉失败静默跳过
                _LOGGER.warning("环境高风险报警发送异常（忽略）: %s", exc)
        except Exception as exc:  # noqa: BLE001 —— 巡检整体失败静默
            _LOGGER.warning("环境巡检跳过一次: %s", exc)
        finally:
            if photo_path is not None:
                try:
                    photo_path.unlink(missing_ok=True)
                except Exception:  # noqa: BLE001
                    pass

    def _dump_scan_frame(self, frame) -> Optional[Path]:
        """把当前原始帧存为临时 jpg（VLM 输入），失败返回 None。"""
        try:
            out_dir = _repo_root() / _ENV_SCAN_DIR
            out_dir.mkdir(parents=True, exist_ok=True)
            import hashlib
            import time as _time
            safe = hashlib.sha1(str(_time.time()).encode("utf-8")).hexdigest()[:8]
            path = out_dir / f"scan-{safe}.jpg"
            if not cv2.imwrite(str(path), frame):
                return None
            if not (path.is_file() and path.stat().st_size > 0):
                return None
            return path
        except Exception:  # noqa: BLE001
            return None

    def _capture_photo(self, event_id: str) -> "tuple[str, Path]":
        frame = self._frame_provider()
        if frame is None:
            raise RuntimeError("无可用现场帧（帧源离线/未处理帧）")
        self._evidence_dir.mkdir(parents=True, exist_ok=True)
        media_id = self._db._media_id()  # 确定性 ID：与登记用同一 id
        path = self._evidence_dir / f"{media_id}.jpg"
        if not cv2.imwrite(str(path), frame):
            raise RuntimeError("JPEG 写入失败")
        if not (path.is_file() and path.stat().st_size > 0):
            raise RuntimeError("照片文件为空")
        return media_id, path

    def _register_media(self, event: dict, media_id: str, photo_path: Path) -> None:
        event_id = event.get("event_id")
        existing = self._db.list_media_evidence_by_ref("person", event_id)
        if existing:
            _LOGGER.info("该告警已有取证登记，跳过 event=%s media=%s", event_id, existing[0]["media_id"])
            return
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        if event.get("type") == _DAO_PERSON_EVENT_TYPE:
            # DAO 正规路径（source='person' 校验 ref 为 person_alert）
            saved = self._db.save_media_evidence(
                source="person",
                ref_id=event_id,
                media_type="image",
                local_path=str(photo_path),
                captured_at=now,
                status="success",
                created_at=now,
                media_id=media_id,
                capture_result="ok",
            )
            _LOGGER.info("取证登记完成(DAO) event=%s media=%s", event_id, saved)
        else:
            # 现行 Agent 落的是 high_risk_alert（同为人员告警），DAO 校验字符串不认；
            # 按 DAO 同格式/同约束直插（枚举仍合法，见 schema.sql CHECK）。
            self._insert_media_direct(event_id, media_id, photo_path, now)
            _LOGGER.info("取证登记完成(direct) event=%s media=%s", event_id, media_id)

    def _insert_media_direct(self, event_id: str, media_id: str, photo_path: Path, captured_at: str) -> None:
        """high_risk_alert 事件取证直插：列/枚举与 DAO save_media_evidence 一致
        （source='person', media_type='image', status='success',
        capture_result='ok', retry_count=0），仅 ref_id 指向真实人员事件 id。"""
        import sqlite3

        conn = sqlite3.connect(str(self._db.db_path))
        try:
            with conn:
                conn.execute(
                    "INSERT INTO media_evidence "
                    "(media_id, source, ref_id, media_type, local_path, status, "
                    " capture_result, captured_at, created_at, retry_count) "
                    "VALUES (?, 'person', ?, 'image', ?, 'success', 'ok', ?, ?, 0)",
                    (media_id, event_id, str(photo_path), captured_at, captured_at),
                )
        finally:
            conn.close()

    def _run_analysis(self, event_id: str, persons: List[dict],
                      photo_path: Optional[Path], media_id: Optional[str]) -> None:
        """复用 server.api 的 VLM→LLM→契约全链分析该告警帧，结果写 agent_logs。"""
        t0 = time.monotonic()
        try:
            sa = _import_server_api()
            if photo_path is None:
                raise RuntimeError("未采集到取证照片，无法进行画面分析")
            persons_for_llm = sa._parse_persons(json.dumps(persons))

            vlm_client, llm_client = sa.get_clients()
            vlm_raw = vlm_client.analyze(str(photo_path))
            vlm_output = sa.parse_vlm(vlm_raw).to_dict()

            llm_raw = llm_client.infer(vlm_output, persons_for_llm)
            llm = sa.parse_llm(llm_raw).to_dict()

            observation = {
                "observation_id": f"obs-{uuid.uuid4().hex}",
                "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                "frame_idx": None,
            }
            contract = sa._assemble_contract(observation, sa._build_persons(persons_for_llm), llm)

            output: dict = {
                "automatic": True,
                "vlm": vlm_output,
                "llm": llm,
                "contract": contract,
            }
            try:
                snapshot_name = sa._save_snapshot(Path(photo_path).read_bytes())
                url = self._snapshot_url_local(snapshot_name) if snapshot_name else None
                if url:
                    output["snapshot_url"] = url
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("快照留存失败（不影响分析）: %s", exc)
            if media_id:
                output["media_id"] = media_id

            latency_ms = round((time.monotonic() - t0) * 1000)
            self._db.save_agent_log(
                task_id=event_id,
                tool_name="auto_analysis",
                input={"event_id": event_id, "persons": persons,
                       "photo": str(photo_path) if photo_path else None},
                output=output,
                latency_ms=latency_ms,
            )
            _LOGGER.info("自动云端分析完成 event=%s latency=%dms", event_id, latency_ms)
        except Exception as exc:  # noqa: BLE001 —— 云端/解析任一失败只留痕，不中断
            latency_ms = round((time.monotonic() - t0) * 1000)
            try:
                self._db.save_agent_log(
                    task_id=event_id,
                    tool_name="auto_analysis",
                    input={"event_id": event_id, "persons": persons},
                    output={"error": f"{type(exc).__name__}: {str(exc)[:240]}"},
                    latency_ms=latency_ms,
                )
            except Exception:  # noqa: BLE001
                pass
            _LOGGER.info("自动云端分析失败 event=%s: %s", event_id, exc)

    @staticmethod
    def _snapshot_url_local(filename: Optional[str]) -> Optional[str]:
        if not filename:
            return None
        base = os.getenv("STORAGE_BASE_URL", "").strip().rstrip("/")
        if not base:
            try:
                sa = _import_server_api()
                base = sa._load_storage_base_url() or ""
            except Exception:  # noqa: BLE001
                base = ""
        return f"{base}/snapshots/{filename}" if base else None