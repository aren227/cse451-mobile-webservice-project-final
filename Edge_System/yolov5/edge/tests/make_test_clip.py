"""Unity 데이터가 나오기 전 E2E 확인용 합성 영상 생성.

data/images 의 bus.jpg·zidane.jpg 에서 YOLOv5로 사람을 잘라 그린 거리 배경 위로 움직임 (cam01, cam02).
→ <out>/cam01.mp4, cam02.mp4 (H.264 yuv420p 15fps), manifest.json (contracts §4.1 형식 일부), schedule.json (등장 구간)

    python -m edge.tests.make_test_clip --out /tmp/edge_test
"""
import argparse
import json
import math
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np

from edge.vocab import YOLO_DIR

W, H, FPS, SEC = 1280, 720, 15, 20


def background(seed):
    """간단한 거리 배경: 하늘, 건물, 인도, 도로 + 노이즈"""
    rng = np.random.default_rng(seed)
    img = np.zeros((H, W, 3), np.uint8)
    for y in range(H):  # 하늘 그라데이션
        img[y] = (200 - y // 8, 180 - y // 10, 150 - y // 12)
    x = 0
    while x < W:  # 건물
        bw, bh = int(rng.integers(120, 260)), int(rng.integers(200, 380))
        col = tuple(int(v) for v in rng.integers(70, 170, 3))
        cv2.rectangle(img, (x, 430 - bh), (x + bw, 430), col, -1)
        for wy in range(430 - bh + 20, 420, 45):
            for wx in range(x + 15, x + bw - 25, 40):
                cv2.rectangle(img, (wx, wy), (wx + 20, wy + 25), (60, 60, 50), -1)
        x += bw + int(rng.integers(5, 30))
    cv2.rectangle(img, (0, 430), (W, 560), (150, 150, 155), -1)  # 인도
    cv2.rectangle(img, (0, 560), (W, H), (70, 70, 75), -1)  # 도로
    for lx in range(0, W, 160):
        cv2.rectangle(img, (lx, 635), (lx + 80, 645), (220, 220, 220), -1)
    noise = rng.normal(0, 4, img.shape)
    return np.clip(img + noise, 0, 255).astype(np.uint8)


def cutouts():
    """샘플 이미지에서 사람 크롭 + 가장자리 부드러운 마스크"""
    from edge.detector import Detector

    det = Detector(device="cpu", conf=0.5)
    out = []
    for name in ("bus.jpg", "zidane.jpg"):
        im = cv2.imread(str(YOLO_DIR / "data/images" / name))
        for *b, _cf, c in det.detect([im])[0]:
            if int(c) != 0:
                continue
            x1, y1, x2, y2 = (int(v) for v in b)
            crop = im[y1:y2, x1:x2].copy()
            m = np.zeros(crop.shape[:2], np.float32)
            pad = max(2, min(crop.shape[:2]) // 25)
            m[pad:-pad, pad:-pad] = 1.0
            m = cv2.GaussianBlur(m, (0, 0), pad)
            out.append({"src": name, "box": [x1, y1, x2, y2], "img": crop, "mask": m})
    return out


def paste(frame, person, cx, bottom, height):
    img, m = person["img"], person["mask"]
    s = height / img.shape[0]
    w = max(1, int(img.shape[1] * s))
    img = cv2.resize(img, (w, height), interpolation=cv2.INTER_AREA)
    m = cv2.resize(m, (w, height))[..., None]
    x1, y1 = int(cx - w / 2), int(bottom - height)
    fx1, fy1, fx2, fy2 = max(0, x1), max(0, y1), min(W, x1 + w), min(H, y1 + height)
    if fx1 >= fx2 or fy1 >= fy2:
        return None
    roi = frame[fy1:fy2, fx1:fx2].astype(np.float32)
    pi = img[fy1 - y1:fy2 - y1, fx1 - x1:fx2 - x1].astype(np.float32)
    pm = m[fy1 - y1:fy2 - y1, fx1 - x1:fx2 - x1]
    frame[fy1:fy2, fx1:fx2] = (pi * pm + roi * (1 - pm)).astype(np.uint8)
    return [fx1, fy1, fx2, fy2]


def schedule(n_people, flip):
    """등장 계획: (사람 번호, 시작초, 끝초, x 시작, x 끝, 바닥 y, 키 px)"""
    plan = [
        (0, 1.0, 9.0, -80, 1360, 650, 300),    # 왼→오 보행
        (1, 4.0, 14.0, 1360, -80, 600, 270),   # 오→왼, 7초쯤 0번과 교차
        (2, 2.0, 18.0, 180, 260, 560, 330),    # 거의 서 있음 (긴 트랙 → 중간 전송 확인)
        (3, 10.0, 10.6, 900, 930, 640, 260),   # 0.6초만 등장 (짧은 트랙 제외 확인)
        (4, 12.0, 19.5, 500, 1100, 700, 340),  # 천천히 왼→오
    ]
    plan = [p for p in plan if p[0] < n_people]
    if flip:  # cam02: 좌우 반전 + 2초 늦게
        plan = [(i, t0 + 2, min(t1 + 2, SEC), W - xa, W - xb, by, h) for i, t0, t1, xa, xb, by, h in plan]
    return plan


def make(out, cam, people, flip, seed):
    bg = background(seed)
    tmp = out / f"{cam}_raw.mp4"
    vw = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    plan = schedule(len(people), flip)
    gt = []
    rng = np.random.default_rng(seed)
    for f in range(FPS * SEC):
        t = f / FPS
        frame = bg.copy()
        objs = []
        for i, t0, t1, xa, xb, by, h in sorted(plan, key=lambda p: p[5]):  # 뒤(위쪽)부터 그림
            if not t0 <= t < t1:
                continue
            a = (t - t0) / (t1 - t0)
            cx = xa + (xb - xa) * a
            bob = 4 * math.sin(2 * math.pi * 2 * t)  # 걸음 흔들림
            box = paste(frame, people[i], cx, by + bob, h)
            if box:
                objs.append({"pid": f"T{i}", "bbox": box})
        frame = np.clip(frame + rng.normal(0, 2, frame.shape), 0, 255).astype(np.uint8)
        vw.write(frame)
        gt.append({"f": f, "objs": objs})
    vw.release()
    # 계약 형식(H.264, yuv420p)으로 재인코딩
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-r", str(FPS), str(out / f"{cam}.mp4")], check=True)
    tmp.unlink()
    return plan, gt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    people = cutouts()
    print("사람 크롭:", [(p["src"], p["box"]) for p in people])
    sched = {}
    for cam, flip, seed in (("cam01", False, 1), ("cam02", True, 2)):
        plan, gt = make(out, cam, people, flip, seed)
        sched[cam] = [{"pid": f"T{i}", "t_in": t0, "t_out": t1, "height_px": h} for i, t0, t1, *_, h in plan]
        (out / "gt").mkdir(exist_ok=True)
        with open(out / "gt" / f"{cam}.jsonl", "w") as fp:
            for row in gt:
                fp.write(json.dumps(row) + "\n")
    for i, p in enumerate(people):
        cv2.imwrite(str(out / f"person_T{i}.jpg"), p["img"])
    manifest = {
        "scenario_id": "T0", "seed": 0, "start_time": "2026-12-05T14:00:00+09:00", "duration_sec": SEC, "fps": FPS,
        "resolution": [W, H],
        "cameras": [{"id": "cam01", "name": "테스트 카메라 1", "x": 0.0, "y": 0.0, "height_m": 3.5, "yaw_deg": 0.0,
                     "pitch_deg": 20.0, "fov_deg": 65.0, "video": "cam01.mp4"},
                    {"id": "cam02", "name": "테스트 카메라 2", "x": 30.0, "y": 0.0, "height_m": 3.5, "yaw_deg": 0.0,
                     "pitch_deg": 20.0, "fov_deg": 65.0, "video": "cam02.mp4"}],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    (out / "schedule.json").write_text(json.dumps(sched, indent=2))
    print("완료:", out, shutil.disk_usage(out).free // 2**30, "GB free")


if __name__ == "__main__":
    main()
