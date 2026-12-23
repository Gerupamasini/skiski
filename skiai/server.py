"""ローカルWebアプリ。既定ではこのPCからのみ接続できる。"""
import json
import shutil
import sqlite3
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import Body, FastAPI, HTTPException, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, jobs, media, pipeline
from .metrics import MIN_CONF, frame_metrics
from .pose import KEYPOINTS, SKELETON

WEB = Path(__file__).parent / "web"
SUFFIXES = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".mts", ".webm"}


@asynccontextmanager
async def lifespan(_):
    jobs.start()
    yield


app = FastAPI(title="スキー検定AI", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


def _video(vid: int) -> dict:
    if v := db.get(vid):
        return v
    raise HTTPException(404, "動画が見つかりません")


def _done(vid: int) -> dict:
    v = _video(vid)
    if v["status"] != "done":
        raise HTTPException(409, "解析が完了していません")
    return v


@app.get("/api/meta")
def meta():
    return {"events": db.EVENTS, "exams": db.EXAMS, "views": db.VIEWS, "rights": db.RIGHTS,
            "keypoints": KEYPOINTS, "skeleton": SKELETON, "min_conf": MIN_CONF}


@app.get("/api/videos")
def list_videos():
    return db.all_videos()


@app.post("/api/videos")
def upload(file: UploadFile):
    name = Path((file.filename or "video").replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if suffix not in SUFFIXES:
        raise HTTPException(400, f"対応していない形式です: {suffix or name}")
    tmp = config.DATA / "tmp" / f"{uuid.uuid4().hex}{suffix}"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(tmp, "wb") as f:
            shutil.copyfileobj(file.file, f, 1 << 20)
        try:
            m = media.info(tmp)
            if m["frames"] == 0 or m["width"] == 0:
                raise media.MediaError("映像が含まれていません")
        except media.MediaError as e:
            raise HTTPException(400, str(e)) from None
        h = media.sha256(tmp)
        try:
            with db.connect() as c:
                vid = c.execute("INSERT INTO videos(name, sha256) VALUES(?,?)", (name, h)).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "同じ動画が登録済みです") from None
        d = jobs.folder(vid)
        d.mkdir(parents=True, exist_ok=True)
        tmp.replace(d / f"original{suffix}")
    finally:
        tmp.unlink(missing_ok=True)
    jobs.submit(vid)
    return db.get(vid)


@app.get("/api/videos/{vid}")
def get_video(vid: int):
    return _video(vid)


@app.patch("/api/videos/{vid}")
def edit(vid: int, values: dict = Body()):
    _video(vid)
    try:
        values = db.clean(values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if values:
        db.update(vid, **values)
    return db.get(vid)


@app.delete("/api/videos/{vid}")
def delete(vid: int):
    if _video(vid)["status"] in ("queued", "running"):
        raise HTTPException(409, "解析中の動画は削除できません")
    shutil.rmtree(jobs.folder(vid), ignore_errors=True)
    with db.connect() as c:
        c.execute("DELETE FROM videos WHERE id=?", (vid,))
    return {"ok": True}


@app.post("/api/videos/{vid}/analyze")
def analyze(vid: int, track_id: int | None = Body(None, embed=True)):
    if _video(vid)["status"] in ("queued", "running"):
        raise HTTPException(409, "すでに解析中です")
    jobs.submit(vid, track_id)
    return db.get(vid)


@app.get("/api/videos/{vid}/pose")
def pose(vid: int):
    v, d = _done(vid), jobs.folder(vid)
    with np.load(d / "pose.npz") as z:
        k, model = z["kpts"], str(z["pose_model"])
    tr = json.loads((d / "tracks.json").read_text(encoding="utf-8"))
    return {
        "fps": v["fps"], "model": model, "track_id": v["track_id"], "cuts": tr["cuts"],
        "tracks": [{**t, "boxes": np.round(t["boxes"], 1).tolist()} for t in tr["tracks"]],
        "kpts": np.round(k.astype(float), 2).tolist(),
        "metrics": {n: [None if np.isnan(x) else round(float(x), 1) for x in s] for n, s in frame_metrics(k).items()},
    }


@app.get("/api/videos/{vid}/file")
def video_file(vid: int):
    _video(vid)
    p = jobs.folder(vid) / "proxy.mp4"
    if not p.exists():
        raise HTTPException(409, "動画を変換中です")
    return FileResponse(p, media_type="video/mp4")


@app.get("/api/videos/{vid}/export")
def export(vid: int):
    v, d = _done(vid), jobs.folder(vid)
    out = d / "overlay.mp4"
    if not out.exists():
        with np.load(d / "pose.npz") as z:
            k = z["kpts"]
        tmp = d / f"overlay.{uuid.uuid4().hex}.mp4"
        try:
            media.write_video(tmp, pipeline.overlay_frames(d / "proxy.mp4", k), v["fps"], (v["width"], v["height"]))
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
    return FileResponse(out, media_type="video/mp4", filename=f"{Path(v['name']).stem}_骨格.mp4")


app.mount("/", StaticFiles(directory=WEB, html=True))
