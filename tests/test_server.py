"""AIモデルを軽い代役に置き換え、登録から出力までの流れを確認する。"""
import subprocess
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from skiai import config, db, jobs, media, ocr, pipeline, server, track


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
    assert v["name"] == "滑走.mp4" and v["rights"] is None
    v = wait(client, v["id"])
    assert v["status"] == "done" and v["frames"] == 30 and v["n_runs"] == 1  # 短い動画では主役1人
    u = f"/api/videos/{v['id']}"
    r = client.get(u + "/runs").json()[0]
    assert (r["start"], r["end"], r["coverage"], r["kind"]) == (0, 29, 1, None)
    ru = f"/api/runs/{r['id']}"
    p = client.get(ru + "/pose").json()
    assert len(p["kpts"]) == 30 and p["kpts"][0][0][0] == 20
    assert client.get(ru + "/thumb").content[:2] == b"\xff\xd8"

    # 得点などは滑走に、会場などは動画に保存する
    assert client.patch(ru, json={"score": "76", "event": "大回り", "kind": "受験者"}).json()["score"] == 76
    assert client.patch(ru, json={"score": "x"}).status_code == 400
    assert client.patch(ru, json={"track_id": 1}).status_code == 400
    assert client.patch(u, json={"score": "76"}).status_code == 400
    assert client.get(u).json()["ready"] == 0  # 根拠が空なら学習に使わない
    assert client.patch(u, json={"rights": "自分で撮影"}).json()["ready"] == 1

    # 人物の選び直し。骨格と出力は新しい人物のものになり、入力は残る
    assert client.get(ru + "/export").status_code == 200
    tr = client.get(u + "/tracks").json()["tracks"]
    other = next(t["id"] for t in tr if t["id"] != r["track_id"])
    assert client.post(ru + "/track", json={"track_id": other}).status_code == 200
    wait(client, v["id"])
    assert not (jobs.folder(v["id"]) / "runs" / f"{r['id']}.mp4").exists()
    p = client.get(ru + "/pose").json()
    assert p["run"]["track_id"] == other and p["run"]["score"] == 76 and p["kpts"][0][0][0] == 100
    e = client.get(ru + "/export")
    assert e.status_code == 200 and b"ftyp" in e.content[:16]
    assert client.get(u + "/file", headers={"Range": "bytes=0-9"}).status_code == 206

    # 滑走の追加。登録済みの人物は二重に追加できない
    assert client.post(u + "/runs", json={"track_id": other}).status_code == 409
    assert client.post(u + "/runs", json={"track_id": 999}).status_code == 404
    assert client.post(u + "/runs", json={"track_id": r["track_id"]}).status_code == 200
    assert wait(client, v["id"])["n_runs"] == 2

    # 追跡からやり直しても、選び直した人物と得点の組み合わせは変わらない
    assert client.post(u + "/analyze").status_code == 200
    assert wait(client, v["id"])["status"] == "done"
    rs = {x["id"]: x for x in client.get(u + "/runs").json()}
    assert len(rs) == 2 and rs[r["id"]]["score"] == 76
    assert client.get(ru + "/pose").json()["kpts"][0][0][0] == 100

    assert send(client, clip).status_code == 409  # 重複
    assert client.delete(u).status_code == 200
    assert client.get(u).status_code == 404 and client.get(ru).status_code == 404 and db.runs(v["id"]) == []


class TwoRuns(FakeDetector):
    """前半は左、後半は右に別の人が映る。"""
    n = 0

    def __call__(self, img, conf=.1):
        TwoRuns.n += 1
        x = 20 if TwoRuns.n <= 15 else 200
        return np.array([[x, 20, x + 40, 100, .9]], np.float32)

    def in_roi(self, img, roi, conf=.1): return np.zeros((0, 5), np.float32)


@pytest.fixture
def two_runs(monkeypatch):
    TwoRuns.n = 0
    monkeypatch.setattr(pipeline, "PersonDetector", TwoRuns)
    monkeypatch.setattr(track, "MIN_RUN_SEC", .4)


def test_consecutive_runs_are_all_recorded(client, clip, two_runs):
    v = wait(client, send(client, clip).json()["id"])
    assert v["status"] == "done", v["error"]
    rs = client.get(f"/api/videos/{v['id']}/runs").json()
    assert [(r["start"], r["end"]) for r in rs] == [(0, 14), (15, 29)]
    ks = [client.get(f"/api/runs/{r['id']}/pose").json()["kpts"] for r in rs]
    assert [(len(k), k[0][0][0], k[-1][0][0]) for k in ks] == [(15, 20, 20), (15, 200, 200)]
    out = jobs.folder(v["id"]) / "runs" / f"{rs[1]['id']}.mp4"
    assert client.get(f"/api/runs/{rs[1]['id']}/export").status_code == 200 and media.info(out)["frames"] == 15


