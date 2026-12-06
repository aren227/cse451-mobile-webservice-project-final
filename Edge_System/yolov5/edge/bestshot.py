"""베스트샷 선택 (F3).

점수 = 크기 × conf × 완전성 × (1 − 다른 사람과 겹침), 0~1
트랙마다 최고 점수 1장만 유지. policy=first면 트랙 첫 프레임(기존 Change Detection의 등장 순간)을 유지 — 적용 전 비교 측정용.
"""
from dataclasses import dataclass, field
from datetime import datetime

import cv2
import numpy as np


def ioa(box, others):
    """box가 others 각각에 가려진 비율 (box 면적 기준)"""
    if len(others) == 0:
        return np.zeros(0)
    others = np.asarray(others, dtype=float).reshape(-1, 4)
    x1 = np.maximum(box[0], others[:, 0])
    y1 = np.maximum(box[1], others[:, 1])
    x2 = np.minimum(box[2], others[:, 2])
    y2 = np.minimum(box[3], others[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    return inter / max((box[2] - box[0]) * (box[3] - box[1]), 1e-9)


def quality(frame, box, conf, other_boxes, size_ref=0.5, edge_px=3, ratio=(1.8, 3.5), edge_penalty=0.4):
    """품질 점수와 항목별 값 반환"""
    fh, fw = frame.shape[:2]
    w, h = box[2] - box[0], box[3] - box[1]
    size = min(1.0, h / (size_ref * fh))  # 세로가 화면의 size_ref 이상이면 1
    touches = box[0] <= edge_px or box[1] <= edge_px or box[2] >= fw - edge_px or box[3] >= fh - edge_px
    r = h / max(w, 1.0)
    lo, hi = ratio
    ratio_f = 1.0 if lo <= r <= hi else float(np.exp(-min(abs(r - lo), abs(r - hi))))  # 비율 벗어나면 감점
    complete = (edge_penalty if touches else 1.0) * ratio_f
    occ = float(ioa(box, other_boxes).max()) if len(other_boxes) else 0.0
    score = size * conf * complete * (1.0 - occ)
    return float(score), {"size": size, "conf": conf, "complete": complete, "occ": occ}


@dataclass
class Shot:
    score: float
    frame: np.ndarray  # 원본 프레임 참조 (복사 안 함)
    box: np.ndarray
    conf: float
    ts: float
    t: datetime
    frame_idx: int
    items: set = field(default_factory=set)


POLICIES = ("best", "first")


class BestShotBuffer:
    """트랙 하나의 베스트샷 + 소지품(YOLO) 집계. policy: best(품질 최고) | first(첫 프레임)"""

    def __init__(self, policy="best"):
        self.policy = policy
        self.best = None
        self.item_counts = {}

    def offer(self, shot):
        for it in shot.items:
            self.item_counts[it] = self.item_counts.get(it, 0) + 1
        if self.best is None or (self.policy == "best" and shot.score > self.best.score):
            self.best = shot
            return True
        return False

    def yolo_items(self, min_count=2):
        """베스트샷에 있거나 min_count 프레임 이상 겹친 소지품"""
        items = {k for k, n in self.item_counts.items() if n >= min_count}
        if self.best:
            items |= self.best.items
        return sorted(items)


def crop_image(frame, box, margin=0.1, height=256):
    """bbox에 10% 여유를 둔 크롭 → 세로 height px"""
    fh, fw = frame.shape[:2]
    x1, y1, x2, y2 = box
    mx, my = (x2 - x1) * margin, (y2 - y1) * margin
    x1, y1 = int(max(0, x1 - mx)), int(max(0, y1 - my))
    x2, y2 = int(min(fw, x2 + mx)), int(min(fh, y2 + my))
    crop = frame[y1:y2, x1:x2]
    h, w = crop.shape[:2]
    new_w = max(1, round(w * height / h))
    interp = cv2.INTER_AREA if h > height else cv2.INTER_CUBIC
    return cv2.resize(crop, (new_w, height), interpolation=interp)


def frame_image(frame, box, width=640, color=(0, 0, 255)):
    """전체 프레임 → 가로 width px, bbox 표시"""
    fh, fw = frame.shape[:2]
    s = width / fw
    img = cv2.resize(frame, (width, round(fh * s)), interpolation=cv2.INTER_AREA)
    x1, y1, x2, y2 = (round(v * s) for v in box)
    cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
    return img


def to_jpg(img, quality_=90):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality_])
    return buf.tobytes()
