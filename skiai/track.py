"""滑走者の追跡。高信頼→低信頼の2段階対応付け(ByteTrackの考え方)に、中心距離と等速予測を加えたもの。"""
from dataclasses import dataclass, field

import cv2
import numpy as np


def iou_matrix(a, b):
    lt, rb = np.maximum(a[:, None, :2], b[None, :, :2]), np.minimum(a[:, None, 2:4], b[None, :, 2:4])
    wh = np.clip(rb - lt, 0, None)
    inter = wh[..., 0] * wh[..., 1]
    area = lambda x: (x[:, 2] - x[:, 0]) * (x[:, 3] - x[:, 1])  # noqa: E731
    return inter / (area(a)[:, None] + area(b)[None] - inter + 1e-9)


def overlaps_any(box, others, thr=0.5):
    """小さい方の枠の半分以上が重なる相手があるか。部分的に隠れた1人が2つの枠で検出された場合の判定用。"""
    if not len(others):
        return False
    o = np.asarray(others)
    wh = np.clip(np.minimum(box[2:4], o[:, 2:4]) - np.maximum(box[:2], o[:, :2]), 0, None)
    small = np.minimum((box[2:4] - box[:2]).prod(), (o[:, 2:4] - o[:, :2]).prod(1))
    return bool((wh.prod(1) / (small + 1e-9) > thr).any())


@dataclass
class Track:
    id: int
    frames: list = field(default_factory=list)
    boxes: list = field(default_factory=list)  # [x1,y1,x2,y2,score]
    vel: np.ndarray = field(default_factory=lambda: np.zeros(2))

    def predict(self, frame):
        b = np.array(self.boxes[-1][:4], float)
        shift = self.vel * min(frame - self.frames[-1], 10)
        return b + np.r_[shift, shift]

    def add(self, frame, box):
        if self.boxes:
            c = lambda b: (np.array(b[:2]) + np.array(b[2:4])) / 2  # noqa: E731
            v = (c(box) - c(self.boxes[-1])) / (frame - self.frames[-1])
            self.vel = 0.6 * self.vel + 0.4 * v
        self.frames.append(frame)
        self.boxes.append([float(x) for x in box])


class Tracker:
    def __init__(self, max_gap=30, high=0.4, low=0.1):
        self.max_gap, self.high, self.low = max_gap, high, low
        self.active, self.done, self._next = [], [], 1

    def cut(self):
        """場面転換。以前の滑走者とは対応付けない。"""
        self.done += self.active
        self.active = []

    def _match(self, tracks, dets, frame):
        if not tracks or not len(dets):
            return [], tracks, dets
        p = np.array([t.predict(frame) for t in tracks])
        size = np.sqrt((p[:, 2] - p[:, 0]) * (p[:, 3] - p[:, 1]))[:, None] + 1e-6
        dsize = np.sqrt((dets[:, 2] - dets[:, 0]) * (dets[:, 3] - dets[:, 1]))[None] + 1e-6
        ctr = lambda x: (x[:, :2] + x[:, 2:4]) / 2  # noqa: E731
        dist = np.linalg.norm(ctr(p)[:, None] - ctr(dets)[None], axis=2) / size
        ratio = np.maximum(size / dsize, dsize / size)
        cost = (1 - iou_matrix(p, dets)) + 0.5 * dist
        cost[(dist > 1.2) | (ratio > 2.0)] = np.inf
        pairs, ut, ud = [], set(range(len(tracks))), set(range(len(dets)))
        for k in np.argsort(cost, axis=None):
            i, j = np.unravel_index(k, cost.shape)
            if not np.isfinite(cost[i, j]):
                break
            if i in ut and j in ud:
                pairs.append((tracks[i], dets[j]))
                ut.discard(i)
                ud.discard(j)
        return pairs, [tracks[i] for i in sorted(ut)], dets[sorted(ud)]

    def update(self, frame, dets, redetect=None):
        """redetect(box)->dets: 見失った滑走者の周辺を拡大して再検出する関数"""
        hi, lo = dets[dets[:, 4] >= self.high], dets[(dets[:, 4] < self.high) & (dets[:, 4] >= self.low)]
        pairs, rest, new = self._match(self.active, hi, frame)
        more, rest, _ = self._match(rest, lo, frame)
        pairs += more
        if redetect:
            for t in sorted(rest, key=lambda t: -len(t.frames))[:2]:
                if len(t.frames) >= 5:
                    got, _, _ = self._match([t], redetect(t.predict(frame)), frame)
                    # 既に他の追跡へ割り当てた人物を二重に使わない
                    if got and all(iou_matrix(got[0][1][None], d[None])[0, 0] < 0.5 for _, d in pairs):
                        pairs += got
        for t, d in pairs:
            t.add(frame, d)
        used = [d for _, d in pairs]
        for d in new:
            if overlaps_any(d, used):
                continue
            used.append(d)
            t = Track(self._next)
            self._next += 1
            t.add(frame, d)
            self.active.append(t)
        self.done += [t for t in self.active if frame - t.frames[-1] > self.max_gap]
        self.active = [t for t in self.active if frame - t.frames[-1] <= self.max_gap]

    def result(self, min_len=10):
        return [t for t in sorted(self.done + self.active, key=lambda t: t.id) if len(t.frames) >= min_len]


