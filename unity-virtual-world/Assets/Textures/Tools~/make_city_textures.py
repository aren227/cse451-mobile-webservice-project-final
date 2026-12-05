#!/usr/bin/env python3
# 가상 도시 텍스처 준비: CC0 맵 복사 + MetalSmooth(R=금속도, A=1-거칠기) 생성 + HDRI 축소
# + 생성 텍스처(창문 파사드 키트, 1층 상가 정면 아틀라스, 한글 간판 아틀라스, 아파트 동 번호, 차선 도색, 점자블록)
# 실행 (Pillow·numpy·opencv 필요, 예: Edge_System/yolov5/.venv):
#   python -I make_city_textures.py --cc0-src <압축 푼 폴더> --hdr <hdr 파일> --out <Assets/Textures> \
#          --font /System/Library/Fonts/AppleSDGothicNeo.ttc
# 결정적: 같은 입력이면 같은 출력 (난수 seed 고정)
import argparse
import os
import shutil

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- CC0 세트 (폴더 이름 → 저장 이름)
CC0_SETS = {
    "Road012A": "Road012A_2K", "PavingStones073": "PavingStones073_2K",
    "Concrete030": "Concrete030_1K", "Concrete049": "Concrete049_1K",
    "Grass004": "Grass004_1K", "Gravel005": "Gravel005_1K",
    "Bricks080B": "Bricks080B_1K", "PaintedPlaster006": "PaintedPlaster006_1K",
    "Plaster005": "Plaster005_1K", "Tiles009": "Tiles009_1K", "Facade018A": "Facade018A_1K",
    "Planks012": "Planks012_1K", "Bark014": "Bark014_1K", "RoofingTiles012B": "RoofingTiles012B_1K",
}
REENCODE_BYTES = 3_000_000   # 이보다 큰 JPG는 같은 해상도로 q90 재압축 (용량 절약)


def jpg(path, img, q=90):
    cv2.imwrite(path, img, [cv2.IMWRITE_JPEG_QUALITY, q])


def png(path, img):
    cv2.imwrite(path, img, [cv2.IMWRITE_PNG_COMPRESSION, 9])


def src_file(src, folder, suffix):
    p = os.path.join(src, folder, f"{folder}-JPG_{suffix}.jpg")
    return p if os.path.isfile(p) else None


def copy_cc0(src, out):
    for name, folder in CC0_SETS.items():
        d = os.path.join(out, "CC0", name)
        os.makedirs(d, exist_ok=True)
        for suffix, dst in (("Color", "Color"), ("NormalGL", "NormalGL"), ("AmbientOcclusion", "AO")):
            p = src_file(src, folder, suffix)
            if p is None:
                continue
            dp = os.path.join(d, f"{name}_{dst}.jpg")
            if os.path.getsize(p) > REENCODE_BYTES:
                jpg(dp, cv2.imread(p, cv2.IMREAD_UNCHANGED), 90)
            else:
                shutil.copyfile(p, dp)
        rough = cv2.imread(src_file(src, folder, "Roughness"), cv2.IMREAD_GRAYSCALE)
        mp = src_file(src, folder, "Metalness")
        metal = cv2.imread(mp, cv2.IMREAD_GRAYSCALE) if mp else np.zeros_like(rough)
        size = 1024 if name == "Facade018A" else 512
        rough = cv2.resize(rough, (size, size), interpolation=cv2.INTER_AREA)
        metal = cv2.resize(metal, (size, size), interpolation=cv2.INTER_AREA)
        z = np.zeros_like(rough)
        png(os.path.join(d, f"{name}_MetalSmooth.png"), np.dstack([z, z, metal, 255 - rough]))  # BGRA
        print("cc0", name)


def hdri(hdr, out):
    d = os.path.join(out, "HDRI")
    os.makedirs(d, exist_ok=True)
    h = cv2.imread(hdr, cv2.IMREAD_ANYDEPTH | cv2.IMREAD_COLOR).astype(np.float32)
    lum = h @ np.array([0.11, 0.59, 0.30], np.float32)
    H, W = lum.shape
    w = np.sin((np.arange(H) + 0.5) / H * np.pi)[:, None]  # 입체각 가중
    sun = lum > 50
    print(f"hdri sun energy share {float((lum * w * sun).sum() / (lum * w).sum()):.3f}")
    # 태양 원반은 Directional Light가 맡으므로 잘라 둠 (환경광에 해가 두 번 들어가지 않게)
    h = np.minimum(h, 50.0)
    small = cv2.resize(h, (2048, 1024), interpolation=cv2.INTER_AREA)
    name = os.path.splitext(os.path.basename(hdr))[0].replace("_4k", "_2k")
    cv2.imwrite(os.path.join(d, name + ".hdr"), small)
    print("hdri", name)


