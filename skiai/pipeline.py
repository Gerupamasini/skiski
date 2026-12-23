"""1本の動画の解析: 検出 → 追跡 → 滑走ごとの骨格。"""
from pathlib import Path

import cv2
import numpy as np

from . import config
from .detect import PersonDetector
from .metrics import MIN_CONF
from .pose import SKELETON, PoseEstimator
from .track import CutDetector, Tracker, main_track

_cache = {}


def _model(cls, name):
    if name not in _cache:
        _cache[name] = cls(name)
    return _cache[name]


def read_frames(path, start=0, end=None):
    """start〜end(両端を含む)のフレーム。コマのずれを避けるため、シークせずに読み飛ばす。"""
    cap = cv2.VideoCapture(str(path))
    try:
        for _ in range(start):
            if not cap.grab():
                return
        while end is None or start <= end:
            ok, img = cap.read()
            if not ok:
                return
            yield img
            start += 1
    finally:
        cap.release()


def track_video(path: Path, total: int, progress=lambda r: None):
    det, tr, cut = _model(PersonDetector, config.DETECTOR), Tracker(), CutDetector()
    n, cuts = 0, []
    for n, img in enumerate(read_frames(path), 1):
        i = n - 1
        if cut(img):
            tr.cut()
            cuts.append(i)

        def around(b, img=img):
            c, s = (b[:2] + b[2:4]) / 2, max(b[2] - b[0], b[3] - b[1]) * 2
            return det.in_roi(img, np.r_[c - s, c + s])
        tr.update(i, det(img), around)
        progress(n / max(total, 1))
    tracks = tr.result()
    main = main_track(tracks)
    return {"frames": n, "cuts": cuts, "main": main.id if main else None,
            "tracks": [{"id": t.id, "frames": t.frames, "boxes": t.boxes} for t in tracks]}


def _thumb_frame(t, size):
    """見本画像に使うコマ。画面端で切れていない中で最も大きく映ったコマ。"""
    b = np.array(t["boxes"])
    inside = (b[:, :2] > 2).all(1) & (b[:, 2] < size[0] - 2) & (b[:, 3] < size[1] - 2)
    return t["frames"][int(np.argmax((b[:, 3] - b[:, 1]) * b[:, 4] * np.where(inside, 1, 0.1)))]


def _crop(img, box, side=160):
    x1, y1, x2, y2 = box[:4]
    s = side / (max(x2 - x1, y2 - y1, 1) * 1.2)
    M = np.array([[s, 0, side / 2 - s * (x1 + x2) / 2], [0, s, side / 2 - s * (y1 + y2) / 2]], np.float32)
    return cv2.warpAffine(img, M, (side, side), flags=cv2.INTER_AREA)


def pose_runs(path: Path, tracks: list, size, progress=lambda r: None):
    """動画を1回だけ読み、各軌跡の (骨格(T,26,3), 見本画像) を返す。

    骨格は軌跡の最初のコマから最後のコマまで。映っていないコマは信頼度0。
    """
    if not tracks:
        return []
    pose = _model(PoseEstimator, config.POSE)
    out = [np.zeros((t["frames"][-1] - t["frames"][0] + 1, 26, 3), np.float32) for t in tracks]
    thumbs, at = [None] * len(tracks), [_thumb_frame(t, size) for t in tracks]
    todo = {}
    for j, t in enumerate(tracks):
        for f, b in zip(t["frames"], t["boxes"]):
            todo.setdefault(f, []).append((j, b))
    first, last = min(todo), max(todo)
    for i, img in enumerate(read_frames(path, first, last), first):
        for j, b in todo.get(i, ()):
            out[j][i - tracks[j]["frames"][0]] = pose(img, b)
            if i == at[j]:
                thumbs[j] = _crop(img, b)
        progress((i - first + 1) / (last - first + 1))
    return list(zip(out, thumbs))


def save_run(folder: Path, run_id: int, kpts, thumb):
    folder.mkdir(parents=True, exist_ok=True)
    if thumb is not None:  # cv2.imwriteは日本語を含むパスで失敗するため、自分で書き込む
        (folder / f"{run_id}.jpg").write_bytes(cv2.imencode(".jpg", thumb)[1].tobytes())
    tmp = folder / f"{run_id}.tmp.npz"
    np.savez_compressed(tmp, kpts=kpts, pose_model=config.POSE, detector=config.DETECTOR)
    tmp.replace(folder / f"{run_id}.npz")


def draw(img, k, min_conf=MIN_CONF):
    th = max(2, img.shape[0] // 400)
    for a, b in SKELETON:
        if min(k[a, 2], k[b, 2]) >= min_conf:
            cv2.line(img, tuple(int(v) for v in k[a, :2]), tuple(int(v) for v in k[b, :2]), (60, 200, 255), th, cv2.LINE_AA)
    for x, y, c in k:
        if c >= min_conf:
            cv2.circle(img, (int(x), int(y)), th + 1, (255, 120, 30), -1, cv2.LINE_AA)
    return img


def overlay_frames(path: Path, kpts, start=0):
    for i, img in enumerate(read_frames(path, start, start + len(kpts) - 1)):
        yield draw(img, kpts[i])
