
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
V4.4 E7/E8 独立验收脚本

测试内容：
1. 使用正式 E7 配置，但不启动真实 DS18B20 读取器。
2. 在隔离 SQLite 中模拟连续三次 55°C。
3. 生成 E7 level=2 的 alert_created 事件。
4. 通过 SensorRunner 消费队列投递 E8。
5. 使用真实 OV5647 摄像头录像。
6. 使用正式 OSS Provider 上传录像。
7. 检查隔离数据库中的媒体记录及上传结果。

不会：
- 修改正式配置。
- 写入正式业务数据库。
- 启动 DS18B20 采样循环。
- 修改正式温度阈值。
- 修改现有业务代码。
- 执行任何 Git 操作。
"""

from __future__ import annotations

import os
import sys
import sqlite3
import tempfile
import traceback

from pathlib import Path
from datetime import datetime, timedelta
from types import SimpleNamespace


# 确保从项目根目录或 scripts 目录启动时均能导入项目模块
PROJECT_ROOT = Path(__file__).resolve().parent.parent

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.chdir(PROJECT_ROOT)


def info(message: str) -> None:
    print(f"[INFO] {message}", flush=True)


def success(message: str) -> None:
    print(f"[PASS] {message}", flush=True)


def fail(message: str) -> None:
    print(f"[FAIL] {message}", flush=True)


def check_oss_environment() -> None:
    """检查 OSS 环境变量是否存在，不输出任何密钥值。"""

    required = (
        "OSS_ACCESS_KEY",
        "OSS_ACCESS_SECRET",
        "OSS_ENDPOINT",
        "OSS_EVIDENCE_BUCKET",
    )

    missing = [
        name
        for name in required
        if not os.environ.get(name)
    ]

    if missing:
        raise RuntimeError(
            "OSS 环境变量缺失：" + ", ".join(missing)
        )

    success("OSS 四项环境变量均已配置（不显示密钥）")


def check_competing_processes() -> None:
    """
    尽量避免测试脚本与正式 EdgeClient / E7E8 runner
    同时占用摄像头。

    这里只检查，不终止任何进程。
    """

    markers = (
        "EdgeClient",
        "edge_client.py",
        "e7e8_runner.py",
    )

    proc_root = Path("/proc")
    conflicts = []

    if not proc_root.exists():
        info("当前系统没有 /proc，跳过进程检查")
        return

    for entry in proc_root.iterdir():

        if not entry.name.isdigit():
            continue

        pid = int(entry.name)

        if pid == os.getpid():
            continue

        try:
            cmdline = (entry / "cmdline").read_bytes()

            command = cmdline.replace(
                b"\x00",
                b" "
            ).decode(
                "utf-8",
                errors="ignore"
            )

        except (OSError, PermissionError):
            continue

        if any(
            marker.lower() in command.lower()
            for marker in markers
        ):
            conflicts.append(
                (pid, command.strip())
            )

    if conflicts:
        details = "\n".join(
            f"PID={pid}: {command}"
            for pid, command in conflicts
        )

        raise RuntimeError(
            "检测到可能占用摄像头的 EdgeClient/E7E8 进程，"
            "为避免硬件冲突，本次测试停止。\n"
            + details
        )

    success(
        "未检测到已知 EdgeClient / e7e8_runner 进程"
    )


class DummyLoop:
    """
    只为 SensorRunner 提供必要接口。

    不读取传感器，不创建 DS18B20 reader，
    不调用 SampledSensorLoop.step()。
    """

    def __init__(
        self,
        sample_period_seconds: float
    ):
        self.cfg = SimpleNamespace(
            sample_period_seconds=sample_period_seconds
        )

    def close(self) -> None:
        pass


def inspect_media_record(
    db_path: Path,
    alert_id: str
):
    """
    从隔离 SQLite 查询 E8 媒体记录。
    不访问正式数据库。
    """

    with sqlite3.connect(str(db_path)) as conn:

        conn.row_factory = sqlite3.Row

        row = conn.execute(
            """
            SELECT
                media_id,
                ref_id,
                status,
                upload_status,
                object_key,
                last_error
            FROM media_evidence
            WHERE ref_id = ?
            ORDER BY rowid DESC
            LIMIT 1
            """,
            (alert_id,),
        ).fetchone()

        return dict(row) if row else None


def main() -> int:

    print()
    print("=" * 60)
    print("V4.4 E7/E8 独立验收测试")
    print("=" * 60)

    camera_service = None
    sensor_runner = None

    runner_closed = False
    temp_context = None

    try:

        # --------------------------------------------------
        # 1. 导入项目模块
        # --------------------------------------------------

        from src.database.db import Database
        from src.sensor.alarm import HighTempAlarm
        from src.sensor.config import load_sensor_config
        from src.sensor.runner import SensorRunner

        from src.camera_service import CameraService

        from src.e7e8_integration import (
            build_shared_recorder
        )

        from src.evidence.recorder import EvidenceRecorder

        from scripts.e7e8_runner import (
            load_e8_config,
            build_uploader,
        )

        success("项目模块导入成功")

        # --------------------------------------------------
        # 2. 安全预检查
        # --------------------------------------------------

        check_oss_environment()
        check_competing_processes()

        # --------------------------------------------------
        # 3. 加载正式配置（只读）
        # --------------------------------------------------

        sensor_cfg = load_sensor_config(
            "config/edge.yaml"
        )

        e8_cfg = load_e8_config(
            "config/edge.yaml"
        )

        if not e8_cfg.enabled:
            raise RuntimeError(
                "E8 配置未启用，停止测试"
            )

        if e8_cfg.record_seconds <= 0:
            raise RuntimeError(
                "E8 record_seconds 配置非法"
            )

        if sensor_cfg.level2_threshold is None:
            raise RuntimeError(
                "E7 未配置二级温度阈值"
            )

        if sensor_cfg.confirm_high_count != 3:
            raise RuntimeError(
                "当前脚本按连续三次输入设计，但正式配置 "
                f"confirm_high_count={sensor_cfg.confirm_high_count}"
            )

        info(
            f"E7 正式阈值："
            f"L1={sensor_cfg.temperature_threshold}°C，"
            f"L2={sensor_cfg.level2_threshold}°C"
        )

        info(
            f"E7 连续确认次数："
            f"{sensor_cfg.confirm_high_count}"
        )

        info(
            f"E8 录像时长：{e8_cfg.record_seconds} 秒，"
            f"分辨率：{e8_cfg.width}x{e8_cfg.height}，"
            f"FPS：{e8_cfg.fps}"
        )

        # --------------------------------------------------
        # 4. 确认 OSS Provider
        # --------------------------------------------------

        uploader = build_uploader(
            "config/storage.yaml"
        )

        if uploader.__class__.__name__ != "OSSStorageProvider":

            raise RuntimeError(
                "当前 storage provider 不是 OSSStorageProvider，"
                f"实际类型：{uploader.__class__.__name__}"
            )

        success(
            "确认使用正式 OSSStorageProvider"
        )

        # --------------------------------------------------
        # 5. 创建独立临时目录和 SQLite
        # --------------------------------------------------

        temp_context = tempfile.TemporaryDirectory(
            prefix="drrm_e7e8_acceptance_"
        )

        temp_root = Path(temp_context.name)

        db_path = temp_root / "acceptance.db"

        media_dir = temp_root / "media"

        media_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        info(
            f"隔离测试目录：{temp_root}"
        )

        db = Database(
            db_path=str(db_path)
        )

        # --------------------------------------------------
        # 6. 模拟 E7：连续三次 55°C
        # --------------------------------------------------

        alarm = HighTempAlarm(
            sensor_cfg,
            db
        )

        base_time = datetime.now().astimezone()

        event = None

        print()
        print("========== E7 模拟温度输入 ==========")

        for index in range(3):

            captured_at = (
                base_time
                + timedelta(seconds=index)
            ).isoformat()

            event = alarm.process(
                temperature=55.0,
                humidity=None,
                captured_at=captured_at,
            )

            info(
                f"第 {index + 1} 次输入：55.0°C，"
                f"事件：{event}"
            )

        if not isinstance(event, dict):

            raise RuntimeError(
                "连续三次 55°C 后没有生成告警事件"
            )

        if event.get("type") != "alert_created":

            raise RuntimeError(
                f"告警事件类型不正确：{event.get('type')}"
            )

        if event.get("level") != 2:

            raise RuntimeError(
                f"告警级别不是二级：{event.get('level')}"
            )

        alert_id = event.get("alert_id")

        if not alert_id:

            raise RuntimeError(
                "E7 告警事件缺少 alert_id"
            )

        success(
            f"E7 二级告警生成成功：{alert_id}"
        )

        # --------------------------------------------------
        # 7. 启动真实摄像头服务
        # --------------------------------------------------

        print()
        print("========== 启动真实 OV5647 摄像头 ==========")

        camera_service = CameraService(
            width=e8_cfg.width,
            height=e8_cfg.height,
            fps=e8_cfg.fps,
        )

        camera_service.start()

        camera_fault = camera_service.fault()

        if camera_fault:

            raise RuntimeError(
                f"CameraService 启动异常：{camera_fault}"
            )

        success(
            f"CameraService 已启动，状态："
            f"{camera_service.state}"
        )

        # 通过项目共享摄像头适配器构造真实录像器
        camera_recorder = build_shared_recorder(
            camera_service,
            e8_cfg,
        )

        # 显式注入真实 CameraRecorder 和 OSS uploader。
        # 不允许 EvidenceRecorder 默认使用 FakeRecorder。

        evidence_recorder = EvidenceRecorder(
            db=db,
            recorder=camera_recorder,
            uploader=uploader,
            record_seconds=e8_cfg.record_seconds,
            tmp_dir=str(media_dir),
        )

        success(
            "E8 已注入真实摄像头录像器和 OSS 上传器"
        )

        # --------------------------------------------------
        # 8. 通过 SensorRunner 消费队列投递 E8
        # --------------------------------------------------

        print()
        print("========== E7 → E8 事件投递 ==========")

        dummy_loop = DummyLoop(
            sensor_cfg.sample_period_seconds
        )

        sensor_runner = SensorRunner(
            loop=dummy_loop,
            recorder=evidence_recorder,
        )

        sensor_runner.start()

        enqueue_result = sensor_runner.enqueue(
            event
        )

        info(
            f"SensorRunner.enqueue 返回："
            f"{enqueue_result}"
        )

        if enqueue_result != "enqueued":

            raise RuntimeError(
                f"E8 事件未成功进入消费队列：{enqueue_result}"
            )

        success(
            "E7 二级告警事件已进入 E8 消费队列"
        )

        # 录像 10 秒 + OSS 上传可能需要较长时间。
        # 不使用 SensorRunner.close() 默认的 5 秒超时。
        # 180 秒内必须确认消费者退出，才允许继续验收。

        print()
        print("========== 等待 E8 录像及 OSS 上传完成 ==========")

        close_ok = sensor_runner.close(
            timeout=180
        )

        if not close_ok:

            raise RuntimeError(
                "SensorRunner 在 180 秒内未能完成关闭，"
                "不能确认 E8 录像和 OSS 上传已经完成"
            )

        runner_closed = True
        sensor_runner = None

        success(
            "E8 消费队列已处理完成，Runner 已安全关闭"
        )

        # --------------------------------------------------
        # 9. 查询隔离数据库中的录像和上传结果
        # --------------------------------------------------

        print()
        print("========== E8 上传验收结果 ==========")

        media = inspect_media_record(
            db_path,
            alert_id
        )

        if media is None:

            raise RuntimeError(
                "隔离数据库中没有找到对应 alert_id 的 "
                "media_evidence"
            )

        for key, value in media.items():

            print(
                f"{key}: {value}"
            )

        if media.get("status") != "success":

            raise RuntimeError(
                f"录像处理状态不是 success："
                f"{media.get('status')}"
            )

        if media.get("upload_status") != "success":

            raise RuntimeError(
                f"OSS 上传状态不是 success："
                f"{media.get('upload_status')}"
            )

        if not media.get("object_key"):

            raise RuntimeError(
                "OSS 上传成功记录缺少 object_key"
            )

        success(
            "E8 录像处理状态：success"
        )

        success(
            "OSS 上传状态：success"
        )

        success(
            f"OSS Object Key：{media['object_key']}"
        )

        # --------------------------------------------------
        # 10. 完成
        # --------------------------------------------------

        print()
        print("=" * 60)
        print("E7/E8 独立验收：通过")
        print("=" * 60)

        print(
            f"E7 告警 ID：{alert_id}"
        )

        print(
            "E7 模拟温度：55.0°C × 3 次"
        )

        print(
            f"E8 录像时长：{e8_cfg.record_seconds} 秒"
        )

        print(
            f"媒体 ID：{media['media_id']}"
        )

        print(
            f"OSS Object Key：{media['object_key']}"
        )

        print()

        print(
            "请登录阿里云 OSS 控制台核对该 Object Key。"
        )

        print(
            "注意：本次是软件模拟温度，"
            "不代表 DS18B20 实际达到 55°C。"
        )

        return 0

    except Exception as exc:

        fail(
            f"{type(exc).__name__}: {exc}"
        )

        traceback.print_exc()

        return 1

    finally:

        # --------------------------------------------------
        # 11. 安全关闭和临时目录清理
        # --------------------------------------------------

        runner_safe_to_close_camera = True

        # 如果前面没有成功关闭 Runner，则在这里再次尝试。
        # 仍然使用 180 秒等待时间。

        if sensor_runner is not None and not runner_closed:

            try:

                runner_closed = sensor_runner.close(
                    timeout=180
                )

                if runner_closed:

                    success(
                        "SensorRunner 已安全关闭"
                    )

                else:

                    runner_safe_to_close_camera = False

                    fail(
                        "SensorRunner 仍未退出，"
                        "为避免中断录像或上传，暂不关闭摄像头"
                    )

            except Exception as exc:

                runner_safe_to_close_camera = False

                print(
                    f"[WARN] SensorRunner 关闭异常：{exc}"
                )

        # 只有 Runner 确认退出后，才关闭共享摄像头。
        # E8CameraAdapter.release() 只释放订阅，
        # CameraService.close() 才负责关闭共享摄像头服务。

        if camera_service is not None:

            if runner_safe_to_close_camera:

                try:

                    camera_service.close()

                    info(
                        "CameraService 已执行关闭"
                    )

                except Exception as exc:

                    print(
                        f"[WARN] CameraService 关闭异常：{exc}"
                    )

            else:

                print(
                    "[WARN] 摄像头资源暂时保留，"
                    "避免影响仍在运行的 E8 消费线程"
                )

        # 只有确认 Runner 不再使用测试目录后才清理。
        # 如果消费者仍在运行，保留临时目录，避免删除其工作文件。

        if temp_context is not None:

            if runner_safe_to_close_camera:

                try:

                    temp_context.cleanup()

                    info(
                        "隔离测试临时目录已清理"
                    )

                except Exception as exc:

                    print(
                        f"[WARN] 临时目录清理异常：{exc}"
                    )

            else:

                print(
                    "[WARN] 为保护仍在运行的 E8 任务，"
                    "暂时保留隔离测试目录"
                )


if __name__ == "__main__":

    raise SystemExit(main())
