#!/usr/bin/env python3
"""webui_deploy_metrics.py — M5 真机部署性能/温度实测采集器（webui 运行期间）。

用法（webui 进程运行后）：
    venv/bin/python scripts/webui_deploy_metrics.py \
        --base-url http://127.0.0.1:8081 --password 123456 \
        --interval 10 --duration 180 --out test_results/performance_webui_20261128

每 interval 秒：
  1. POST /api/login 取会话（幂等，失败即退出）；
  2. GET  /api/system 解析 pipeline(fps/ok/fallback) + framebus(seq/put_count/jpeg_bytes)
     + db 计数 + sensor 最新读数；
  3. vcgencmd measure_temp 采样核心温度；
  4. 按 /api/system 返回 pid 采集该进程 RSS（ps -o rss= -p）。

结束时写 two CSV（samples.csv 全量 + summary.txt 汇总）到 --out 目录。

依赖：仅 Python 标准库（urllib / csv / json）。
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOST_TEMP_CMD = ["vcgencmd", "measure_temp"]


def _parse_temp(raw: str) -> float | None:
    """vcgencmd measure_temp -> "temp=54.9'C" -> 54.9 (None 解析失败)。"""
    if not raw:
        return None
    try:
        return float(raw.strip().split("=")[1].replace("'C", ""))
    except (IndexError, ValueError):
        return None


def _read_pid_cmd(pid: int) -> float | None:
    """取进程 RSS (KiB)；读 /proc 失败返回 None。"""
    try:
        line = Path(f"/proc/{pid}/statm").read_text().split()
        pages = int(line[1])
        return pages * 4.0  # 4KB/page (ARM64/Linux)
    except (OSError, ValueError, IndexError):
        return None


def _run_host_temp() -> float | None:
    try:
        out = subprocess.run(HOST_TEMP_CMD, capture_output=True, text=True,
                             timeout=5)
    except Exception:  # noqa: BLE001
        return None
    if out.returncode != 0:
        return None
    return _parse_temp(out.stdout)


def _http_json(method: str, url: str, *, data: object | None = None,
               cookie: str | None = None, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(url, method=method)
    req.add_header("Accept", "application/json")
    if cookie:
        req.add_header("Cookie", cookie)
    if data is not None:
        req.add_header("Content-Type", "application/json")
        req.data = json.dumps(data).encode("utf-8")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
        return json.loads(body or b"{}")
    except urllib.error.HTTPError as exc:
        return {"__http_error__": exc.code, "body": exc.read().decode("utf-8", "replace")}


def _extract_session(base: str, password: str) -> str:
    """POST /api/login 并抓取响应 set-cookie，返回 'drrm_session=<token>'。"""
    req = urllib.request.Request(f"{base}/api/login", method="POST")
    req.add_header("Content-Type", "application/json")
    req.data = json.dumps({"password": password}).encode("utf-8")
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            resp.read()
            cookie = resp.headers.get("Set-Cookie", "")
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise SystemExit(f"登录请求异常: {exc.code} {exc.read()[:200]}")
        raise SystemExit("密码错误（HTTP 401）")
    for chunk in cookie.split(";"):
        chunk = chunk.strip()
        if chunk.startswith("drrm_session="):
            return chunk
    raise SystemExit("登录响应未带会话 cookie")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-url", default="http://127.0.0.1:8081")
    ap.add_argument("--password", default="123456")
    ap.add_argument("--interval", type=float, default=10.0, help="采样间隔秒")
    ap.add_argument("--duration", type=float, default=180.0, help="总时长秒")
    ap.add_argument("--out", default="test_results/performance_webui_20261128")
    args = ap.parse_args()

    base = args.base_url.rstrip("/")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    cookie = _extract_session(base, args.password)
    print(f"[i] 登录成功，开始采集 {args.duration:.0f}s / 每 {args.interval:.0f}s → {out_dir}")

    rows: list[dict] = []
    start = time.monotonic()
    deadline = start + args.duration
    n = 0
    while time.monotonic() < deadline:
        ts_mono = time.monotonic() - start
        sysinfo = _http_json("GET", f"{base}/api/system", cookie=cookie)
        if "__http_error__" in sysinfo:
            print(f"  [{ts_mono:6.0f}s] /api/system HTTP {sysinfo['__http_error__']} — 停止")
            break

        pip = sysinfo.get("pipeline") or {}
        fb = sysinfo.get("framebus") or {}
        db = sysinfo.get("db") or {}
        sens = sysinfo.get("sensor") or {}
        latest = (sens.get("latest_reading") or {})

        sample = {
            "t_mono_s": round(ts_mono, 1),
            "iso": time.strftime("%H:%M:%S"),
            "fps": pip.get("fps"),
            "frame_count": pip.get("frame_count"),
            "ok_frames": pip.get("ok_frames"),
            "fallback_frames": pip.get("fallback_frames"),
            "source_online": pip.get("source_online"),
            "last_error": pip.get("last_error"),
            "put_count": fb.get("put_count"),
            "seq": fb.get("seq"),
            "jpeg_bytes": fb.get("jpeg_bytes"),
            "host_temp_c": _run_host_temp(),
            "pipeline_rss_mb": None,
            "db_events": db.get("events"),
            "db_agent_logs": db.get("agent_logs"),
            "db_sensor_alerts": db.get("sensor_alerts"),
            "db_readings": db.get("readings"),
            "sensor_temp_c": latest.get("temperature"),
            "sensor_humidity": latest.get("humidity"),
        }
        pid = sysinfo.get("pid")
        if isinstance(pid, int):
            rss_kb = _read_pid_cmd(pid)
            sample["pipeline_rss_mb"] = (rss_kb / 1024) if rss_kb is not None else None

        rows.append(sample)
        n += 1
        rss_txt = f"{sample['pipeline_rss_mb']:.0f}MB" if sample['pipeline_rss_mb'] is not None else "?"
        print(f"  [{ts_mono:6.0f}s] fps={sample['fps']} ok={sample['ok_frames']} "
              f"fb.put={sample['put_count']} temp={sample['host_temp_c']}°C rss={rss_txt}")

        if n > 1:
            time.sleep(args.interval)
        else:
            time.sleep(min(2.0, args.interval))

    # ---- 落盘 ----
    fields = ("t_mono_s", "iso", "fps", "frame_count", "ok_frames", "fallback_frames",
              "source_online", "last_error", "put_count", "seq", "jpeg_bytes",
              "host_temp_c", "pipeline_rss_mb", "db_events", "db_agent_logs",
              "db_sensor_alerts", "db_readings", "sensor_temp_c", "sensor_humidity")
    csv_path = out_dir / "samples.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    def _avg_nonnull(key: str) -> float | None:
        vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
        return round(sum(vals) / len(vals), 2) if vals else None

    ok0 = rows[0].get("ok_frames") if rows else None
    ok1 = rows[-1].get("ok_frames") if rows else None
    put0 = rows[0].get("put_count") if rows else None
    put1 = rows[-1].get("put_count") if rows else None
    d_ok = (ok1 - ok0) if (isinstance(ok0, int) and isinstance(ok1, int)) else None
    d_put = (put1 - put0) if (isinstance(put0, int) and isinstance(put1, int)) else None
    temps = [r["host_temp_c"] for r in rows if isinstance(r.get("host_temp_c"), float)]
    durs = (rows[-1]["t_mono_s"] - rows[0]["t_mono_s"]) if len(rows) > 1 else 0.0

    summary = {
        "samples": len(rows),
        "duration_s": round(durs, 1),
        "avg_fps": _avg_nonnull("fps"),
        "delta_ok_frames": d_ok,
        "delta_framehub_put": d_put,
        "implied_fps": (d_put / durs) if (durs and isinstance(d_put, int)) else None,
        "temp_min_c": min(temps) if temps else None,
        "temp_max_c": max(temps) if temps else None,
        "temp_latest_c": temps[-1] if temps else None,
        "rss_min_mb": min((r["pipeline_rss_mb"] for r in rows if isinstance(r.get("pipeline_rss_mb"), float)), default=None),
        "rss_max_mb": max((r["pipeline_rss_mb"] for r in rows if isinstance(r.get("pipeline_rss_mb"), float)), default=None),
        "source_online": rows[-1].get("source_online") if rows else None,
        "last_error": rows[-1].get("last_error") if rows else None,
        "sensor_temp_c": rows[-1].get("sensor_temp_c") if rows else None,
        "base_url": base,
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n===== 汇总 =====")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nCSV: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())