# ---------------------------------------------------------------- 공용 도우미
def load_set(src, name):
    folder = CC0_SETS[name]
    col = cv2.imread(src_file(src, folder, "Color")).astype(np.float32) / 255
    nrm = cv2.imread(src_file(src, folder, "NormalGL")).astype(np.float32) / 255
    rough = cv2.imread(src_file(src, folder, "Roughness"), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
    ap = src_file(src, folder, "AmbientOcclusion")
    ao = cv2.imread(ap, cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255 if ap else np.ones_like(rough)
    return col, nrm, rough, ao


def tile(img, tx, ty, W, H):
    cw, ch = W // tx, H // ty
    t = cv2.resize(img, (cw, ch), interpolation=cv2.INTER_AREA)
    reps = (ty, tx) + (() if t.ndim == 2 else (1,))
    return np.tile(t, reps)


def decode_n(bgr):  # OpenGL 노멀 (B=z, G=y, R=x) → xyz
    n = np.dstack([bgr[..., 2], bgr[..., 1], bgr[..., 0]]) * 2 - 1
    return n / np.linalg.norm(n, axis=2, keepdims=True)


def encode_n(n):
    n = n / np.linalg.norm(n, axis=2, keepdims=True)
    c = np.clip((n + 1) * 0.5 * 255 + 0.5, 0, 255).astype(np.uint8)
    return np.dstack([c[..., 2], c[..., 1], c[..., 0]])


def height_normal(hm, ppm, blur=1.2, max_slope=3.0):
    hm = cv2.GaussianBlur(hm, (0, 0), blur)
    dx = (np.roll(hm, -1, 1) - np.roll(hm, 1, 1)) * ppm / 2
    dy_up = (np.roll(hm, 1, 0) - np.roll(hm, -1, 0)) * ppm / 2   # 행이 아래로 증가 → 위쪽 기울기
    dx, dy_up = np.clip(dx, -max_slope, max_slope), np.clip(dy_up, -max_slope, max_slope)
    n = np.dstack([-dx, -dy_up, np.ones_like(hm)])
    return n / np.linalg.norm(n, axis=2, keepdims=True)


def whiteout(a, b):
    n = np.dstack([a[..., 0] + b[..., 0], a[..., 1] + b[..., 1], a[..., 2] * b[..., 2]])
    return n / np.linalg.norm(n, axis=2, keepdims=True)


def cavity_ao(hm, ppm, k=5.0):
    c = cv2.GaussianBlur(hm, (0, 0), 0.08 * ppm) - hm
    return np.clip(1 - k * np.maximum(c, 0), 0.35, 1)


class Canvas:
    """미터 좌표(y 위쪽)로 사각형을 칠하는 도우미. kind: 0 벽,1 테두리,2 유리,3 창틀,4 창턱,5 패널"""

    def __init__(self, W, H, ppm):
        self.W, self.H, self.ppm = W, H, ppm
        self.col = np.zeros((H, W, 3), np.float32)
        self.hm = np.zeros((H, W), np.float32)
        self.kind = np.zeros((H, W), np.uint8)
        self.smooth = np.zeros((H, W), np.float32)
        self.metal = np.zeros((H, W), np.float32)

    def sl(self, x0, y0, x1, y1):
        p = self.ppm
        c0, c1 = int(round(x0 * p)), int(round(x1 * p))
        r0, r1 = int(round(self.H - y1 * p)), int(round(self.H - y0 * p))
        return slice(max(r0, 0), min(r1, self.H)), slice(max(c0, 0), min(c1, self.W))

    def rect(self, x0, y0, x1, y1, kind, color=None, h=0.0, smooth=0.4, metal=0.0):
        s = self.sl(x0, y0, x1, y1)
        self.kind[s] = kind
        self.hm[s] = h
        if color is not None:
            self.col[s] = np.array(color[::-1], np.float32)  # RGB → BGR
        self.smooth[s] = smooth
        self.metal[s] = metal
        return s


def glass_fill(rng, h, w, interior_tint=(0.10, 0.09, 0.08)):
    """창 안쪽 모습: 어두운 유리 / 커튼 / 블라인드 / 실내 (BGR, sRGB 0~1)"""
    r = rng.random()
    yy = np.linspace(1, 0, h)[:, None, None]
    base = np.array([0.20, 0.16, 0.13], np.float32) * (0.75 + 0.35 * yy)  # 위가 조금 밝음
    img = np.broadcast_to(base, (h, w, 3)).copy()
    if r < 0.38:
        pass
    elif r < 0.70:  # 커튼 (주름)
        c = [np.array(x, np.float32) for x in ([0.72, 0.80, 0.86], [0.85, 0.86, 0.85], [0.62, 0.66, 0.72], [0.70, 0.72, 0.60])][rng.integers(4)]
        xs = np.arange(w)
        folds = 0.82 + 0.18 * np.sin(xs / max(3.0, w / 9.0) * np.pi)[None, :, None]
        cover = rng.choice([0.5, 0.65, 1.0])
        side = rng.integers(3)
        m = np.zeros((1, w, 1), np.float32)
        cw = int(w * cover / (2 if side == 2 else 1))
        if side == 0: m[:, :cw] = 1
        elif side == 1: m[:, w - cw:] = 1
        else: m[:, :cw] = 1; m[:, w - cw:] = 1
        img = img * (1 - m) + (c * folds * 0.62) * m
    elif r < 0.90:  # 블라인드
        low = int(h * rng.uniform(0.35, 1.0))
        stripes = ((np.arange(h) // 4) % 2 == 0).astype(np.float32)[:, None, None]
        b = np.array([0.66, 0.68, 0.68], np.float32) * (0.55 + 0.1 * stripes)
        img[:low] = np.broadcast_to(b[:low] if b.ndim == 3 else b, (low, w, 3))
    else:  # 실내 (따뜻한 어둠 + 천장 등)
        img[:] = np.array(interior_tint[::-1], np.float32) * (0.8 + 0.4 * yy)
        img[: max(2, h // 10)] *= 1.8
    return img


# ---------------------------------------------------------------- 창문 파사드 키트 (4칸 × 2층, 칸 3m, 층 3m)
KITS = {
    # 빌라·상가주택: 붉은 벽돌 + 흰 테두리 + 미닫이 2짝
    "FacadeBrick": dict(wall="Bricks080B", wall_tile=1.5, style="punched", ww=1.5, wh=1.4, sill=0.95, nv=1,
                        frame=(0.88, 0.88, 0.86), frame_metal=0.0, trim=0.08, tint=(1.0, 1.0, 1.0)),
    # 오래된 상가: 칠한 미장 + 진회색 알루미늄 창
    "FacadePainted": dict(wall="PaintedPlaster006", wall_tile=3.0, style="punched", ww=1.8, wh=1.3, sill=1.0, nv=1,
                          frame=(0.30, 0.31, 0.33), frame_metal=0.6, trim=0.05, tint=(0.97, 0.95, 0.92)),
    # 사무실·보건소: 흰 석재 타일 + 띠창
    "FacadeTiles": dict(wall="Tiles009", wall_tile=3.0, style="ribbon", y0=0.95, y1=2.55, pane=1.5,
                        frame=(0.24, 0.26, 0.29), frame_metal=0.7, trim=0.06, tint=(0.96, 0.96, 0.95)),
    # 아파트: 흰 미장 + 확장형 발코니 창 + 층 띠
    "FacadeApt": dict(wall="Plaster005", wall_tile=3.0, style="balcony", frame=(0.92, 0.92, 0.90), frame_metal=0.0,
                      trim=0.06, tint=(1.0, 0.99, 0.96)),
    # 학교: 크림색 미장 + 넓은 3짝 창
    "FacadeSchool": dict(wall="Plaster005", wall_tile=3.0, style="punched", ww=2.4, wh=1.7, sill=0.85, nv=2,
                         frame=(0.90, 0.90, 0.88), frame_metal=0.0, trim=0.07, tint=(1.0, 0.92, 0.78)),
}


def facade_kit(src, out, name, k, seed):
    rng = np.random.default_rng(seed)
    NB, NF, bw, fh = 4, 2, 3.0, 3.0
    W, H = 2048, 1024
    ppm = W / (NB * bw)
    col, nrm, rough, ao = load_set(src, k["wall"])
    tx, ty = int(round(NB * bw / k["wall_tile"])), int(round(NF * fh / k["wall_tile"]))
    cv_ = Canvas(W, H, ppm)
    cv_.col = tile(col, tx, ty, W, H) * np.array(k["tint"][::-1], np.float32)
    wall_n = decode_n(tile(nrm, tx, ty, W, H))
    cv_.smooth = 1 - tile(rough, tx, ty, W, H)
    wall_ao = tile(ao, tx, ty, W, H)
    fr, fm, t = k["frame"], k["frame_metal"], k["trim"]
    sill_c = (0.66, 0.64, 0.61)

    def pane(x0, y0, x1, y1):
        s = cv_.rect(x0, y0, x1, y1, 2, None, -0.10, 0.93, 0.0)
        hh, ww_ = cv_.col[s].shape[:2]
        if hh > 0 and ww_ > 0:
            cv_.col[s] = glass_fill(rng, hh, ww_)

    def frame_box(x0, y0, x1, y1, fw=0.045):
        for r in ((x0, y0, x1, y0 + fw), (x0, y1 - fw, x1, y1), (x0, y0, x0 + fw, y1), (x1 - fw, y0, x1, y1)):
            cv_.rect(*r, 3, fr, -0.06, 0.5, fm)

    for j in range(NF):
        fy = j * fh
        if k["style"] == "ribbon":
            y0, y1 = fy + k["y0"], fy + k["y1"]
            cv_.rect(0, y0 - t, W / ppm, y1 + t, 1, fr, 0.02, 0.5, fm)
            n = int(round(NB * bw / k["pane"]))
            for i in range(n):
                x0, x1 = i * k["pane"], (i + 1) * k["pane"]
                pane(x0, y0, x1, y1)
                frame_box(x0 - 0.03, y0, x1 + 0.03, y1, 0.05)
            continue
        for i in range(NB):
            bx = i * bw
            if k["style"] == "punched":
                ww, wh = k["ww"], k["wh"]
                x0, y0 = bx + (bw - ww) / 2, fy + k["sill"]
                x1, y1 = x0 + ww, y0 + wh
                cv_.rect(x0 - t, y0 - t, x1 + t, y1 + t, 1, fr, 0.03, 0.45, fm)
                nseg = k["nv"] + 1
                for p in range(nseg):
                    pane(x0 + p * ww / nseg, y0, x0 + (p + 1) * ww / nseg, y1)
                    frame_box(x0 + p * ww / nseg, y0, x0 + (p + 1) * ww / nseg, y1)
                cv_.rect(x0 - t - 0.06, y0 - t - 0.07, x1 + t + 0.06, y0 - t, 4, sill_c, 0.07, 0.3)
            else:  # balcony
                y0, y1 = fy + 1.0, fy + 2.6
                x0, x1 = bx + 0.14, bx + bw - 0.14
                cv_.rect(x0 - t, y0 - t, x1 + t, y1 + t, 1, fr, 0.02, 0.45, fm)
                nseg = 4
                for p in range(nseg):
                    pane(x0 + p * (x1 - x0) / nseg, y0, x0 + (p + 1) * (x1 - x0) / nseg, y1)
                    frame_box(x0 + p * (x1 - x0) / nseg, y0, x0 + (p + 1) * (x1 - x0) / nseg, y1, 0.04)
                # 난간 아래 벽(살짝 다른 흰색 패널)
                cv_.rect(x0, fy + 0.12, x1, y0 - t, 5, (0.90, 0.90, 0.88), 0.01, 0.35)
        if k["style"] == "balcony":  # 층 띠 (슬래브)
            cv_.rect(0, fy + 2.80, W / ppm, fy + 3.0, 5, (0.95, 0.95, 0.94), 0.05, 0.35)
            cv_.rect(0, fy, W / ppm, fy + 0.12, 5, (0.95, 0.95, 0.94), 0.05, 0.35)

    feat_n = height_normal(cv_.hm, ppm)
    base_n = wall_n.copy()
    base_n[cv_.kind != 0] = (0, 0, 1)
    n = whiteout(base_n, feat_n)
    a = wall_ao * cavity_ao(cv_.hm, ppm)
    a[cv_.kind == 2] *= 0.85
    col8 = np.clip(cv_.col * 255 + 0.5, 0, 255).astype(np.uint8)
    d = os.path.join(out, "Generated")
    jpg(os.path.join(d, f"{name}_Color.jpg"), col8, 90)
    jpg(os.path.join(d, f"{name}_NormalGL.jpg"), encode_n(n), 92)
    half = (W // 2, H // 2)
    jpg(os.path.join(d, f"{name}_AO.jpg"), cv2.resize((a * 255).astype(np.uint8), half, interpolation=cv2.INTER_AREA), 90)
    ms_a = cv2.resize((np.clip(cv_.smooth, 0, 1) * 255).astype(np.uint8), half, interpolation=cv2.INTER_AREA)
    ms_r = cv2.resize((cv_.metal * 255).astype(np.uint8), half, interpolation=cv2.INTER_AREA)
    z = np.zeros_like(ms_a)
    png(os.path.join(d, f"{name}_MetalSmooth.png"), np.dstack([z, z, ms_r, ms_a]))
    print("kit", name)


# ---------------------------------------------------------------- 간판 아틀라스 (2열 × 14행, 칸 1024×146, 7:1)
SIGNS = [
    ("편의점", "24시", (0, 140, 90), (255, 255, 255), None),
    ("행복약국", "PHARMACY", (255, 255, 255), (0, 140, 70), "cross"),
    ("카페 봄날", "COFFEE & BAKERY", (70, 45, 30), (245, 230, 200), None),
    ("제일부동산", "공인중개사사무소", (20, 40, 95), (250, 210, 40), None),
    ("헤어살롱 미용실", None, (120, 50, 130), (255, 255, 255), None),
    ("엄마손 분식", "김밥·떡볶이·라면", (245, 140, 20), (255, 255, 255), None),
    ("바삭치킨", "치킨·호프", (200, 30, 30), (255, 255, 255), None),
    ("한빛은행", None, (0, 80, 160), (255, 255, 255), "circle"),
    ("백조세탁", "세탁·수선", (40, 150, 210), (255, 255, 255), None),
    ("밝은안경", "안경·콘택트렌즈", (250, 250, 248), (20, 20, 20), None),
    ("한우 정육점", None, (140, 20, 20), (255, 230, 120), None),
    ("꽃집 플로라", None, (240, 160, 180), (30, 90, 40), None),
    ("행복마트", "농수산물·생활용품", (250, 200, 0), (200, 20, 20), None),
    ("미소치과", "치과의원", (255, 255, 255), (0, 130, 140), None),
    ("중앙보건소", None, (30, 90, 170), (255, 255, 255), "cross_w"),
    ("중앙동 행정복지센터", None, (40, 100, 80), (255, 255, 255), None),
    ("중앙초등학교", None, (30, 80, 40), (255, 255, 255), None),
    ("지하철 중앙역", "2번 출구", (0, 80, 180), (255, 255, 255), "circle"),
    ("중앙시장", "전통시장", (180, 30, 30), (255, 220, 60), None),
    ("수학학원", "초·중·고", (255, 255, 255), (20, 40, 110), None),
    ("휴대폰 할인매장", None, (20, 20, 20), (255, 220, 0), None),
    ("베이커리 밀", None, (245, 235, 210), (110, 70, 40), None),
    ("24시 국밥집", "순대국밥", (25, 25, 25), (255, 255, 255), None),
    ("노래연습장", None, (60, 20, 80), (255, 110, 200), None),
    ("떡집", "떡·한과", (190, 225, 170), (40, 60, 30), None),
    ("반찬가게", None, (235, 220, 190), (110, 60, 20), None),
    ("알뜰 생활용품", None, (230, 60, 60), (255, 255, 255), None),
]
SIGN_COLS, SIGN_ROWS, SIGN_W, SIGN_H = 2, 14, 1024, 146


def fit_font(fontpath, text, max_w, max_h, index):
    size = max_h
    while size > 8:
        f = ImageFont.truetype(fontpath, size, index=index)
        b = f.getbbox(text)
        if b[2] - b[0] <= max_w and b[3] - b[1] <= max_h:
            return f
        size -= 2
    return ImageFont.truetype(fontpath, 8, index=index)


def draw_centered(d, box, text, font, fill, stroke=0, stroke_fill=None):
    b = d.textbbox((0, 0), text, font=font, stroke_width=stroke)
    x = box[0] + (box[2] - box[0] - (b[2] - b[0])) / 2 - b[0]
    y = box[1] + (box[3] - box[1] - (b[3] - b[1])) / 2 - b[1]
    d.text((x, y), text, font=font, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)


def sign_atlas(out, font):
    img = Image.new("RGB", (SIGN_COLS * SIGN_W, 2048), (60, 62, 66))
    d = ImageDraw.Draw(img)
    for i, (main, sub, bg, fg, icon) in enumerate(SIGNS):
        cx, cy = (i % SIGN_COLS) * SIGN_W, (i // SIGN_COLS) * SIGN_H
        d.rectangle([cx, cy, cx + SIGN_W - 1, cy + SIGN_H - 1], fill=tuple(int(c * 0.75) for c in bg))
        d.rectangle([cx + 6, cy + 6, cx + SIGN_W - 7, cy + SIGN_H - 7], fill=bg)
        # 위쪽이 조금 밝은 광택
        for yy in range(6, 40):
            a = (40 - yy) / 34 * 0.10
            col = tuple(min(255, int(c + (255 - c) * a)) for c in bg)
            d.line([cx + 6, cy + yy, cx + SIGN_W - 7, cy + yy], fill=col)
        x0, x1 = cx + 40, cx + SIGN_W - 40
        if icon:
            r = 46
            ix, iy = cx + 40 + r, cy + SIGN_H // 2
            if icon.startswith("cross"):
                c = (255, 255, 255) if icon == "cross_w" else fg
                d.rectangle([ix - 12, iy - 38, ix + 12, iy + 38], fill=c)
                d.rectangle([ix - 38, iy - 12, ix + 38, iy + 12], fill=c)
            else:
                d.ellipse([ix - r, iy - r, ix + r, iy + r], fill=fg)
                d.ellipse([ix - r + 14, iy - r + 14, ix + r - 14, iy + r - 14], fill=bg)
            x0 = ix + r + 24
        heavy = 16 if len(main) <= 4 else 14
        if sub:
            sub_w = int((x1 - x0) * 0.30)
            f = fit_font(font, main, x1 - x0 - sub_w - 30, 96, heavy)
            draw_centered(d, (x0, cy + 10, x1 - sub_w - 20, cy + SIGN_H - 10), main, f, fg)
            fs = fit_font(font, sub, sub_w, 40, 6)
            draw_centered(d, (x1 - sub_w, cy + 20, x1, cy + SIGN_H - 20), sub, fs, fg)
        else:
            f = fit_font(font, main, x1 - x0, 100, heavy)
            draw_centered(d, (x0, cy + 8, x1, cy + SIGN_H - 8), main, f, fg)
    # 마지막 칸(27)은 간판 옆면용 회색 금속
    i = SIGN_COLS * SIGN_ROWS - 1
    cx, cy = (i % SIGN_COLS) * SIGN_W, (i // SIGN_COLS) * SIGN_H
    d.rectangle([cx, cy, cx + SIGN_W - 1, cy + SIGN_H - 1], fill=(70, 72, 76))
    path = os.path.join(out, "Generated", "Signs_Color.jpg")
    img.save(path, quality=92)
    print("signs", len(SIGNS))


# ---------------------------------------------------------------- 1층 상가 정면 아틀라스 (2열 × 4행, 칸 1024×512 = 6m × 3m)
def storefront_atlas(out, font, seed=7):
    rng = np.random.default_rng(seed)
    CW, CH = 1024, 512
    ppm = CW / 6.0
    atlas_col = np.zeros((2048, 2048, 3), np.float32)
    atlas_hm = np.zeros((2048, 2048), np.float32)
    atlas_sm = np.zeros((2048, 2048), np.float32)
    atlas_mt = np.zeros((2048, 2048), np.float32)
    kinds = ["convenience", "cafe", "pharmacy", "restaurant", "salon", "realestate", "bank", "vacant"]
    for vi, kind in enumerate(kinds):
        im = Image.new("RGB", (CW, CH))
        d = ImageDraw.Draw(im)
        wall = {"convenience": (238, 240, 242), "cafe": (120, 82, 55), "pharmacy": (235, 242, 238),
                "restaurant": (205, 170, 120), "salon": (215, 205, 215), "realestate": (220, 215, 200),
                "bank": (200, 205, 210), "vacant": (55, 55, 58)}[kind]
        d.rectangle([0, 0, CW, CH], fill=wall)
        d.rectangle([0, int(CH * 0.80), CW, CH], fill=tuple(int(c * 0.55) for c in wall))  # 바닥
        if kind != "vacant":  # 천장 조명
            for x in range(60, CW, 160):
                d.rectangle([x, 18, x + 90, 30], fill=(255, 250, 235) if kind != "cafe" else (255, 200, 120))
        if kind in ("convenience", "pharmacy", "realestate"):  # 진열대 + 상품
            for row in range(4):
                y = 90 + row * 75
                d.rectangle([30, y + 52, CW - 30, y + 60], fill=(150, 150, 155))
                x = 34
                while x < CW - 40:
                    w = int(rng.integers(10, 26))
                    hgt = int(rng.integers(26, 50))
                    if kind == "pharmacy":
                        c = tuple(int(v) for v in rng.choice([[240, 240, 240], [40, 150, 90], [230, 230, 200], [60, 120, 190]]))
                    else:
                        c = tuple(int(v) for v in rng.integers(40, 250, 3))
                    d.rectangle([x, y + 52 - hgt, x + w, y + 52], fill=c)
                    x += w + int(rng.integers(2, 6))
        elif kind in ("cafe", "restaurant"):
            d.rectangle([CW - 360, 250, CW - 40, 410], fill=(70, 45, 30))  # 카운터
            for x in range(60, CW - 420, 150):  # 탁자
                d.rectangle([x, 330, x + 90, 342], fill=(60, 40, 25))
                d.rectangle([x + 40, 342, x + 50, 410], fill=(40, 30, 20))
            if kind == "restaurant":
                for x in range(80, CW - 100, 130):  # 메뉴판
                    d.rectangle([x, 70, x + 100, 150], fill=(250, 245, 230))
                    d.rectangle([x + 8, 80, x + 92, 92], fill=(200, 40, 30))
            for x in range(120, CW, 200):  # 펜던트 조명
                d.ellipse([x, 60, x + 34, 94], fill=(255, 210, 140))
        elif kind == "salon":
            for x in range(60, CW - 100, 190):
                d.rectangle([x, 80, x + 120, 260], fill=(205, 215, 222))  # 거울
                d.rectangle([x + 20, 300, x + 100, 400], fill=(40, 30, 35))  # 의자
        elif kind == "bank":
            for x in range(80, CW - 200, 230):
                d.rectangle([x, 160, x + 110, 400], fill=(70, 80, 100))  # ATM
                d.rectangle([x + 20, 190, x + 90, 250], fill=(120, 170, 210))
            d.rectangle([0, 40, CW, 70], fill=(0, 80, 160))
        img = np.asarray(im).astype(np.float32)[..., ::-1] / 255
        img = cv2.GaussianBlur(img, (0, 0), 2.2)                     # 유리 너머 → 약간 흐림
        g = img.mean(axis=2, keepdims=True)
        img = g + (img - g) * 0.7                                     # 채도 낮춤
        img *= 0.42 if kind != "vacant" else 0.35                     # 유리 뒤 → 어둡게
        refl = np.linspace(0.16, 0.02, CH)[:, None, None] * np.array([1.0, 0.92, 0.85])  # 하늘 반사 기운(BGR)
        xs = np.arange(CW)[None, :, None]
        streak = 0.05 * (np.sin(xs / 37.0 + vi) * 0.5 + 0.5) * (np.sin(xs / 11.0) > 0.6)  # 비스듬한 반사 줄
        img = img + refl + streak
        cvs = Canvas(CW, CH, ppm)
        cvs.col = img
        cvs.smooth[:] = 0.88
        fr = (0.62, 0.63, 0.65)
        # 아래 걸레받이 패널, 위 가로대, 테두리, 세로 창살, 문
        cvs.rect(0, 0, 6.0, 0.30, 5, (0.28, 0.28, 0.30), 0.02, 0.4, 0.3)
        cvs.rect(0, 2.42, 6.0, 2.52, 3, fr, 0.03, 0.6, 0.8)
        for r in ((0, 0, 6.0, 0.08), (0, 2.92, 6.0, 3.0), (0, 0, 0.08, 3.0), (5.92, 0, 6.0, 3.0)):
            cvs.rect(*r, 3, fr, 0.03, 0.6, 0.8)
        door = int(rng.integers(0, 3))
        mull = [1.5, 3.0, 4.5]
        for x in mull:
            cvs.rect(x - 0.04, 0, x + 0.04, 3.0, 3, fr, 0.03, 0.6, 0.8)
        dx0 = [0.08, 1.5, 3.0][door]
        cvs.rect(dx0 + 0.70, 0.9, dx0 + 0.74, 1.6, 3, (0.80, 0.80, 0.82), 0.05, 0.7, 0.9)  # 손잡이
        cvs.rect(dx0 + 0.76, 0.9, dx0 + 0.80, 1.6, 3, (0.80, 0.80, 0.82), 0.05, 0.7, 0.9)
        # 유리 위 시트지·종이 (텍스트)
        tim = Image.fromarray(np.clip(cvs.col[..., ::-1] * 255, 0, 255).astype(np.uint8))
        td = ImageDraw.Draw(tim)
        if kind == "realestate":
            for k_ in range(6):
                x, y = 40 + (k_ % 3) * 150, 120 + (k_ // 3) * 130
                td.rectangle([x, y, x + 120, y + 110], fill=(245, 245, 240))
                td.rectangle([x + 8, y + 8, x + 112, y + 28], fill=(200, 40, 40))
                for ln in range(4):
                    td.line([x + 10, y + 42 + ln * 16, x + 105, y + 42 + ln * 16], fill=(90, 90, 90), width=3)
            f = fit_font(font, "매매·전세·월세", 420, 60, 14)
            draw_centered(td, (520, 120, 980, 200), "매매·전세·월세", f, (250, 210, 40), 3, (20, 40, 95))
        elif kind == "vacant":
            td.rectangle([300, 140, 720, 330], fill=(250, 250, 245))
            f = fit_font(font, "임대문의", 380, 90, 16)
            draw_centered(td, (310, 150, 710, 250), "임대문의", f, (210, 30, 30))
            f = fit_font(font, "010-1234-5678", 380, 50, 6)
            draw_centered(td, (310, 255, 710, 320), "010-1234-5678", f, (30, 30, 30))
        elif kind == "convenience":
            f = fit_font(font, "24시간 영업", 300, 44, 14)
            draw_centered(td, (560, 40, 900, 90), "24시간 영업", f, (0, 140, 90))
        elif kind == "cafe":
            f = fit_font(font, "COFFEE", 260, 60, 14)
            draw_centered(td, (80, 150, 380, 230), "COFFEE", f, (245, 230, 200))
        elif kind == "pharmacy":
            td.rectangle([470, 120, 530, 300], fill=(0, 150, 70))
            td.rectangle([410, 180, 590, 240], fill=(0, 150, 70))
        elif kind == "restaurant":
            f = fit_font(font, "영업중", 200, 50, 14)
            draw_centered(td, (700, 160, 950, 230), "영업중", f, (255, 80, 60))
        cvs.col = np.asarray(tim).astype(np.float32)[..., ::-1] / 255
        ox, oy = (vi % 2) * CW, (vi // 2) * CH
        atlas_col[oy:oy + CH, ox:ox + CW] = cvs.col
        atlas_hm[oy:oy + CH, ox:ox + CW] = cvs.hm
        atlas_sm[oy:oy + CH, ox:ox + CW] = cvs.smooth
        atlas_mt[oy:oy + CH, ox:ox + CW] = cvs.metal
    d = os.path.join(out, "Generated")
    jpg(os.path.join(d, "Storefront_Color.jpg"), np.clip(atlas_col * 255 + 0.5, 0, 255).astype(np.uint8), 90)
    jpg(os.path.join(d, "Storefront_NormalGL.jpg"), encode_n(height_normal(atlas_hm, ppm)), 92)
    half = (1024, 1024)
    a = cv2.resize((atlas_sm * 255).astype(np.uint8), half, interpolation=cv2.INTER_AREA)
    m = cv2.resize((atlas_mt * 255).astype(np.uint8), half, interpolation=cv2.INTER_AREA)
    z = np.zeros_like(a)
    png(os.path.join(d, "Storefront_MetalSmooth.png"), np.dstack([z, z, m, a]))
    print("storefronts", len(kinds))


# ---------------------------------------------------------------- 아파트 동 번호 (2×2 칸, 알파)
def apt_numbers(out, font):
    img = Image.new("RGBA", (1024, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, t in enumerate(["101동", "102동", "103동", "104동"]):
        cx, cy = (i % 2) * 512, (i // 2) * 256
        f = fit_font(font, t, 460, 200, 16)
        draw_centered(d, (cx + 20, cy + 20, cx + 492, cy + 236), t, f, (25, 85, 110, 255))
    img.save(os.path.join(out, "Generated", "AptNumbers_Color.png"))
    print("apt numbers")


# ---------------------------------------------------------------- 차선 도색 (회색조, 마모), 점자블록
def road_paint(src, out, seed=3):
    rng = np.random.default_rng(seed)
    road = cv2.imread(src_file(src, CC0_SETS["Road012A"], "Color"), cv2.IMREAD_GRAYSCALE)
    road = cv2.resize(road, (1024, 1024), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    noise = np.zeros((1024, 1024), np.float32)
    for s, a in ((96, 0.6), (32, 0.3), (8, 0.15)):
        n = rng.random((1024 // s + 2, 1024 // s + 2)).astype(np.float32)
        n = cv2.resize(n, (1024 + 2 * s, 1024 + 2 * s), interpolation=cv2.INTER_CUBIC)[s:s + 1024, s:s + 1024]
        noise += a * n
    noise /= 1.05
    wear = np.clip((noise - 0.70) * 5, 0, 1) * 0.75
    paint = 0.86 + 0.06 * (road - road.mean())
    out_ = paint * (1 - wear) + (0.35 + road * 0.8) * wear
    g = np.clip(out_ * 255, 0, 255).astype(np.uint8)
    jpg(os.path.join(out, "Generated", "RoadPaint_Color.jpg"), cv2.merge([g, g, g]), 90)
    print("road paint")


def tactile(out):
    N = 512
    ppm = N / 0.6
    hm = np.zeros((N, N), np.float32)
    yy, xx = np.mgrid[0:N, 0:N].astype(np.float32)
    for ty in range(2):
        for tx in range(2):
            for j in range(6):
                for i in range(6):
                    cx = (tx * 0.3 + 0.03 + i * 0.048) * ppm
                    cy = (ty * 0.3 + 0.03 + j * 0.048) * ppm
                    r = 0.0125 * ppm
                    d2 = ((xx - cx) ** 2 + (yy - cy) ** 2) / r ** 2
                    hm = np.maximum(hm, np.where(d2 < 1, 0.005 * np.sqrt(np.clip(1 - d2, 0, 1)), 0))
    joint = ((np.abs((xx / ppm) % 0.3) < 0.004) | (np.abs((yy / ppm) % 0.3) < 0.004))
    hm[joint] = -0.002
    col = np.zeros((N, N, 3), np.float32)
    col[:] = np.array([35, 185, 225], np.float32) / 255  # BGR 노랑
    col[joint] = np.array([60, 120, 140], np.float32) / 255
    d = os.path.join(out, "Generated")
    jpg(os.path.join(d, "Tactile_Color.jpg"), (col * 255).astype(np.uint8), 90)
    jpg(os.path.join(d, "Tactile_NormalGL.jpg"), encode_n(height_normal(hm, ppm, 1.0, 2.0)), 92)
    print("tactile")


# ---------------------------------------------------------------- 탑차 짐칸 (왼쪽 3/4 = 옆면, 오른쪽 1/4 = 뒷문)
def truck_cargo(out, font):
    W, H = 2048, 512
    ppm = 1536 / 5.7
    im = Image.new("RGB", (W, H), (232, 233, 230))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 380, 1535, 420], fill=(20, 70, 150))                 # 파란 띠
    f = fit_font(font, "한빛물류", 700, 170, 16)
    draw_centered(d, (80, 120, 900, 360), "한빛물류", f, (20, 60, 140))
    f2 = fit_font(font, "전국 화물 · 1588-0000", 520, 60, 6)
    draw_centered(d, (900, 230, 1480, 320), "전국 화물 · 1588-0000", f2, (40, 40, 45))
    d.line([1536 + 256, 0, 1536 + 256, H], fill=(150, 150, 150), width=4)  # 뒷문 가운데 틈
    for x in (1536 + 200, 1536 + 312):
        d.rectangle([x, 60, x + 8, 470], fill=(170, 172, 175))             # 손잡이 막대
    for x in (1536 + 20, W - 28):
        for y in (80, 250, 420):
            d.rectangle([x, y, x + 10, y + 30], fill=(120, 120, 122))      # 경첩
    col = np.asarray(im).astype(np.float32)[..., ::-1] / 255
    yy = np.linspace(0, 1, H)[:, None, None]
    col *= 1 - 0.18 * np.clip((yy - 0.75) / 0.25, 0, 1)                  # 아래쪽 때
    hm = np.zeros((H, W), np.float32)
    xs = np.arange(1536)
    hm[:, :1536] = 0.006 * (np.abs(((xs / ppm) % 0.3) - 0.15) < 0.02)[None, :]   # 세로 골
    hm[:, 1536 + 254:1536 + 258] = -0.01
    d_ = os.path.join(out, "Generated")
    jpg(os.path.join(d_, "TruckCargo_Color.jpg"), np.clip(col * 255, 0, 255).astype(np.uint8), 90)
    jpg(os.path.join(d_, "TruckCargo_NormalGL.jpg"), encode_n(height_normal(hm, ppm, 1.0, 2.0)), 92)
    print("truck cargo")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc0-src", required=True)
    ap.add_argument("--hdr", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--font", default="/System/Library/Fonts/AppleSDGothicNeo.ttc")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "Generated"), exist_ok=True)
    only = set(a.only.split(",")) if a.only else None
    run = lambda k: only is None or k in only
    if run("cc0"): copy_cc0(a.cc0_src, a.out)
    if run("hdri"): hdri(a.hdr, a.out)
    if run("kits"):
        for i, (name, k) in enumerate(KITS.items()):
            facade_kit(a.cc0_src, a.out, name, k, 100 + i)
    if run("signs"): sign_atlas(a.out, a.font)
    if run("store"): storefront_atlas(a.out, a.font)
    if run("apt"): apt_numbers(a.out, a.font)
    if run("paint"):
        road_paint(a.cc0_src, a.out)
        tactile(a.out)
    if run("truck"): truck_cargo(a.out, a.font)


if __name__ == "__main__":
    main()
