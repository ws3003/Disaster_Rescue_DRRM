"""webui/sensor_runner.py — D1 扩展：E7 真实采样接入 webui 单进程。

复用项目既有 E7 链路（src.sensor），把真实 DS18B20 读数写入 data/drrm.db
（与 webui 查询同库），环境数据页即变为实时：
    采样循环(SampledSensorLoop) → 告警状态机(HighTempAlarm) → readings/sensor_alerts

装配说明：
- 使用 `build_runner` / `build_sensor_reader` / `load_sensor_config` 组合装配，
  不复制第二套采样实现，也不走 `create_storage`（不接 aliyun OSS / 不做 E8 取证上传，
  FakeRecorder + uploader=None，与“Web UI 只做监测展示”的定位一致；E8 录像仍属 EdgeClient）。
- 红线：纯新增，不改动 src/ 任何文件；任何原因启动失败 → 返回 None，
  webui 以“无采样”模式继续运行，绝不让传感器问题拖垮 UI。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

_LOGGER = logging.getLogger("webui.sensor")


def _sampling_guard(runner: Any) -> Callable[[], None]:
    """守护线程目标：跑 SensorRunner.run() 采样主循环；异常只记录不拖垮进程。

    注意：SensorRunner.start() 只启动"消费者线程"；真正逐拍采样在 run() 里，
    须由调用方开线程运行（与 src.e7e8_integration.EdgeE7E8.start 同模式）。
    """

    def _looper() -> None:
        try:
            runner.run(steps_per_cycle=1)
        except Exception as exc:  # noqa: BLE001 —— 采样异常不得杀死 webui 进程
            _LOGGER.exception("E7 采样循环异常退出（webui 继续运行，无采样）: %s", exc)

    return _looper


def _read_dht11_config(config_path: str) -> "tuple[Optional[int], int]":
    """从 edge.yaml 的 sensor: 段读取可选 DHT11 配置（load_sensor_config 会忽略未知键）。

    返回 (dht11_pin, dht11_retry_count)；dht11_pin 非正整数 → 返回 (None, retry)。
    纯新增字段，不影响既有 ds18b20 主配置解析。
    """
    pin: Optional[int] = None
    retry = 3
    try:
        import yaml as _yaml
        with open(config_path, "r", encoding="utf-8") as fh:
            raw = _yaml.safe_load(fh) or {}
        sec = raw.get("sensor", {}) or {}
        v = sec.get("dht11_pin")
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            pin = v
        r = sec.get("dht11_retry_count")
        if isinstance(r, int) and not isinstance(r, bool) and r >= 0:
            retry = r
    except Exception as exc:  # noqa: BLE001 —— 配置读取失败按“未接 DHT11”处理
        _LOGGER.warning("读取 dht11 配置失败（按 DS18B20 单传感器继续）: %s", exc)
    return pin, retry


def _build_composite_reader(cfg: Any, dht11_pin: int, dht11_retry: int) -> Any:
    """DS18B20(温度主) + DHT11(湿度次) 组合读取器（webui 纯新增，不改 src/）。

    一次返回合成 Reading：温度来自 DS18B20，湿度来自 DHT11。
    - DS18B20 失败 → 整条读数失败（温度是主路径，沿用既有告警语义）；
    - DHT11 失败只丢湿度 → 返回 humidity=None，不拖垮温度采样（同 DS18B20 单传感器行）。
    实现复用 src.sensor 的 DS18B20Reader / DHT11Reader / validate.build_reading。
    """
    from src.sensor.dht11_reader import DHT11Reader
    from src.sensor.ds18b20_reader import DEFAULT_W1_DIR, DS18B20Reader
    from src.sensor.validate import build_reading

    ds = DS18B20Reader(
        device_dir=cfg.device_dir or str(DEFAULT_W1_DIR),
        device_id=cfg.device_id,
    )

    # adafruit_dht 需要 board.Pin 对象（pin.id），int 直接传会 AttributeError；
    # 用 driver_factory 做 BCM 编号 → board.Dx 的映射（board 模块已确认可用）。
    # use_pulseio=False：强制位序（DigitalInOut+time.sleep µs）而非 PulseIn。
    # 实测在树莓派 5 + libgpiod 上 PulseIn 位序采样太紧，DHT11 常取不到脉冲。
    def _dht_factory():
        import adafruit_dht
        import board
        return adafruit_dht.DHT11(getattr(board, f"D{dht11_pin}"), use_pulseio=False)

    # DHT11 数据率上限 ~1Hz：两次读取必须间隔 >=1.1s，连发瞬时重试必然失败。
    # 因此这里用 retry_count=0 的“单次读”，由外层按 1.1s 间隔重试——
    # 实测（webui 感知满负荷 ~200% CPU 同时）10/10 成功读到合理值。
    _DHT_GAP = 1.1
    dht = DHT11Reader(driver_factory=_dht_factory, retry_count=0)
    _last_warn = {"ts": 0.0}
    _attempts = int(dht11_retry) + 1

    class _CompositeReader:
        def read(self, now: Callable[[], str] | None = None) -> Any:
            t = ds.read(now=now)          # DS18B20 温度失败 → 整条失败（主路径）
            hum: Optional[float] = None
            for attempt in range(_attempts):
                try:
                    hr = dht.read(now=now)
                    hum = hr.humidity_pct  # Driver 返回合法样本即计为成功
                    break
                except Exception as exc:   # noqa: BLE001 —— DHT11 失败只丢湿度
                    if attempt == _attempts - 1:
                        now_s = time.monotonic()
                        if now_s - _last_warn["ts"] > 300.0:  # 限流：5 分钟一条告警
                            _last_warn["ts"] = now_s
                            _LOGGER.warning(
                                "DHT11 湿度读取失败（仅丢湿度，温度不受影响）: %s", exc)
                    else:
                        time.sleep(_DHT_GAP)   # 尊重 1Hz 数据率
            return build_reading(t.temperature_c, hum, t.captured_at)

        def close(self) -> None:          # 兼容 SensorRunner 关闭路径
            try:
                ds.close()
            except Exception:              # noqa: BLE001
                pass
            try:
                dht.close()
            except Exception:              # noqa: BLE001
                pass

    return _CompositeReader()


def start_sensor_sampling(
    config_path: str,
    *,
    db_path: str = "data/drrm.db",
) -> Optional[Any]:
    """启动 E7 采样（DS18B20 温度 + 可选 DHT11 湿度），返回已 start 的 SensorRunner；失败返回 None。

    config_path: config/edge.yaml（含 sensor: 段，reader=ds18b20 + device_id +
                 可选 dht11_pin/dht11_retry_count）。
    """
    try:
        from src.database.db import Database
        from src.sensor.config import load_sensor_config
        from src.sensor.runner import build_runner, build_sensor_reader

        cfg = load_sensor_config(config_path)
        db = Database(db_path=db_path)
        dht11_pin, dht11_retry = _read_dht11_config(config_path)
        if dht11_pin is not None:
            reader = _build_composite_reader(cfg, dht11_pin, dht11_retry)
            _LOGGER.info("传感器组合读取器：DS18B20(温度) + DHT11(湿度 pin=GPIO%d)", dht11_pin)
        else:
            reader = build_sensor_reader(cfg)               # 纯 DS18B20 One-Wire 温度
        runner = build_runner(cfg, db=db, reader=reader)  # FakeRecorder + 不上传
        # 采样主循环：建立守护线程跑 runner.run()（内部会启动消费者线程）
        threading.Thread(
            target=_sampling_guard(runner),
            daemon=True,
            name="webui-e7-sampler",
        ).start()
        _LOGGER.info(
            "E7 采样已启动: reader=%s device=%s dht11_pin=%s sample_every=%.0fs",
            cfg.reader, cfg.device_id, dht11_pin, cfg.sample_period_seconds,
        )
        return runner
    except Exception as exc:  # noqa: BLE001 —— 传感器问题决不影响 webui 本体
        _LOGGER.warning("E7 采样启动失败（webui 继续运行，暂无采样）: %s", exc)
        return None


def stop_sensor_sampling(runner: Optional[Any]) -> None:
    """优雅关闭采样；超时/异常不抛出（webui 退出流程忽略传感器侧问题）。"""
    if runner is None:
        return
    try:
        ok = runner.close(timeout=5.0)
        if not ok:
            _LOGGER.warning("E7 采样关闭超时（忽略）")
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("E7 采样关闭异常（忽略）: %s", exc)