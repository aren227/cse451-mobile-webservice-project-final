"""절차적(코드) PBR 텍스처 생성 데모: 아스팔트, 보도블록.

모든 연산을 주기 경계(np.roll, FFT)로 해서 이음새 없이 반복된다.
출력: <out>/<name>_albedo.png, _normal.png, _rough.png + preview.png(2x2 반복 + 조명)
"""
import sys
from pathlib import Path

import cv2
import numpy as np

N = 1024
rng = np.random.default_rng(7)
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
OUT.mkdir(parents=True, exist_ok=True)


def blur(img, sigma):
    """주기 경계 가우시안 블러 (FFT) → 타일링 이음새 없음"""
    fy = np.fft.fftfreq(img.shape[0])[:, None]
    fx = np.fft.fftfreq(img.shape[1])[None, :]
    g = np.exp(-2 * (np.pi * sigma) ** 2 * (fx ** 2 + fy ** 2))
    return np.real(np.fft.ifft2(np.fft.fft2(img) * g))


def fbm(octaves=6, base=64.0, gain=0.5):
    """여러 크기의 노이즈 합 (0~1)"""
    out, amp = np.zeros((N, N)), 1.0
    for o in range(octaves):
        out += amp * blur(rng.standard_normal((N, N)), base / 2 ** o)
        amp *= gain
    out -= out.min()
    return out / out.max()


def normal_map(h, strength):
    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * strength
    dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * strength
    n = np.dstack([-dx, -dy, np.ones_like(h)])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return n


def save(name, albedo, height, rough, strength):
    n = normal_map(height, strength)
    cv2.imwrite(str(OUT / f"{name}_albedo.png"), (np.clip(albedo, 0, 1)[..., ::-1] * 255).astype(np.uint8))
    cv2.imwrite(str(OUT / f"{name}_normal.png"), ((n * 0.5 + 0.5)[..., ::-1] * 255).astype(np.uint8))
    cv2.imwrite(str(OUT / f"{name}_rough.png"), (np.clip(rough, 0, 1) * 255).astype(np.uint8))
    return albedo, n


def asphalt():
    big = fbm(5, 120)
    fine = fbm(3, 6)
    # 골재 알갱이: 밝은/어두운 점
    spk = rng.random((N, N))
    stones = blur((spk > 0.985).astype(float), 1.2) * 6 - blur((spk < 0.01).astype(float), 1.0) * 4
    # 균열: 주기 경계 랜덤 워크
    crack = np.zeros((N, N))
    for _ in range(6):
        y, x = rng.integers(0, N, 2)
        ang = rng.uniform(0, 2 * np.pi)
        for _ in range(rng.integers(150, 500)):
            ang += rng.normal(0, 0.25)
            y, x = (y + np.sin(ang) * 1.5) % N, (x + np.cos(ang) * 1.5) % N
            crack[int(y), int(x)] = 1
    crack = np.clip(blur(crack, 0.8) * 4, 0, 1)
    v = 0.20 + 0.06 * (big - 0.5) + 0.04 * (fine - 0.5) + 0.05 * np.clip(stones, -1, 1) - 0.10 * crack
    albedo = np.dstack([v * 0.98, v, v * 1.03])
    height = 0.6 * fine + 0.4 * np.clip(stones, -1, 1) - 1.5 * crack
    rough = 0.85 + 0.1 * (fine - 0.5) - 0.2 * crack
    return save("asphalt", albedo, height, rough, 6.0)


def pavers():
    # 보도블록: 200x100mm 직사각형 엇갈려 쌓기, 텍스처 1장 = 8 x 16장
    bw, bh, grout = N // 8, N // 16, 5
    yy, xx = np.mgrid[0:N, 0:N]
    row = yy // bh
    xs = (xx + (row % 2) * bw // 2) % N
    col = xs // bw
    lx, ly = xs % bw, yy % bh
    edge = np.minimum(np.minimum(lx, bw - 1 - lx), np.minimum(ly, bh - 1 - ly)).astype(float)
    brick_id = (row * 131 + col * 17) % 997
    tint = rng.random(1000)[brick_id]
    # 회색 + 약간 붉은 블록 섞기
    base = np.where(tint[..., None] > 0.8, [0.55, 0.42, 0.38], [0.58, 0.57, 0.55]) * (0.85 + 0.25 * tint[..., None])
    grain = fbm(3, 3)[..., None]
    dirt = fbm(5, 90)[..., None]
    in_grout = edge < grout
    albedo = base * (0.9 + 0.2 * grain) * (0.85 + 0.2 * dirt)
    albedo = np.where(in_grout[..., None], [0.25, 0.25, 0.24], albedo)
    bevel = np.clip((edge - grout) / 6.0, 0, 1)
    height = bevel * (0.8 + 0.2 * grain[..., 0])
    rough = np.where(in_grout, 0.95, 0.75 + 0.1 * grain[..., 0])
    return save("pavers", albedo, height, rough, 3.0)


def preview(items):
    """2x2 반복 + 비스듬한 조명 → 이음새·입체감 확인용"""
    light = np.array([-0.5, -0.6, 0.62]); light /= np.linalg.norm(light)
    tiles = []
    for albedo, n in items:
        shade = np.clip(n @ light, 0, 1)[..., None] * 0.8 + 0.25
        img = np.clip(albedo * shade, 0, 1)
        img = np.tile(img, (2, 2, 1))
        tiles.append(cv2.resize(img, (1024, 1024), interpolation=cv2.INTER_AREA))
    sheet = np.hstack(tiles)
    cv2.imwrite(str(OUT / "preview.png"), (sheet[..., ::-1] * 255).astype(np.uint8))


if __name__ == "__main__":
    preview([asphalt(), pavers()])
    print("saved to", OUT)
