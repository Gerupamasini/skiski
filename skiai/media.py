"""FFmpegによる正規化と、解析結果付き動画の出力。"""
import hashlib
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2


class MediaError(RuntimeError):
    pass


@lru_cache
def ffmpeg() -> str:
    if p := shutil.which("ffmpeg"):
        return p
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


@lru_cache
def video_encoder() -> list[str]:
    """NVENCが実際に動く場合だけ使い、だめならCPUのx264にする。"""
    nv = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
    r = subprocess.run([ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=s=320x240:d=0.1", *nv, "-f", "null", "-"],
                       capture_output=True)
    return nv if r.returncode == 0 else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]


def sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def info(path: Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise MediaError("動画を開けませんでした")
        g = cap.get
        return {"fps": g(cv2.CAP_PROP_FPS), "frames": int(g(cv2.CAP_PROP_FRAME_COUNT)),
                "width": int(g(cv2.CAP_PROP_FRAME_WIDTH)), "height": int(g(cv2.CAP_PROP_FRAME_HEIGHT))}
    finally:
        cap.release()


def normalize(src: Path, dst: Path) -> dict:
    """固定フレームレート・回転補正済みのH.264に変換する。

    iPhoneの可変フレームレートを固定化し、再生時刻とフレーム番号を1対1にする。
    60fpsまでは間引かない。音声(得点発表を含みうる)は落とす。
    """
    src_fps = info(src)["fps"]
    fps = "60" if not 1 <= src_fps <= 60.5 else f"{src_fps:.6f}"
    vf = f"fps={fps},scale='min(1920,iw)':-2"
    cmd = [ffmpeg(), "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-an", "-vf", vf,
           *video_encoder(), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise MediaError("動画の変換に失敗しました: " + r.stderr.strip()[-300:])
    return info(dst)


def write_video(dst: Path, frames, fps, size):
    """BGRフレームの列をH.264のMP4として書き出す。"""
    cmd = [ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}",
           "-r", str(fps), "-i", "-", *video_encoder(), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for f in frames:
            p.stdin.write(f.tobytes())
    finally:
        p.stdin.close()
        code = p.wait()
    if code != 0:
        raise MediaError("動画の書き出しに失敗しました")
