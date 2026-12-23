"""PCの環境と、GPUが実際に推論に使われるかを確認する。"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skiai import config, media  # noqa: E402

print(f"OS: {platform.platform()} / Python {platform.python_version()} / CPU {os.cpu_count()}スレッド {platform.processor()}")
print(f"空き容量: {shutil.disk_usage(config.ROOT).free / 1e9:.0f} GB ({config.ROOT})")
try:
    q = ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"]
    print("GPU:", subprocess.run(q, capture_output=True, text=True, check=True).stdout.strip())
except (OSError, subprocess.CalledProcessError):
    print("GPU: NVIDIA GPUが見つかりません")
print("FFmpeg:", media.ffmpeg(), "/ エンコーダー:", media.video_encoder()[1])
try:
    from skiai.models import session
    used = session(config.POSE).get_providers()[0]
    print("骨格モデル:", "GPUで動作" if used.startswith("CUDA") else "CPUで動作（GPUが使えていません。解析に時間がかかります）")
except Exception as e:  # 診断なので、失敗しても起動は続ける
    print("骨格モデルの準備に失敗:", e)
