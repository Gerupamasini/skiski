"""SQLiteによる動画・滑走と検定情報の管理。1本の動画に複数の滑走を持てる。不明な項目はNULLのまま保持する。"""
import sqlite3
from contextlib import contextmanager

from . import config

EVENTS = ("大回り", "小回り", "不整地小回り", "総合滑降")
EXAMS = ("1級", "テクニカル", "クラウン", "その他")
VIEWS = ("コース下部から固定", "追い撮り", "横・その他")
# 学習に使う根拠。未確認(NULL)の動画は学習対象にしない。
RIGHTS = ("自分で撮影", "権利者の許諾あり", "CCライセンス")

# 滑走の区分。未確認(NULL)と「受験者」以外は学習対象にしない。
KINDS = ("受験者", "前走", "再掲", "対象外")

FIELDS = {  # 動画全体に共通の編集項目: 型
    "venue": str, "session": str, "date": str, "slope": str, "snow": str, "view": str,
    "source": str, "rights": str, "note": str,
}
RUN_FIELDS = {  # 滑走ごとの編集項目: 型
    "kind": str, "exam": str, "event": str, "score": int, "judge1": int, "judge2": int, "judge3": int, "skier": str, "note": str,
}
_CHOICES = {"event": EVENTS, "exam": EXAMS, "view": VIEWS, "rights": RIGHTS, "kind": KINDS}


def _columns(fields):
    return ", ".join(f"{k} {'INTEGER' if t is int else 'TEXT'}" for k, t in fields.items())


_SQL = f"""
CREATE TABLE IF NOT EXISTS videos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, created TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  status TEXT NOT NULL DEFAULT 'queued', progress REAL NOT NULL DEFAULT 0, stage TEXT, error TEXT,
  fps REAL, frames INTEGER, width INTEGER, height INTEGER,
  {_columns(FIELDS)}
)"""
# start/endは動画内のコマ番号(両端を含む)。track_idがNULLなら、再解析で同じ人物が見つからなかった滑走。
_SQL_RUNS = f"""
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, video_id INTEGER NOT NULL,
  track_id INTEGER, start INTEGER NOT NULL, end INTEGER NOT NULL, coverage REAL,
  {_columns(RUN_FIELDS)}
)"""
# readyは、学習に必要な入力(根拠、区分、種目、得点)がそろった滑走の数
_SELECT = """SELECT v.*, (SELECT COUNT(*) FROM runs r WHERE r.video_id=v.id) AS n_runs,
  (SELECT COUNT(*) FROM runs r WHERE r.video_id=v.id AND v.rights IS NOT NULL AND r.kind='受験者'
   AND r.event IS NOT NULL AND r.score IS NOT NULL) AS ready FROM videos v"""


def _upgrade(c):
    """検定種別を動画ごとに持っていた旧版のDBを、滑走ごとに持つ形へ移す。"""
    if "exam" not in {r["name"] for r in c.execute("PRAGMA table_info(runs)")}:
        c.execute("ALTER TABLE runs ADD COLUMN exam TEXT")
        c.execute("UPDATE runs SET exam=(SELECT exam FROM videos v WHERE v.id=runs.video_id)")


@contextmanager
def connect():
    config.DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.DATA / "skiai.db", timeout=30)
    c.row_factory = sqlite3.Row
    try:
        with c:
            c.execute(_SQL)
            c.execute(_SQL_RUNS)
            _upgrade(c)
            yield c
    finally:
        c.close()


def clean(values: dict, fields=FIELDS) -> dict:
    """入力の検証。空欄はNULLにする。"""
    out = {}
    for k, v in values.items():
        if k not in fields:
            raise ValueError(f"不明な項目: {k}")
        v = v.strip() if isinstance(v, str) else v
        if v in ("", None):
            out[k] = None
            continue
        if fields[k] is int:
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
        r = c.execute(_SELECT + " WHERE v.id=?", (vid,)).fetchone()
    return dict(r) if r else None


def all_videos():
    with connect() as c:
        return [dict(r) for r in c.execute(_SELECT + " ORDER BY v.id DESC")]


def delete(vid: int):
    with connect() as c:
        c.execute("DELETE FROM runs WHERE video_id=?", (vid,))
        c.execute("DELETE FROM videos WHERE id=?", (vid,))


def runs(vid: int):
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM runs WHERE video_id=? ORDER BY start, id", (vid,))]


def get_run(rid: int):
    with connect() as c:
        r = c.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None


def save_runs(vid: int, rows: list, drop=()):
    """idがある行は更新、ない行は追加し、dropの行を消す。途中で失敗したら何も変えない。"""
    with connect() as c:
        for rid in drop:
            c.execute("DELETE FROM runs WHERE id=? AND video_id=?", (rid, vid))
        for r in rows:
            kv = {k: v for k, v in r.items() if k != "id"}
            if "id" in r:
                c.execute(f"UPDATE runs SET {', '.join(f'{k}=?' for k in kv)} WHERE id=?", (*kv.values(), r["id"]))
            else:
                kv["video_id"] = vid
                c.execute(f"INSERT INTO runs({', '.join(kv)}) VALUES({', '.join('?' * len(kv))})", (*kv.values(),))
