"""1本の動画の解析: 検出 → 追跡 → 対象者の骨格。"""
import json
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


def read_frames(path):
    cap = cv2.VideoCapture(str(path))
    try:
        while True:
            ok, img = cap.read()
            if not ok:
                return
            yield img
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


def pose_track(path: Path, track: dict, n_frames: int, progress=lambda r: None):
    """選ばれた人物の骨格 (T,26,3)。映っていないフレームは信頼度0。"""
    pose = _model(PoseEstimator, config.POSE)
    out = np.zeros((n_frames, 26, 3), np.float32)
    boxes = dict(zip(track["frames"], track["boxes"]))
    for i, img in enumerate(read_frames(path)):
        if i in boxes and i < n_frames:
            out[i] = pose(img, boxes[i])
        progress((i + 1) / max(n_frames, 1))
    return out


def save(folder: Path, tracking: dict, track_id, kpts):
    (folder / "tracks.json").write_text(json.dumps(tracking), encoding="utf-8")
    np.savez_compressed(folder / "pose.npz", kpts=kpts, track_id=track_id or 0,
                        pose_model=config.POSE, detector=config.DETECTOR)


def draw(img, k, min_conf=MIN_CONF):
    th = max(2, img.shape[0] // 400)
    for a, b in SKELETON:
        if min(k[a, 2], k[b, 2]) >= min_conf:
            cv2.line(img, tuple(int(v) for v in k[a, :2]), tuple(int(v) for v in k[b, :2]), (60, 200, 255), th, cv2.LINE_AA)
    for x, y, c in k:
        if c >= min_conf:
            cv2.circle(img, (int(x), int(y)), th + 1, (255, 120, 30), -1, cv2.LINE_AA)
    return img


def overlay_frames(path: Path, kpts):
    for i, img in enumerate(read_frames(path)):
        yield draw(img, kpts[i]) if i < len(kpts) else img
