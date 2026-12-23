import subprocess

import numpy as np
import pytest

from skiai import db, media
from skiai.metrics import frame_metrics
from skiai.pose import KP
from skiai.track import Tracker, main_track, pick_runs, same_person


def box(x, y=100, h=80, s=0.9):
    return [x, y, x + h / 2, y + h, s]


def arr(*b):
    return np.array(b, np.float32).reshape(-1, 5)


def test_two_skiers_keep_identity_and_gap_is_bridged():
    t = Tracker()
    for f in range(60):
        b = [box(100 + 6 * f), box(700 - 2 * f, 300, 40)]
        t.update(f, arr(*(b[1:] if 20 <= f < 26 else b)))  # 1人目が6コマ隠れる
    r = t.result()
    assert len(r) == 2
    assert len(r[0].frames) == 54 and r[0].frames[-1] == 59
    assert main_track(r) is r[0]


def test_low_score_continues_but_does_not_start_track():
    t = Tracker()
    t.update(0, arr(box(0, s=.9)))
    for f in range(1, 20):
        t.update(f, arr(box(f, s=.2), box(500, s=.2)))
    assert [len(x.frames) for x in t.result()] == [20]


def test_redetect_recovers_and_cut_splits():
    t = Tracker()
    for f in range(20):
        t.update(f, arr(box(5 * f)) if f < 10 else arr(), lambda b, f=f: arr(box(5 * f)))
    assert len(t.result()[0].frames) == 20
    t.cut()
    for f in range(20, 40):
        t.update(f, arr(box(5 * f)))
    assert len(t.result()) == 2


def test_split_detection_does_not_create_second_person():
    t = Tracker()
    for f in range(40):
        b = [box(3 * f)]
        if 10 <= f < 25:  # 部分的に隠れ、1人が2つの枠になる
            b.append([3 * f + 8, 110, 3 * f + 45, 178, .6])
        t.update(f, arr(*b))
    assert [len(x.frames) for x in t.result()] == [40]


def trk(i, a, n, h=80, x=100):
    return {"id": i, "frames": list(range(a, a + n)), "boxes": [box(x, h=h)] * n}


def test_pick_runs_takes_each_skier_but_not_bystanders():
    ts = [trk(1, 0, 600), trk(2, 50, 520, h=20), trk(3, 560, 600), trk(4, 1300, 100), trk(5, 1500, 600)]
    # 2は1と同時に映る人、4は短すぎる。3は1と少し重なるだけなので採る
    assert [t["id"] for t in pick_runs(ts, 60)] == [1, 3, 5]
    assert [t["id"] for t in pick_runs(ts, 60, taken=[(1500, 2099)])] == [1, 3]
    assert [t["id"] for t in pick_runs([trk(1, 0, 30), trk(2, 0, 30, h=20)], 60)] == [1]
    assert pick_runs([], 60) == []


def test_same_person_is_matched_by_position_not_id():
    old = trk(1, 0, 100, x=100)
    assert same_person(old, [trk(1, 0, 100, x=500), trk(9, 0, 100, x=103)])["id"] == 9
    assert same_person(old, [trk(1, 0, 100, x=500), trk(2, 200, 100, x=100)]) is None


def test_metrics_known_pose_and_missing():
    k = np.zeros((2, 26, 3), np.float32)
    pts = {"neck": (100, 0), "left_hip": (50, 50), "right_hip": (50, 50), "left_knee": (0, 50), "right_knee": (25, 75),
           "left_ankle": (0, 100), "right_ankle": (0, 100), "left_shoulder": (110, 0), "right_shoulder": (90, 0)}
    for n, p in pts.items():
        k[:, KP[n]] = [*p, 1]
    k[1, KP["left_knee"], 2] = 0.1
    m = frame_metrics(k)
    assert m["lean"][0] == pytest.approx(45)
    assert m["knee_left"][0] == pytest.approx(90)
    assert m["knee_right"][0] == pytest.approx(180, abs=.1)
    assert m["shoulder_tilt"][0] == pytest.approx(0)
    assert np.isnan(m["knee_left"][1]) and not np.isnan(m["knee_right"][1])


def test_clean_keeps_unknown_as_null_and_rejects_bad_values():
    assert db.clean({"venue": " ", "rights": "自分で撮影"}) == {"venue": None, "rights": "自分で撮影"}
    assert db.clean({"score": "75", "skier": " ", "event": "大回り"}, db.RUN_FIELDS) == {"score": 75, "skier": None, "event": "大回り"}
    for bad in ({"score": "abc"}, {"score": 101}, {"event": "中回り"}, {"kind": "見学"}, {"status": "done"}, {"note": 3}):
        with pytest.raises(ValueError):
            db.clean(bad, db.RUN_FIELDS)


def test_normalize_keeps_60fps_and_strips_audio(tmp_path):
    src, dst = tmp_path / "a.mp4", tmp_path / "b.mp4"
    subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=60:d=1", "-f", "lavfi",
                    "-i", "sine=d=1", "-c:v", "libx264", str(src)], check=True)
    m = media.normalize(src, dst)
    assert (round(m["fps"]), m["frames"], m["width"]) == (60, 60, 640)
    p = subprocess.run([media.ffmpeg(), "-i", str(dst)], capture_output=True, text=True)
    assert "Audio:" not in p.stderr