def test_inputs_survive_when_person_is_lost(client, clip, two_runs):
    v = wait(client, send(client, clip).json()["id"])
    a, b = client.get(f"/api/videos/{v['id']}/runs").json()
    client.patch(f"/api/runs/{b['id']}", json={"score": 80})
    TwoRuns.n = -100  # 再解析では左の人しか検出されない
    client.post(f"/api/videos/{v['id']}/analyze")
    assert wait(client, v["id"])["status"] == "done"
    rs = {r["id"]: r for r in client.get(f"/api/videos/{v['id']}/runs").json()}
    assert rs[a["id"]]["end"] == 29
    assert rs[b["id"]]["score"] == 80 and rs[b["id"]]["track_id"] is None
    m = client.get(f"/api/runs/{b['id']}/pose").json()["metrics"]
    assert set(m["lean"]) == {None}


def test_old_database_is_upgraded(client, clip):
    """1本1人だった旧版の入力を、同じ人物の滑走へ移す。"""
    v = wait(client, send(client, clip).json()["id"])
    d = jobs.folder(v["id"])
    with db.connect() as c:
        c.execute("DELETE FROM runs")
        for k in ("track_id INTEGER", "coverage REAL", "event TEXT", "score INTEGER", "exam TEXT"):
            c.execute(f"ALTER TABLE videos ADD COLUMN {k}")
        c.execute("UPDATE videos SET track_id=1, score=77, exam='クラウン', event='大回り', note='動画のメモ'")
    (d / "pose.npz").write_bytes(b"old")
    for p in (d / "runs").glob("*"):
        p.unlink()
    jobs.start()  # 起動時の処理
    assert wait(client, v["id"])["n_runs"] == 1
    r = client.get(f"/api/videos/{v['id']}/runs").json()[0]
    assert (r["track_id"], r["score"], r["event"], r["note"], r["kind"], r["exam"]) == (1, 77, "大回り", None, None, "クラウン")
    assert not (d / "pose.npz").exists()


def test_scores_are_suggested_but_not_saved(client, clip, two_runs, monkeypatch):
    v = wait(client, send(client, clip).json()["id"])
    u = f"/api/videos/{v['id']}"
    a, b = client.get(u + "/runs").json()
    client.patch(f"/api/runs/{a['id']}", json={"score": 80})
    box, n = (200, 150, 60, 14), len(ocr.AT)
    # 1人目は読めないコマが混ざる。2人目は値が半々に割れる
    texts = ["83point"] * (n - 1) + [""] + ["79点"] * (n // 2) + ["78点"] * (n - n // 2)
    monkeypatch.setattr(ocr, "read_lines", lambda images: [[(t, box)] for t in texts[:len(images)]])
    x, y = client.post(u + "/scores").json()
    assert (x["run"], x["score"], x["votes"], x["frames"]) == (a["id"], 83, n - 1, n)
    assert a["start"] <= x["frame"] <= a["end"] and x["image"].startswith("data:image/jpeg;base64,")
    assert (y["run"], y["score"], y["found"]) == (b["id"], None, [78, 79])
    assert [r["score"] for r in client.get(u + "/runs").json()] == [80, None]  # 確認するまで保存しない

    client.patch(f"/api/runs/{a['id']}", json={"kind": "前走"})
    assert [r["run"] for r in client.post(u + "/scores").json()] == [b["id"]]

    def broken(_): raise ocr.OcrError("使えません")
    monkeypatch.setattr(ocr, "read_lines", broken)
    assert client.post(u + "/scores").status_code == 503


def test_rejects_non_video(client, tmp_path):
    (tmp_path / "a.txt").write_text("x")
    (tmp_path / "b.mp4").write_text("not a video")
    assert send(client, tmp_path / "a.txt").status_code == 400
    assert send(client, tmp_path / "b.mp4").status_code == 400
    assert client.get("/api/videos").json() == []


def test_exam_moves_from_video_to_each_run(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    with db.connect() as c:
        c.execute("ALTER TABLE videos ADD COLUMN exam TEXT")
        c.execute("ALTER TABLE runs DROP COLUMN exam")
        c.execute("INSERT INTO videos(id, name, sha256, exam) VALUES(1,'a','a','クラウン'),(2,'b','b',NULL)")
        c.execute("INSERT INTO runs(video_id, start, end, score) VALUES(1,0,9,80),(1,10,19,NULL),(2,0,9,NULL)")
    assert [(r["exam"], r["score"]) for r in db.runs(1)] == [("クラウン", 80), ("クラウン", None)]
    db.save_runs(1, [{"id": 1, "exam": "1級"}])
    assert [r["exam"] for r in db.runs(1) + db.runs(2)] == ["1級", "クラウン", None]  # 移行は1回だけ


def test_browser_always_checks_for_new_screen(client):
    for p in ("/", "/app.js?v=3", "/style.css?v=3"):
        r = client.get(p)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
        r = client.get(p, headers={"If-None-Match": r.headers["etag"]})
        assert r.status_code == 304 and r.headers["cache-control"] == "no-cache"


def test_other_host_is_refused(client):
    assert client.get("/api/videos", headers={"host": "evil.example"}).status_code == 400
