"""YOLOX(COCO)による人物検出。"""
import cv2
import numpy as np

from .models import session

SIZE = 640


def _nms(boxes, scores, thr):
    x1, y1, x2, y2 = boxes.T
    area = (x2 - x1) * (y2 - y1)
    order, keep = scores.argsort()[::-1], []
    while order.size:
        i, rest = order[0], order[1:]
        keep.append(i)
        w = np.clip(np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]), 0, None)
        h = np.clip(np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]), 0, None)
        inter = w * h
        order = rest[inter / (area[i] + area[rest] - inter + 1e-9) <= thr]
    return keep


class PersonDetector:
    def __init__(self, name="yolox_m"):
        self.sess = session(name)
        self.input = self.sess.get_inputs()[0].name
        grids, strides = [], []
        for s in (8, 16, 32):
            n = SIZE // s
            yy, xx = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
            grids.append(np.stack([xx, yy], -1).reshape(-1, 2))
            strides.append(np.full((n * n, 1), s))
        self.grid, self.stride = np.concatenate(grids), np.concatenate(strides)

    def __call__(self, img, conf=0.1, nms=0.6):
        """BGR画像 -> (N,5) [x1,y1,x2,y2,score]"""
        h, w = img.shape[:2]
        r = min(SIZE / h, SIZE / w)
        rs = cv2.resize(img, (max(1, round(w * r)), max(1, round(h * r))))
        pad = np.full((SIZE, SIZE, 3), 114, np.uint8)
        pad[: rs.shape[0], : rs.shape[1]] = rs
        out = self.sess.run(None, {self.input: pad.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        score = out[:, 4] * out[:, 5]  # objectness * person
        m = score > conf
        if not m.any():
            return np.zeros((0, 5), np.float32)
        ctr = (out[m, :2] + self.grid[m]) * self.stride[m]
        wh = np.exp(out[m, 2:4]) * self.stride[m]
        box = np.concatenate([ctr - wh / 2, ctr + wh / 2], 1) / r
        box[:, [0, 2]] = box[:, [0, 2]].clip(0, w)
        box[:, [1, 3]] = box[:, [1, 3]].clip(0, h)
        s = score[m]
        k = _nms(box, s, nms)
        return np.concatenate([box[k], s[k, None]], 1).astype(np.float32)

    def in_roi(self, img, roi, conf=0.1):
        """小さく映る滑走者のため、周辺だけを拡大して検出する。"""
        h, w = img.shape[:2]
        x1, y1 = max(0, int(roi[0])), max(0, int(roi[1]))
        x2, y2 = min(w, int(roi[2])), min(h, int(roi[3]))
        if x2 - x1 < 8 or y2 - y1 < 8:
            return np.zeros((0, 5), np.float32)
        d = self(img[y1:y2, x1:x2], conf)
        d[:, [0, 2]] += x1
        d[:, [1, 3]] += y1
        return d
