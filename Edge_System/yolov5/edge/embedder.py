"""CLIP 임베딩 (open_clip, MPS) + base64 인코딩 (contracts §3). 이미지 = 크롭 외형, 텍스트 = search-job 검색어."""
import base64
import threading

import cv2
import numpy as np
import torch
from PIL import Image

from .detector import pick_device


def encode_b64(vec):
    """L2 정규화 float32 → little-endian 바이트 → base64"""
    v = np.asarray(vec, dtype="<f4").reshape(-1)
    return base64.b64encode(v.tobytes()).decode("ascii")


def decode_b64(s):
    return np.frombuffer(base64.b64decode(s), dtype="<f4")


def l2norm(v):
    v = np.asarray(v, dtype=np.float32)
    return v / max(float(np.linalg.norm(v)), 1e-12)


class ClipEmbedder:
    def __init__(self, model="ViT-B-32", pretrained="laion2b_s34b_b79k", device="mps"):
        import open_clip

        self.device = pick_device(device)
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(model, pretrained=pretrained)
        self.model.eval().to(self.device)
        self.tokenizer = open_clip.get_tokenizer(model)
        self.emb_model = f"open_clip:{model}:{pretrained}"
        self.lock = threading.Lock()  # AI 워커와 search-job 워커가 같이 씀
        with torch.no_grad():
            self.emb_dim = int(self.model.encode_text(self.tokenizer(["a"]).to(self.device)).shape[-1])

    @staticmethod
    def pad_square(bgr, color=(127, 127, 127)):
        """세로로 긴 사람 크롭을 정사각형으로 패딩 (CLIP 전처리의 가운데 자르기로 머리·발이 잘리지 않게)"""
        h, w = bgr.shape[:2]
        s = max(h, w)
        top, left = (s - h) // 2, (s - w) // 2
        return cv2.copyMakeBorder(bgr, top, s - h - top, left, s - w - left, cv2.BORDER_CONSTANT, value=color)

    @torch.no_grad()
    def image(self, bgr):
        rgb = cv2.cvtColor(self.pad_square(bgr), cv2.COLOR_BGR2RGB)
        x = self.preprocess(Image.fromarray(rgb)).unsqueeze(0).to(self.device)
        with self.lock:
            v = self.model.encode_image(x)[0].float().cpu().numpy()
        return l2norm(v)

    @torch.no_grad()
    def text(self, s):
        tok = self.tokenizer([s]).to(self.device)
        with self.lock:
            v = self.model.encode_text(tok)[0].float().cpu().numpy()
        return l2norm(v)
