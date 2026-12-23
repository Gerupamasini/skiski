"""AIモデルを軽い代役に置き換え、登録から出力までの流れを確認する。"""
import subprocess
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from skiai import config, media, pipeline, server


class FakeDetector:
    def __init__(self, _): pass
    def __call__(self, img, conf=.1): return np.array([[20, 20, 60, 100, .9], [100, 20, 120, 60, .9]], np.float32)
    def in_roi(self, img, roi, conf=.1): return self(img)


class FakePose:
    def __init__(self, _): pass
    def __call__(self, img, box): return np.full((26, 3), [box[0], box[1], .9], np.float32)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(pipeline, "PersonDetector", FakeDetector)
    monkeypatch.setattr(pipeline, "PoseEstimator", FakePose)
    monkeypatch.setattr(pipeline, "_cache", {})
    with TestClient(server.app) as c:
        yield c


@pytest.fixture
def clip(tmp_path):
    p = tmp_path / "滑走.mp4"
    subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=1", str(p)], check=True)
    return p


def wait(c, vid):
    for _ in range(200):
        v = c.get(f"/api/videos/{vid}").json()
        if v["status"] in ("done", "error"):
            return v
        time.sleep(.05)
    raise AssertionError("解析が終わらない")


def send(c, p):
    return c.post("/api/videos", files={"file": (p.name, p.read_bytes())})


def test_full_flow(client, clip):
    v = send(client, clip).json()
    assert v["name"] == "滑走.mp4" and v["score"] is None
    v = wait(client, v["id"])
    assert v["status"] == "done" and v["frames"] == 30 and v["coverage"] == 1
    u = f"/api/videos/{v['id']}"
    p = client.get(u + "/pose").json()
    assert len(p["kpts"]) == 30 and len(p["tracks"]) == 2 and p["kpts"][0][0][0] == 20

    other = next(t["id"] for t in p["tracks"] if t["id"] != p["track_id"])
    client.post(u + "/analyze", json={"track_id": other})
    assert wait(client, v["id"])["track_id"] == other
    assert client.get(u + "/pose").json()["kpts"][0][0][0] == 100

    assert client.patch(u, json={"score": "76", "event": "大回り"}).json()["score"] == 76
    assert client.patch(u, json={"score": "x"}).status_code == 400
    assert client.patch(u, json={"status": "done"}).status_code == 400
    r = client.get(u + "/export")
    assert r.status_code == 200 and b"ftyp" in r.content[:16]
    assert client.get(u + "/file", headers={"Range": "bytes=0-9"}).status_code == 206

    assert send(client, clip).status_code == 409  # 重複
    assert client.delete(u).status_code == 200
    assert client.get(u).status_code == 404


def test_rejects_non_video(client, tmp_path):
    (tmp_path / "a.txt").write_text("x")
    (tmp_path / "b.mp4").write_text("not a video")
    assert send(client, tmp_path / "a.txt").status_code == 400
    assert send(client, tmp_path / "b.mp4").status_code == 400
    assert client.get("/api/videos").json() == []


def test_other_host_is_refused(client):
    assert client.get("/api/videos", headers={"host": "evil.example"}).status_code == 400
