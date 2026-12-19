"""Cloud FastAPI entrypoint for the DRRM dashboard.

This process is intentionally camera-free and model-free. It reuses the
existing WebUI read-only routers and serves the existing static pages.
Live camera endpoints are explicit placeholders until a Pi-to-cloud
streaming channel is added.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for path in (REPO_ROOT, SRC_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from cloud.env import load_env_file

load_env_file(os.environ.get("CLOUD_ENV_FILE", "/etc/drrm-cloud.env"))
os.environ.setdefault("DRRM_DB", str(REPO_ROOT / "data" / "drrm.db"))

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from cloud.camera import PiCameraProxy
from cloud.fan_proxy import FanProxy
from cloud.ingest import OneNetIngestor
from webui import __version__ as webui_version
from webui import api as webui_api
from webui import auth as webui_auth
from webui import server as _webui_server  # initializes the uptime clock; does not start a camera

STATIC_DIR = REPO_ROOT / "webui" / "static"
SCREEN_DIR = REPO_ROOT / "screen" / ".output" / "public"
SCREEN_INDEX = SCREEN_DIR / "index.html"

class _CloudSource:
    label = "cloud"


class _CloudPipeline:
    _source = _CloudSource()

    def stats(self):
        return {
            "seq": 0,
            "frame_count": 0,
            "ok_frames": 0,
            "fallback_frames": 0,
            "fps": 0.0,
            "last_error": "cloud mode: live camera is not connected",
            "source": "cloud",
            "source_online": False,
            "has_frame": False,
        }


class _CloudFrameBus:
    def status(self):
        return {
            "seq": -1,
            "frame_count": 0,
            "ok_frames": 0,
            "fallback_frames": 0,
            "fps": 0.0,
            "last_error": "cloud mode: live camera is not connected",
            "source": "cloud",
            "source_online": False,
            "has_frame": False,
            "put_count": 0,
            "last_ts": None,
            "frame_width": 0,
            "frame_height": 0,
            "jpeg_bytes": 0,
        }


app = FastAPI(
    title="DRRM Cloud",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
)

app.state.framebus = _CloudFrameBus()
app.state.pipeline = _CloudPipeline()
app.state.webui_version = webui_version
_ingestor = OneNetIngestor()
_camera = PiCameraProxy()
_fan = FanProxy(_camera)
app.state.ingestor = _ingestor
app.state.camera_proxy = _camera
app.state.fan_proxy = _fan

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.middleware("http")
async def static_cache_ctl(request: Request, call_next):
    if not request.url.path.startswith("/static/"):
        return await call_next(request)
    response = await call_next(request)
    if response is not None:
        response.headers["Cache-Control"] = "no-cache"
    return response


app.include_router(webui_api.public)


@app.get("/api/system", dependencies=[Depends(webui_auth.require_api)])
def cloud_system(request: Request):
    payload = webui_api.system_overview(request)
    try:
        import sqlite3

        db_path = os.environ.get("DRRM_DB", str(REPO_ROOT / "data" / "drrm.db"))
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT temperature, humidity, device_captured_at "
                "FROM readings ORDER BY device_captured_at DESC LIMIT 1"
            ).fetchone()
        if row is not None:
            payload.setdefault("sensor", {})["latest_reading"] = {
                "temperature": row["temperature"],
                "humidity": row["humidity"],
                "device_captured_at": row["device_captured_at"],
            }
    except Exception:
        pass
    return payload


@app.post("/api/analyze", dependencies=[Depends(webui_auth.require_api)])
async def cloud_analyze(request: Request):
    body = await request.body()
    content_type = request.headers.get("content-type", "application/octet-stream")
    payload = _camera.post_json("/api/analyze", body, content_type)
    if payload is None:
        return JSONResponse({"ok": False, "error": "Pi AI service is unavailable"}, status_code=503)
    if isinstance(payload, dict):
        payload["snapshot_url"] = None
    return payload


@app.post("/api/assistant", dependencies=[Depends(webui_auth.require_api)])
async def cloud_assistant(request: Request):
    body = await request.body()
    content_type = request.headers.get("content-type", "application/octet-stream")
    payload = _camera.post_json("/api/assistant", body, content_type)
    if payload is None:
        return JSONResponse({"ok": False, "error": "Pi assistant service is unavailable"}, status_code=503)
    return payload


@app.get("/api/history", dependencies=[Depends(webui_auth.require_api)])
def cloud_history(request: Request):
    query = request.url.query
    path = "/api/history" + (("?" + query) if query else "")
    payload = _camera.get_json(path)
    if payload is None:
        return {"ok": False, "events": [], "agent_logs": []}
    return payload


@app.get("/snapshots/{filename}", dependencies=[Depends(webui_auth.require_api)])
def cloud_snapshot(filename: str):
    response = _camera.open_response("/snapshots/%s" % filename)
    if response is None:
        return JSONResponse({"ok": False, "error": "snapshot unavailable"}, status_code=404)
    media_type = response.headers.get("Content-Type", "image/jpeg")
    return StreamingResponse(
        _camera.iter_response(response),
        media_type=media_type,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/media", dependencies=[Depends(webui_auth.require_api)])
def cloud_media_list(request: Request):
    query = request.url.query
    path = "/api/media" + (("?" + query) if query else "")
    payload = _camera.get_json(path)
    if payload is None:
        return {"ok": False, "items": [], "meta": {"page": 1, "page_size": 0, "total": 0, "has_more": False}}
    return payload


@app.get("/api/media/{media_id}/file", dependencies=[Depends(webui_auth.require_api)])
def cloud_media_file(media_id: str):
    response = _camera.open_response("/api/media/%s/file" % media_id)
    if response is None:
        return JSONResponse({"ok": False, "error": "media unavailable"}, status_code=404)
    media_type = response.headers.get("Content-Type", "application/octet-stream")
    return StreamingResponse(
        _camera.iter_response(response),
        media_type=media_type,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/media/{media_id}", dependencies=[Depends(webui_auth.require_api)])
def cloud_media_detail(media_id: str):
    payload = _camera.get_json("/api/media/%s" % media_id)
    if payload is None:
        return JSONResponse({"ok": False, "error": "media unavailable"}, status_code=404)
    return payload


@app.get("/api/fan", dependencies=[Depends(webui_auth.require_api)])
def cloud_fan_status():
    return _fan.status()


@app.post("/api/fan", dependencies=[Depends(webui_auth.require_api)])
async def cloud_fan_set(request: Request):
    try:
        data = await request.json()
    except Exception:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("on"), bool):
        return JSONResponse({"ok": False, "error": 'body must be {"on": true|false}'}, status_code=400)
    return JSONResponse(_fan.set_on(data["on"]))


@app.get("/api/frame.jpg", dependencies=[Depends(webui_auth.require_api)])
def cloud_frame_jpg():
    jpeg = _camera.get_bytes("/api/frame.jpg?profile=cloud", timeout=10)
    if not jpeg:
        return JSONResponse({"ok": False, "error": "frame unavailable"}, status_code=503)
    return Response(
        content=jpeg,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


app.include_router(webui_api.protected)


@app.get("/login.html")
def login_page():
    return FileResponse(str(STATIC_DIR / "login.html"))


_PAGE_ROUTES = {
    "/": "index.html",
    "/env": "env.html",
    "/alerts": "alerts.html",
    "/media": "media.html",
    "/ai": "ai.html",
    "/voice": "voice.html",
    "/system": "system.html",
    "/screen": "screen.html",
}

for _path, _name in _PAGE_ROUTES.items():
    def _make_page(name: str = _name):
        def _page():
            return FileResponse(str(STATIC_DIR / name))

        return _page

    app.get(_path, dependencies=[Depends(webui_auth.require_page)])(_make_page())


for _sub in ("_nuxt", "imgs"):
    _dir = SCREEN_DIR / _sub
    if _dir.is_dir():
        app.mount(
            f"/screen-v2/{_sub}",
            StaticFiles(directory=str(_dir)),
            name=f"screen_{_sub}",
        )


@app.get("/screen-v2", dependencies=[Depends(webui_auth.require_page)])
@app.get("/screen-v2/", dependencies=[Depends(webui_auth.require_page)])
def screen_v2_page():
    if SCREEN_INDEX.is_file():
        return FileResponse(str(SCREEN_INDEX))
    return RedirectResponse(url="/env", status_code=302)


@app.get("/screen-v2/favicon.ico")
def screen_v2_favicon():
    favicon = SCREEN_DIR / "favicon.ico"
    if favicon.is_file():
        return FileResponse(str(favicon))
    return JSONResponse({"ok": False, "error": "not found"}, status_code=404)


@app.get("/api/observe", dependencies=[Depends(webui_auth.require_api)])
def observe():
    payload = _camera.observe()
    if payload is not None:
        return payload
    return {
        "ok": False,
        "source": "cloud",
        "camera": {
            "online": False,
            "fault": "cloud mode: live camera is not connected",
        },
        "width": 0,
        "height": 0,
        "ts": None,
        "frame_seq": 0,
        "frame_count": 0,
        "fps": 0.0,
        "persons": [],
        "ranking": [],
        "error": "cloud mode: live camera is not connected",
    }


@app.get("/stream.mjpg", dependencies=[Depends(webui_auth.require_api)])
def stream():
    if _camera.enabled and _camera.observe() is not None:
        return StreamingResponse(
            _camera.stream(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-cache, no-store, max-age=0, must-revalidate",
                "Pragma": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    return JSONResponse(
        {"ok": False, "error": "live stream is unavailable in cloud mode"},
        status_code=503,
    )


@app.get("/api/health")
def health():
    db_path = os.environ.get("DRRM_DB", str(REPO_ROOT / "data" / "drrm.db"))
    return {
        "status": "ok",
        "mode": "cloud",
        "pid": os.getpid(),
        "db_path": db_path,
        "db_exists": Path(db_path).exists(),
        "screen_v2_built": SCREEN_INDEX.is_file(),
        "version": "0.1.0",
        "ingest": _ingestor.status(),
        "camera_proxy": _camera.status(),
    }


@app.get("/favicon.ico")
def favicon():
    icon = STATIC_DIR / "favicon.svg"
    if icon.is_file():
        return FileResponse(str(icon), media_type="image/svg+xml")
    return JSONResponse({"ok": False, "error": "not found"}, status_code=404)


@app.on_event("startup")
def _init_database():
    os.environ.setdefault("DRRM_DB", str(REPO_ROOT / "data" / "drrm.db"))
    from server.s4 import get_db

    get_db()
    _ingestor.start()
    _fan.start()


@app.on_event("shutdown")
def _stop_ingestor():
    _ingestor.stop()
    _fan.stop()


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8081"))
    uvicorn.run("cloud.app:app", host="127.0.0.1", port=port, reload=False)
