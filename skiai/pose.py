"""RTMPose(Halpe26)による2D骨格推定。"""
import cv2
import numpy as np

from .models import session

KEYPOINTS = [
    "nose", "left_eye", "right_eye", "left_ear", "right_ear",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist",
    "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle",
    "head", "neck", "pelvis",
    "left_big_toe", "right_big_toe", "left_small_toe", "right_small_toe", "left_heel", "right_heel",
]
KP = {n: i for i, n in enumerate(KEYPOINTS)}
SKELETON = [(KP[a], KP[b]) for a, b in [
    ("head", "neck"), ("neck", "pelvis"), ("left_shoulder", "right_shoulder"), ("left_hip", "right_hip"),
    ("left_shoulder", "left_elbow"), ("left_elbow", "left_wrist"),
    ("right_shoulder", "right_elbow"), ("right_elbow", "right_wrist"),
    ("left_shoulder", "left_hip"), ("right_shoulder", "right_hip"),
    ("left_hip", "left_knee"), ("left_knee", "left_ankle"),
    ("right_hip", "right_knee"), ("right_knee", "right_ankle"),
    ("left_heel", "left_big_toe"), ("right_heel", "right_big_toe"),
]]
_MEAN = np.array([123.675, 116.28, 103.53], np.float32)
_STD = np.array([58.395, 57.12, 57.375], np.float32)


class PoseEstimator:
    def __init__(self, name="rtmpose_m"):
        self.sess = session(name)
        i = self.sess.get_inputs()[0]
        self.input, (self.h, self.w) = i.name, i.shape[2:]

    def __call__(self, img, box, pad=1.25):
        """BGR画像と人物枠 -> (26,3) [x,y,信頼度]"""
        x1, y1, x2, y2 = box[:4]
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        bw, bh = max(x2 - x1, 1) * pad, max(y2 - y1, 1) * pad
        if bw / bh > self.w / self.h:
            bh = bw * self.h / self.w
        s = self.h / bh
        M = np.array([[s, 0, self.w / 2 - s * cx], [0, s, self.h / 2 - s * cy]], np.float32)
        crop = cv2.warpAffine(img, M, (self.w, self.h), flags=cv2.INTER_LINEAR)
        x = (crop[:, :, ::-1].astype(np.float32) - _MEAN) / _STD
        sx, sy = self.sess.run(None, {self.input: x.transpose(2, 0, 1)[None]})
        sx, sy = sx[0], sy[0]
        px, py = sx.argmax(1) / (sx.shape[1] / self.w), sy.argmax(1) / (sy.shape[1] / self.h)
        c = np.minimum(sx.max(1), sy.max(1))
        return np.stack([(px - self.w / 2) / s + cx, (py - self.h / 2) / s + cy, c], 1).astype(np.float32)
