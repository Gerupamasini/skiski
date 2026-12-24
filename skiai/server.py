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

from . import config, db, jobs, media, ocr, pipeline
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


def _idle(vid: int) -> dict:
    v = _video(vid)
    if v["status"] in ("queued", "running"):
        raise HTTPException(409, "解析中です。終わってから操作してください")
    return v


def _run(rid: int) -> dict:
    if r := db.get_run(rid):
        return r
    raise HTTPException(404, "滑走が見つかりません")


def _tracking(vid: int) -> dict:
    return json.loads((jobs.folder(vid) / "tracks.json").read_text(encoding="utf-8"))


def _free_track(vid: int, track_id: int) -> dict:
    t = next((t for t in _tracking(vid)["tracks"] if t["id"] == track_id), None)
    if t is None:
        raise HTTPException(404, "選んだ人物が見つかりません")
    if any(r["track_id"] == track_id for r in db.runs(vid)):
        raise HTTPException(409, "この人物は別の滑走として登録済みです")
    return jobs.span(t)


def _pose(rid: int):
    """滑走の情報と骨格。再解析で人物が見つからなかった滑走は、全コマ欠損にする。"""
    r = _run(rid)
    _done(r["video_id"])
    if r["track_id"] is None:
        return r, np.zeros((r["end"] - r["start"] + 1, 26, 3), np.float32), None
    with np.load(jobs.folder(r["video_id"]) / "runs" / f"{rid}.npz") as z:
        return r, z["kpts"], str(z["pose_model"])


@app.get("/api/meta")
def meta():
    return {"events": db.EVENTS, "exams": db.EXAMS, "views": db.VIEWS, "rights": db.RIGHTS, "kinds": db.KINDS,
            "keypoints": KEYPOINTS, "skeleton": SKELETON, "min_conf": MIN_CONF, "ocr": ocr.available()}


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
    _idle(vid)
    shutil.rmtree(jobs.folder(vid), ignore_errors=True)
    db.delete(vid)
    return {"ok": True}


@app.post("/api/videos/{vid}/analyze")
def analyze(vid: int):
    """追跡からやり直す。滑走ごとの入力は、同じ人物に引き継ぐ。"""
    _idle(vid)
    jobs.submit(vid, retrack=True)
    return db.get(vid)


@app.get("/api/videos/{vid}/runs")
def list_runs(vid: int):
    _video(vid)
    return db.runs(vid)


@app.get("/api/videos/{vid}/tracks")
def tracks(vid: int):
    """検出した全員の枠。人物の選び直しと、滑走の追加に使う。"""
    _done(vid)
    tr = _tracking(vid)
    return {"cuts": tr["cuts"], "tracks": [{**t, "boxes": np.round(t["boxes"], 1).tolist()} for t in tr["tracks"]]}


@app.post("/api/videos/{vid}/runs")
def add_run(vid: int, track_id: int = Body(embed=True)):
    _done(vid)
    db.save_runs(vid, [_free_track(vid, track_id)])
    jobs.submit(vid)
    return db.get(vid)


@app.post("/api/videos/{vid}/scores")
def read_scores(vid: int):
    """画面に表示された得点を読み、候補として返す。保存はしない。前走など得点を使わない滑走は読まない。"""
    _done(vid)
    try:
        return ocr.read_scores(jobs.folder(vid) / "proxy.mp4", [r for r in db.runs(vid) if r["kind"] in (None, "受験者")])
    except ocr.OcrError as e:
        raise HTTPException(503, str(e)) from None


@app.patch("/api/runs/{rid}")
def edit_run(rid: int, values: dict = Body()):
    _run(rid)
    try:
        values = db.clean(values, db.RUN_FIELDS)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if values:
        db.save_runs(_run(rid)["video_id"], [{"id": rid, **values}])
    return db.get_run(rid)


@app.post("/api/runs/{rid}/track")
def change_track(rid: int, track_id: int = Body(embed=True)):
    """滑走の人物を選び直し、その滑走の骨格だけを解析し直す。"""
    vid = _run(rid)["video_id"]
    _done(vid)
    new = _free_track(vid, track_id)
    for p in (jobs.folder(vid) / "runs").glob(f"{rid}.*"):  # 前の人物の骨格が残らないよう、先に消す
        p.unlink()
    db.save_runs(vid, [{"id": rid, **new}])
    jobs.submit(vid)
    return db.get(vid)


@app.get("/api/runs/{rid}/pose")
def pose(rid: int):
    r, k, model = _pose(rid)
    return {
        "run": r, "model": model, "kpts": np.round(k.astype(float), 2).tolist(),
        "metrics": {n: [None if np.isnan(x) else round(float(x), 1) for x in s] for n, s in frame_metrics(k).items()},
    }


@app.get("/api/runs/{rid}/thumb")
def thumb(rid: int):
    p = jobs.folder(_run(rid)["video_id"]) / "runs" / f"{rid}.jpg"
    if not p.exists():
        raise HTTPException(404, "見本画像がありません")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@app.get("/api/videos/{vid}/file")
def video_file(vid: int):
    _video(vid)
    p = jobs.folder(vid) / "proxy.mp4"
    if not p.exists():
        raise HTTPException(409, "動画を変換中です")
    return FileResponse(p, media_type="video/mp4")


@app.get("/api/runs/{rid}/export")
def export(rid: int):
    r, k, _ = _pose(rid)
    v, d = db.get(r["video_id"]), jobs.folder(r["video_id"])
    out = d / "runs" / f"{rid}.mp4"
    if not out.exists():
        tmp = d / "runs" / f"{rid}.{uuid.uuid4().hex}.mp4"
        try:
            media.write_video(tmp, pipeline.overlay_frames(d / "proxy.mp4", k, r["start"]), v["fps"], (v["width"], v["height"]))
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
    no = [x["id"] for x in db.runs(v["id"])].index(rid) + 1
    return FileResponse(out, media_type="video/mp4", filename=f"{Path(v['name']).stem}_滑走{no}_骨格.mp4")


class WebFiles(StaticFiles):
    """画面のファイル。更新後にブラウザが古い版を使わないよう、毎回サーバーに確認させる。"""

    def file_response(self, *args, **kwargs):
        r = super().file_response(*args, **kwargs)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/", WebFiles(directory=WEB, html=True))
