"""パスとモデルの定義。環境変数 SKIAI_DATA / SKIAI_MODELS で保存先を変更できる。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SKIAI_DATA", ROOT / "data"))
MODELS = Path(os.environ.get("SKIAI_MODELS", ROOT / "models"))

_MM = "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/"
# 名前: (URL, zip内のonnxか)
MODEL_URLS = {
    "yolox_m": ("https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_m.onnx", False),
    "rtmpose_m": (_MM + "rtmpose-m_simcc-body7_pt-body7-halpe26_700e-256x192-4d3e73dd_20230605.zip", True),
    "rtmpose_x": (_MM + "rtmpose-x_simcc-body7_pt-body7-halpe26_700e-384x288-7fb6e239_20230606.zip", True),
}
DETECTOR = "yolox_m"
POSE = os.environ.get("SKIAI_POSE", "rtmpose_m")
