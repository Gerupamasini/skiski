"""画面に表示された得点の読み取り。

得点の入力を助けるためだけに使い、結果は人が確認するまで保存しない。モデルの入力には使わない。
Windows標準のOCRをこのPCの中で動かすため、追加の導入と外部送信はない。
"""
import base64
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2

SCRIPT = Path(__file__).with_name("ocr.ps1")
AT = (.1, .3, .5, .7, .85, .97)  # 滑走のどの位置のコマを読むか。最後だけ得点が出る動画のため、終わり際も含める
# 「79point」「79点」「得点 79」など。3桁の合計点(320点など)と「100点満点」は拾わない
_SCORE = re.compile(r"(?<![\d.])(100|\d\d)\s*(?:p\s*[o0]|pts?\b|点(?!満))|(?:得点|スコア)\s*:?\s*(100|\d\d)(?![\d.])", re.I)


class OcrError(RuntimeError):
    pass


def available() -> bool:
    return os.name == "nt" and shutil.which("powershell") is not None


def _read_part(images) -> list:
    """各画像の文字の行を [(文字, (x, y, 幅, 高さ)), ...] で返す。"""
    out = []
    with tempfile.TemporaryDirectory(prefix="skiai-ocr-") as tmp:
        d = Path(tmp).resolve()
        for i, img in enumerate(images):
            out.append([])
            (d / f"{i}.png").write_bytes(cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes())
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), str(d)],
                               capture_output=True, timeout=600, creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise OcrError("得点の読み取りが時間内に終わりませんでした") from None
        if r.returncode != 0:
            raise OcrError("WindowsのOCRを使えませんでした: " + r.stderr.decode(errors="replace").strip()[:200])
        for line in (d / "lines.tsv").read_text(encoding="utf-8").splitlines():
            i, x, y, w, h, text = line.split("\t", 5)
            out[int(i)].append((text, (int(x), int(y), int(w), int(h))))
    return out


def read_lines(images: list) -> list:
    """_read_partを3つに分けて同時に動かす。画像の順番は変わらない。"""
    if not available():
        raise OcrError("得点の読み取りはWindowsでだけ使えます")
    n = max(-(-len(images) // 3), 1)
    with ThreadPoolExecutor(3) as pool:
        return [x for part in pool.map(_read_part, [images[i:i + n] for i in range(0, len(images), n)]) for x in part]


def find_scores(lines) -> dict:
    """{得点: 表示の位置}"""
    out = {}
    for text, box in lines:
        for m in _SCORE.finditer(unicodedata.normalize("NFKC", text)):
            out.setdefault(int(m[1] or m[2]), box)
    return out


def _cut(img, box) -> str:
    x, y, w, h = box
    p = max(h // 2, 6)
    c = img[max(y - p, 0):y + h + p, max(x - p, 0):x + w + p]
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", c)[1]).decode()


def _frame(cap, i):
    cap.set(cv2.CAP_PROP_POS_FRAMES, i)  # 得点は何秒も出続けるので、シークによる数コマのずれは問題にならない
    return cap.read()[1]


def read_scores(path: Path, runs: list) -> list:
    """滑走ごとの得点の候補。読めない、または値が割れたときはscoreをNoneにする。"""
    at = [[r["start"] + int((r["end"] - r["start"]) * a) for a in AT] for r in runs]
    cap = cv2.VideoCapture(str(path))
    try:
        shots = [(j, f, img) for j, fs in enumerate(at) for f in fs if (img := _frame(cap, f)) is not None]
    finally:
        cap.release()
    found = [[] for _ in runs]
    for (j, f, img), lines in zip(shots, read_lines([s[2] for s in shots])):
        if s := find_scores(lines):
            found[j].append((f, img, s))
    out = []
    for r, hits in zip(runs, found):
        votes = Counter(v for _, _, s in hits for v in s)
        best = max(votes, key=votes.get) if votes else None
        sure = best if best is not None and votes[best] * 2 > len(hits) and list(votes.values()).count(votes[best]) == 1 else None
        f, img, s = next((h for h in hits if best in h[2]), (None, None, None))
        out.append({"run": r["id"], "score": sure, "found": sorted(votes), "votes": votes[best] if votes else 0, "frames": len(AT),
                    "frame": f, "image": _cut(img, s[best]) if s else None})
    return out
