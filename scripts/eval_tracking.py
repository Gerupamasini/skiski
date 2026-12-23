"""Ski2DPoseの動画で、自動選択した主役の追跡が正解の滑走者に乗り続けているかを測る。

使い方: python scripts/eval_tracking.py <データセット> <動画ID>/<分割番号>
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.eval_ski2dpose import BODY, iou  # noqa: E402
from skiai import media, pipeline  # noqa: E402

root, clip = Path(sys.argv[1]), sys.argv[2]
v, s = clip.split("/")
path = next(root.rglob(f"Videos/{v}/{s}.mp4"))
m = media.info(path)
t0 = time.perf_counter()
r = pipeline.track_video(path, m["frames"])
dt = time.perf_counter() - t0
main = next((t for t in r["tracks"] if t["id"] == r["main"]), {"frames": [], "boxes": []})
boxes = dict(zip(main["frames"], main["boxes"]))
hit, anyhit, gt = 0, 0, json.loads((root / "ski2dpose_labels.json").read_text())[v][s]
for x in gt.values():
    g = np.array(x["annotation"], float)[BODY, :2] * [m["width"], m["height"]]
    gb, f = np.r_[g.min(0), g.max(0)], x["frame_idx"]
    hit += f in boxes and iou(boxes[f], gb) > 0.3
    anyhit += any(f in t["frames"] and iou(t["boxes"][t["frames"].index(f)], gb) > 0.3 for t in r["tracks"])
print(f"{clip}: {r['frames']}フレーム, 主役が正解に一致 {hit}/{len(gt)}, いずれかの追跡が一致 {anyhit}/{len(gt)}, "
      f"追跡数 {len(r['tracks'])}, 場面転換 {r['cuts']}, {dt/r['frames']*1000:.0f}ms/フレーム")
