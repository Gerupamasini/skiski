"""Ski2DPose(EPFL)の人手注釈に対する検出・骨格の誤差を実測する。

使い方: python scripts/eval_ski2dpose.py <データセットのフォルダ> --pose rtmpose_m --n 300
"""
import argparse
import json
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skiai.detect import PersonDetector  # noqa: E402
from skiai.pose import KP, PoseEstimator  # noqa: E402

GT = ["head", "neck", "shoulder_right", "elbow_right", "hand_right", "pole_basket_right", "shoulder_left",
      "elbow_left", "hand_left", "pole_basket_left", "hip_right", "knee_right", "ankle_right", "hip_left",
      "knee_left", "ankle_left", "ski_tip_right", "toes_right", "heel_right", "ski_tail_right", "ski_tip_left",
      "toes_left", "heel_left", "ski_tail_left"]
G = {n: i for i, n in enumerate(GT)}
PAIRS = {"neck": "neck"} | {f"{a}_{s}": f"{s}_{b}" for s in ("right", "left") for a, b in [
    ("shoulder", "shoulder"), ("elbow", "elbow"), ("hand", "wrist"), ("hip", "hip"), ("knee", "knee"),
    ("ankle", "ankle"), ("toes", "big_toe"), ("heel", "heel")]}
BODY = [i for n, i in G.items() if not n.startswith(("ski", "pole"))]


def angle(a, b, c):
    u, v = a - b, c - b
    return np.degrees(np.arccos(np.clip(u @ v / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-9), -1, 1)))


def lean(top, foot):
    d = top - foot
    return np.degrees(np.arctan2(d[0], -d[1]))


def iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    i = max(w, 0) * max(h, 0)
    return i / ((a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - i + 1e-9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--pose", default="rtmpose_m")
    ap.add_argument("--n", type=int, default=300)
    a = ap.parse_args()
    labels = json.loads((a.root / "ski2dpose_labels.json").read_text())
    items = [(v, s, i, x) for v, d in labels.items() for s, e in d.items() for i, x in e.items()]
    random.Random(0).shuffle(items)
    det, pose = PersonDetector(), PoseEstimator(a.pose)
    err, miss, swap, n = {k: [] for k in PAIRS}, 0, 0, 0
    dl, dk, cl, ck, t = [], [], [], [], 0.0
    for v, s, i, x in items[: a.n]:
        img = cv2.imread(str(a.root / "Images_webp" / v / s / f"{i}.webp"))
        g = np.array(x["annotation"], float)
        g[:, :2] *= [img.shape[1], img.shape[0]]
        b = g[BODY, :2]
        gb = np.r_[b.min(0), b.max(0)]
        n += 1
        d = det(img)
        o = [iou(q, gb) for q in d]
        if not o or max(o) < 0.3:
            miss += 1
            continue
        t0 = time.perf_counter()
        p = pose(img, d[int(np.argmax(o))])
        t += time.perf_counter() - t0
        size = np.linalg.norm(g[G["neck"], :2] - g[[G["hip_right"], G["hip_left"]], :2].mean(0)) + 1e-6
        for k, m in PAIRS.items():
            if g[G[k], 2]:
                err[k].append(np.linalg.norm(p[KP[m], :2] - g[G[k], :2]) / size)
        P, Q = (lambda m: p[KP[m], :2]), (lambda m: g[G[m], :2])
        same = np.linalg.norm(P("right_knee")-Q("knee_right")) + np.linalg.norm(P("left_knee")-Q("knee_left"))
        cross = np.linalg.norm(P("right_knee")-Q("knee_left")) + np.linalg.norm(P("left_knee")-Q("knee_right"))
        swap += cross < same
        e = lean(P("neck"), (P("left_ankle")+P("right_ankle"))/2) - lean(Q("neck"), (Q("ankle_left")+Q("ankle_right"))/2)
        dl.append((e + 180) % 360 - 180)
        cl.append(p[[KP["neck"], KP["left_ankle"], KP["right_ankle"]], 2].min())
        for z in ("right", "left"):
            dk.append(angle(P(f"{z}_hip"), P(f"{z}_knee"), P(f"{z}_ankle"))
                      - angle(Q(f"hip_{z}"), Q(f"knee_{z}"), Q(f"ankle_{z}")))
            ck.append(p[[KP[f"{z}_{j}"] for j in ("hip", "knee", "ankle")], 2].min())
    print(f"{a.pose}: {n}枚, 検出漏れ {miss} ({miss/n:.1%}), 左右脚の入れ替わり疑い {swap/(n-miss):.1%}, 骨格 {t/(n-miss)*1000:.0f}ms/枚")
    print("関節誤差(体幹長=1): 中央値 / 0.2以内の割合")
    for k in PAIRS:
        e = np.array(err[k])
        print(f"  {k:15} {np.median(e):.3f}  {np.mean(e < .2):.0%}  n={len(e)}")
    for name, z, c in (("画面上の内傾角", dl, cl), ("画面上の膝角度", dk, ck)):
        z, c = np.abs(z), np.array(c)
        print(f"{name}の絶対誤差（信頼度のしきい値別）")
        for thr in (0, .3, .4, .5, .6, .7):
            q = z[c >= thr]
            if len(q):
                print(f"  {thr:.1f}以上: 採用 {len(q)/len(z):4.0%}  中央値 {np.median(q):4.1f}°  90%点 {np.percentile(q, 90):5.1f}°")


if __name__ == "__main__":
    main()
