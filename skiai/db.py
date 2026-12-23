"""SQLiteによる動画と検定情報の管理。不明な項目はNULLのまま保持する。"""
import sqlite3
from contextlib import contextmanager

from . import config

EVENTS = ("大回り", "小回り", "不整地小回り", "総合滑降")
EXAMS = ("テクニカル", "クラウン", "その他")
VIEWS = ("コース下部から固定", "追い撮り", "横・その他")
# 学習に使う根拠。未確認(NULL)の動画は学習対象にしない。
RIGHTS = ("自分で撮影", "権利者の許諾あり", "CCライセンス")

FIELDS = {  # 編集可能な項目: 型
    "skier": str, "exam": str, "event": str, "score": int, "judge1": int, "judge2": int, "judge3": int,
    "venue": str, "session": str, "date": str, "slope": str, "snow": str, "view": str,
    "source": str, "rights": str, "note": str,
}
_CHOICES = {"event": EVENTS, "exam": EXAMS, "view": VIEWS, "rights": RIGHTS}
_SQL = f"""
CREATE TABLE IF NOT EXISTS videos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, created TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  status TEXT NOT NULL DEFAULT 'queued', progress REAL NOT NULL DEFAULT 0, stage TEXT, error TEXT,
  fps REAL, frames INTEGER, width INTEGER, height INTEGER, track_id INTEGER, coverage REAL,
  {", ".join(f"{k} {'INTEGER' if t is int else 'TEXT'}" for k, t in FIELDS.items())}
)"""


@contextmanager
def connect():
    config.DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.DATA / "skiai.db", timeout=30)
    c.row_factory = sqlite3.Row
    try:
        with c:
            c.execute(_SQL)
            yield c
    finally:
        c.close()


def clean(values: dict) -> dict:
    """入力の検証。空欄はNULLにする。"""
    out = {}
    for k, v in values.items():
        if k not in FIELDS:
            raise ValueError(f"不明な項目: {k}")
        v = v.strip() if isinstance(v, str) else v
        if v in ("", None):
            out[k] = None
            continue
        if FIELDS[k] is int:
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError("得点は整数で入力してください") from None
            if not 0 <= v <= 100:
                raise ValueError("得点は0〜100で入力してください")
        elif not isinstance(v, str):
            raise ValueError(f"{k} の形式が正しくありません")
        if k in _CHOICES and v not in _CHOICES[k]:
            raise ValueError(f"{k} の値が選択肢にありません: {v}")
        out[k] = v
    return out


def update(vid: int, **kv):
    with connect() as c:
        c.execute(f"UPDATE videos SET {', '.join(f'{k}=?' for k in kv)} WHERE id=?", (*kv.values(), vid))


def get(vid: int):
    with connect() as c:
        r = c.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
    return dict(r) if r else None


def all_videos():
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM videos ORDER BY id DESC")]