def main_track(tracks):
    """主役の自動推定: 大きく・長く映った人物。誤る場合はGUIで選び直せる。"""
    if not tracks:
        return None
    return max(tracks, key=lambda t: sum((b[3] - b[1]) * b[4] for b in t.boxes))


# 滑走とみなす最短の長さと、前後の滑走との重なりの上限(短い方に対する割合)。検定会の動画1本で決めた値。
MIN_RUN_SEC = 8
MAX_OVERLAP = 0.2


def _weight(t):
    return sum((b[3] - b[1]) * b[4] for b in t["boxes"])


def _overlap(a, b):
    """2つの区間(開始, 終了)の重なりの、短い方に対する割合。"""
    n = min(a[1], b[1]) - max(a[0], b[0]) + 1
    return max(n, 0) / (min(a[1] - a[0], b[1] - b[0]) + 1)


def pick_runs(tracks, fps, taken=()):
    """1本の動画に続けて映る滑走を選ぶ。大きく長く映った順に採り、同時に映る他の人は採らない。

    tracks: {"id","frames","boxes"}の列。taken: 採用済みの区間。十分に長いものが1つもなければ主役1人だけを返す。
    """
    out, used = [], list(taken)
    for t in sorted(tracks, key=_weight, reverse=True):
        span = (t["frames"][0], t["frames"][-1])
        if len(t["frames"]) >= MIN_RUN_SEC * fps and all(_overlap(span, u) <= MAX_OVERLAP for u in used):
            out.append(t)
            used.append(span)
    if not used and tracks:
        out = [max(tracks, key=_weight)]
    return sorted(out, key=lambda t: t["frames"][0])


def same_person(old, tracks, thr=0.5):
    """追跡をやり直した後で、以前の軌跡と同じ人物の軌跡を枠の一致で探す。なければNone。"""
    ref = dict(zip(old["frames"], old["boxes"]))
    best, score = None, thr
    for t in tracks:
        pairs = [(ref[f], b) for f, b in zip(t["frames"], t["boxes"]) if f in ref]
        if len(pairs) <= score * len(ref):
            continue
        a, b = (np.array([p[i][:4] for p in pairs], float) for i in (0, 1))
        wh = np.clip(np.minimum(a[:, 2:], b[:, 2:]) - np.maximum(a[:, :2], b[:, :2]), 0, None).prod(1)
        iou = wh / ((a[:, 2:] - a[:, :2]).prod(1) + (b[:, 2:] - b[:, :2]).prod(1) - wh + 1e-9)
        r = (iou >= 0.5).sum() / len(ref)
        if r > score:
            best, score = t, r
    return best


class CutDetector:
    """色ヒストグラムの急変で場面転換を検出する。"""

    def __init__(self, thr=0.5):
        self.thr, self.prev = thr, None

    def __call__(self, img):
        s = cv2.cvtColor(cv2.resize(img, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([s], [0, 1, 2], None, [8, 4, 8], [0, 180, 0, 256, 0, 256])
        h = cv2.normalize(h, None, 1, 0, cv2.NORM_L1)
        cut = self.prev is not None and cv2.compareHist(self.prev, h, cv2.HISTCMP_BHATTACHARYYA) > self.thr
        self.prev = h
        return bool(cut)
