"""解析ジョブ。GPUは1つなので1本ずつ順番に処理する。"""
import json
import logging
import queue
import threading
import time

from . import config, db, media, pipeline

_q: queue.Queue = queue.Queue()
log = logging.getLogger("skiai")


def folder(vid: int):
    return config.DATA / "videos" / str(vid)


def submit(vid: int, track_id: int | None = None):
    db.update(vid, status="queued", progress=0, error=None, stage="待機中")
    _q.put((vid, track_id))


def _progress(vid, lo, hi):
    last = [0.0]

    def f(r):
        if time.monotonic() - last[0] > 0.5:
            last[0] = time.monotonic()
            db.update(vid, progress=round(lo + (hi - lo) * min(r, 1), 3))
    return f


def run(vid: int, track_id: int | None = None):
    d = folder(vid)
    proxy, tracks = d / "proxy.mp4", d / "tracks.json"
    if not proxy.exists():
        db.update(vid, status="running", stage="動画を変換中", progress=0.01)
        tmp = d / "proxy.tmp.mp4"
        m = media.normalize(next(d.glob("original.*")), tmp)
        tmp.replace(proxy)
        db.update(vid, fps=m["fps"], frames=m["frames"], width=m["width"], height=m["height"])
    v = db.get(vid)
    if track_id is None or not tracks.exists():
        db.update(vid, status="running", stage="滑走者を追跡中", progress=0.05)
        tr = pipeline.track_video(proxy, v["frames"], _progress(vid, 0.05, 0.6))
        track_id = tr["main"]
    else:
        tr = json.loads(tracks.read_text(encoding="utf-8"))
    db.update(vid, status="running", stage="骨格を解析中", progress=0.6)
    t = next((t for t in tr["tracks"] if t["id"] == track_id), None)
    if t is None:
        raise RuntimeError("滑走者を検出できませんでした")
    k = pipeline.pose_track(proxy, t, tr["frames"], _progress(vid, 0.6, 0.99))
    pipeline.save(d, tr, track_id, k)
    (d / "overlay.mp4").unlink(missing_ok=True)
    db.update(vid, status="done", stage=None, progress=1, frames=tr["frames"], track_id=track_id,
              coverage=len(t["frames"]) / max(tr["frames"], 1))


def _loop():
    while True:
        vid, track_id = _q.get()
        try:
            if db.get(vid):
                run(vid, track_id)
        except Exception as e:  # 1本の失敗で全体を止めない
            log.exception("解析に失敗: %s", vid)
            db.update(vid, status="error", stage=None, error=str(e))


def start():
    """未完了のジョブを再投入してから処理を始める(途中終了からの再開)。"""
    for v in reversed(db.all_videos()):
        if v["status"] in ("queued", "running"):
            submit(v["id"])
    threading.Thread(target=_loop, daemon=True).start()
