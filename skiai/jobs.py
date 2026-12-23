"""解析ジョブ。GPUは1つなので1本ずつ順番に処理する。"""
import json
import logging
import queue
import threading
import time

from . import config, db, media, pipeline
from .track import pick_runs, same_person

_q: queue.Queue = queue.Queue()
log = logging.getLogger("skiai")


def folder(vid: int):
    return config.DATA / "videos" / str(vid)


def submit(vid: int, retrack=False):
    """足りない結果だけを作るジョブを登録する。retrackなら追跡からやり直す。"""
    d = folder(vid)
    db.update(vid, status="queued", progress=0, error=None, stage="待機中")
    if retrack:
        if (d / "tracks.json").exists():  # 入力済みの得点を同じ人物に引き継ぐため、照合が済むまで残す
            (d / "tracks.json").replace(d / "tracks.old.json")
        for p in (d / "runs").glob("*"):
            p.unlink()
    _q.put(vid)


def span(t: dict) -> dict:
    a, b = t["frames"][0], t["frames"][-1]
    return {"track_id": t["id"], "start": a, "end": b, "coverage": len(t["frames"]) / (b - a + 1)}


def sync_runs(vid: int, tracks: list, old: list):
    """追跡結果から滑走の一覧を作る。登録済みの滑走は、枠が一致する同じ人物にだけ引き継ぐ。"""
    v, before = db.get(vid), {t["id"]: t for t in old}
    rows, drop, taken, used = [], [], [], set()
    for r in db.runs(vid):
        o = before.get(r["track_id"])
        t = same_person(o, [t for t in tracks if t["id"] not in used]) if o else None
        if t:
            used.add(t["id"])
            taken.append((t["frames"][0], t["frames"][-1]))
            rows.append({"id": r["id"], **span(t)})
        elif any(r[k] is not None for k in db.RUN_FIELDS):  # 入力した内容は消さない
            rows.append({"id": r["id"], "track_id": None, "coverage": 0})
        else:
            drop.append(r["id"])
    new = [span(t) for t in pick_runs(tracks, v["fps"], taken) if t["id"] not in used]
    if not rows and new:  # 1本1人だった旧版の入力を、当時選ばれていた人物へ移す
        legacy = {k: v[k] for k in db.RUN_FIELDS if k != "note" and v.get(k) is not None}
        for n in new:
            if n["track_id"] == v.get("track_id"):
                n.update(legacy)
            elif "exam" in legacy:  # 検定種別は動画全体の値だったので、全員に移す
                n["exam"] = legacy["exam"]
    db.save_runs(vid, rows + new, drop)


def _progress(vid, lo, hi):
    last = [0.0]

    def f(r):
        if time.monotonic() - last[0] > 0.5:
            last[0] = time.monotonic()
            db.update(vid, progress=round(lo + (hi - lo) * min(r, 1), 3))
    return f


def run(vid: int):
    d = folder(vid)
    proxy, tracks, old = d / "proxy.mp4", d / "tracks.json", d / "tracks.old.json"
    if not proxy.exists():
        db.update(vid, status="running", stage="動画を変換中", progress=0.01)
        tmp = d / "proxy.tmp.mp4"
        m = media.normalize(next(d.glob("original.*")), tmp)
        tmp.replace(proxy)
        db.update(vid, fps=m["fps"], frames=m["frames"], width=m["width"], height=m["height"])
    v = db.get(vid)
    if tracks.exists():
        tr = json.loads(tracks.read_text(encoding="utf-8"))
    else:
        db.update(vid, status="running", stage="滑走者を追跡中", progress=0.05)
        tr = pipeline.track_video(proxy, v["frames"], _progress(vid, 0.05, 0.6))
        tmp = d / "tracks.tmp.json"
        tmp.write_text(json.dumps(tr), encoding="utf-8")
        tmp.replace(tracks)
        db.update(vid, frames=tr["frames"])
    if old.exists() or not v["n_runs"]:
        sync_runs(vid, tr["tracks"], json.loads(old.read_text(encoding="utf-8"))["tracks"] if old.exists() else [])
        old.unlink(missing_ok=True)
    runs = db.runs(vid)
    if not runs:
        raise RuntimeError("滑走者を検出できませんでした")
    db.update(vid, status="running", stage="骨格を解析中", progress=0.6)
    by_id = {t["id"]: t for t in tr["tracks"]}
    todo = [r for r in runs if r["track_id"] is not None and not (d / "runs" / f"{r['id']}.npz").exists()]
    res = pipeline.pose_runs(proxy, [by_id[r["track_id"]] for r in todo], (v["width"], v["height"]), _progress(vid, 0.6, 0.99))
    for r, (k, thumb) in zip(todo, res):
        pipeline.save_run(d / "runs", r["id"], k, thumb)
    for name in ("pose.npz", "overlay.mp4"):  # 1本1人だった旧版の結果
        (d / name).unlink(missing_ok=True)
    db.update(vid, status="done", stage=None, progress=1)


def _loop():
    while True:
        vid = _q.get()
        try:
            if db.get(vid):
                run(vid)
        except Exception as e:  # 1本の失敗で全体を止めない
            log.exception("解析に失敗: %s", vid)
            db.update(vid, status="error", stage=None, error=str(e))


def start():
    """未完了のジョブと、滑走の一覧がない旧版の動画を再投入してから処理を始める。"""
    for v in reversed(db.all_videos()):
        if v["status"] in ("queued", "running") or (v["status"] == "done" and not v["n_runs"]):
            submit(v["id"])
    threading.Thread(target=_loop, daemon=True).start()
