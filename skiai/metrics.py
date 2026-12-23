"""フレームごとの角度。すべて『画面上の見かけの角度』で、実際の3次元角度ではない。"""
import numpy as np

from .pose import KP

# Ski2DPoseの200枚で決めた値。膝は0.5未満だと90%点の誤差が26°を超えるため厳しくする。
MIN_CONF = 0.4
KNEE_CONF = 0.5


def _pt(k, *names, min_conf):
    """複数点の中点。信頼度が低い点があれば欠損(NaN)にする。"""
    p = k[:, [KP[n] for n in names]]
    out = p[..., :2].mean(1).astype(float)
    out[(p[..., 2] < min_conf).any(1)] = np.nan
    return out


def _joint(a, b, c):
    u, v = a - b, c - b
    cos = (u * v).sum(1) / (np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1) + 1e-9)
    return np.degrees(np.arccos(np.clip(cos, -1, 1)))


def _tilt(a, b):
    """点a→bの線の水平からの傾き(-90〜90度)。"""
    d = b - a
    t = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
    return (t + 90) % 180 - 90


def frame_metrics(k: np.ndarray, min_conf=MIN_CONF, knee_conf=KNEE_CONF) -> dict[str, np.ndarray]:
    """k: (T,26,3)。値が得られないフレームはNaN。"""
    P = lambda *n: _pt(k, *n, min_conf=min_conf)  # noqa: E731
    N = lambda *n: _pt(k, *n, min_conf=knee_conf)  # noqa: E731
    d = P("neck") - P("left_ankle", "right_ankle")
    return {
        "lean": np.degrees(np.arctan2(d[:, 0], -d[:, 1])),
        "knee_left": _joint(N("left_hip"), N("left_knee"), N("left_ankle")),
        "knee_right": _joint(N("right_hip"), N("right_knee"), N("right_ankle")),
        "shoulder_tilt": _tilt(P("right_shoulder"), P("left_shoulder")),
        "hip_tilt": _tilt(P("right_hip"), P("left_hip")),
    }
