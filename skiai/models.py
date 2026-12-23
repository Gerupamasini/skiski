"""モデルの取得と、GPU優先のONNX Runtimeセッション作成。"""
import io
import os
import urllib.request
import zipfile
from pathlib import Path

import onnxruntime as ort

from . import config


def model_path(name: str) -> Path:
    return config.MODELS / f"{name}.onnx"


def ensure_model(name: str) -> Path:
    """未取得ならダウンロードする。途中で失敗しても壊れたファイルを残さない。"""
    dst = model_path(name)
    if dst.exists():
        return dst
    url, zipped = config.MODEL_URLS[name]
    dst.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    if zipped:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = z.read(next(n for n in z.namelist() if n.endswith("end2end.onnx")))
    tmp = dst.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(dst)
    return dst


def session(name: str) -> ort.InferenceSession:
    path = ensure_model(name)
    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls()  # pipで入れたCUDA/cuDNNのDLLを読み込む(Windows)
    want = ["CUDAExecutionProvider", "CPUExecutionProvider"]
    providers = [p for p in want if p in ort.get_available_providers()]
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    if n := int(os.environ.get("SKIAI_THREADS", "0")):
        opts.intra_op_num_threads = n
    return ort.InferenceSession(str(path), opts, providers=providers)
