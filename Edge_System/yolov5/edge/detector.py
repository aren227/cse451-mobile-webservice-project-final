"""YOLOv5 검출 (로컬 레포의 DetectMultiBackend 사용, 여러 카메라 프레임을 배치로 추론)."""
import sys
from collections import defaultdict

import numpy as np
import torch

from .vocab import YOLO_DIR

if str(YOLO_DIR) not in sys.path:
    sys.path.insert(0, str(YOLO_DIR))

from models.common import DetectMultiBackend  # noqa: E402
from utils.augmentations import letterbox  # noqa: E402
from utils.general import non_max_suppression, scale_boxes  # noqa: E402

PERSON = 0
DEFAULT_CLASSES = [0, 24, 25, 26, 28]  # person + backpack, umbrella, handbag, suitcase


def pick_device(name="mps"):
    if name == "mps" and torch.backends.mps.is_available():
        return torch.device("mps")
    if name.startswith("cuda") and torch.cuda.is_available():
        return torch.device(name)
    return torch.device("cpu")


class Detector:
    def __init__(self, weights="yolov5s.pt", device="mps", imgsz=640, conf=0.2, iou=0.45, classes=None,
                 half=False):
        self.device = pick_device(device)
        w = weights if str(weights).startswith("/") else str(YOLO_DIR / weights)
        self.model = DetectMultiBackend(w, device=self.device, fp16=half)
        self.stride = self.model.stride
        self.names = self.model.names
        self.imgsz = imgsz
        self.conf = conf  # 낮은 conf까지 받아서 추적기에서 2단계 매칭에 사용
        self.iou = iou
        # "all": COCO 80클래스 전부 (요구조건 1-2 증빙용, 추적·업로드는 사람만 쓰므로 결과는 같음)
        self.classes = None if classes == "all" else (classes or DEFAULT_CLASSES)
        self.half = half
        self.model.warmup(imgsz=(1, 3, imgsz, imgsz))

    @torch.no_grad()
    def detect(self, images):
        """images: BGR 프레임 리스트 → 프레임마다 (n, 6) [x1, y1, x2, y2, conf, cls] numpy 배열."""
        out = [None] * len(images)
        # 해상도가 같은 프레임끼리 묶어서 한 번에 추론
        groups = defaultdict(list)
        for i, im in enumerate(images):
            groups[im.shape[:2]].append(i)
        for shape, idxs in groups.items():
            batch = []
            for i in idxs:
                im = letterbox(images[i], self.imgsz, stride=self.stride, auto=True)[0]
                batch.append(im[:, :, ::-1].transpose(2, 0, 1))  # BGR→RGB, HWC→CHW
            x = torch.from_numpy(np.ascontiguousarray(np.stack(batch))).to(self.device)
            x = (x.half() if self.half else x.float()) / 255.0
            pred = self.model(x)
            pred = non_max_suppression(pred, self.conf, self.iou, classes=self.classes, max_det=300)
            for i, det in zip(idxs, pred):
                if len(det):
                    det[:, :4] = scale_boxes(x.shape[2:], det[:, :4], shape).round()
                out[i] = det.cpu().numpy()
        return out
