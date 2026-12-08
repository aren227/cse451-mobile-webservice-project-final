#!/usr/bin/env python3
"""가짜 데이터셋 생성기 — contracts §4 형식 그대로 (Unity 출력 전 테스트용).

직선 도로(동서) + 양쪽 인도 + 골목. 카메라는 도로 양옆에 번갈아 달려 있고(핀홀 투영),
카메라 사이에는 사각지대가 있다. 인물은 asset-gen/persons.json 속성대로 단순한 사람 모양으로 그린다.
가림(키오스크·광고판·화단)과 인물끼리 가림을 vis 에 반영한다.

    python tools/make_fake_dataset.py                       # dataset/FAKE, 3대, 60초, 15fps, 1280x720
    python tools/make_fake_dataset.py --out dataset/FAKE8 --cameras 8 --duration 120 --width 640 --height 360
"""
import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from videoio import FFmpegWriter, frame_time, iso_ms, parse_iso  # noqa: E402

REPO = Path(__file__).resolve().parents[1]

# 팔레트 11색 → BGR (common/attributes.json colors)
COLOR_BGR = {
    "black": (35, 35, 35), "white": (235, 235, 235), "gray": (128, 128, 128), "red": (40, 40, 200),
    "orange": (30, 130, 245), "yellow": (40, 215, 240), "green": (60, 150, 50), "blue": (200, 120, 40),
    "purple": (140, 50, 120), "pink": (180, 140, 245), "beige": (160, 200, 225),
}
# 어휘에서 뺀 값 → 대신 쓰는 값 (색 navy·brown → black, bottom_type jeans → pants). persons.json(Unity 와 공유)은 아직 뺀 값을 씀
_VOCAB = json.load(open(REPO / "common" / "attributes.json", encoding="utf-8"))
MERGED_COLORS, MERGED_VALUES = _VOCAB["merged_colors"], _VOCAB.get("merged_values", {})


def merge_values(attrs):
    """인물 속성의 뺀 값을 대신 쓰는 값으로 바꾼 사본 → 가짜 데이터셋의 GT·그림은 지금 어휘만 씀"""
    out = {}
    for k, v in attrs.items():
        if k in ("top_color", "bottom_color"):
            v = MERGED_COLORS.get(v, v)
        out[k] = MERGED_VALUES.get(k, {}).get(v, v)
    return out
SKIN = (150, 180, 225)
CAM_NAMES = ["중앙공원 입구", "버스정류장 앞", "시장 입구", "편의점 앞", "주민센터 앞", "학교 정문", "주차장 입구", "도서관 앞"]
# 기본 인물 순서: 타깃 → 헷갈리는 인물 → 일반
DEFAULT_PIDS = ["P01", "P02", "P03", "P06", "P07", "P10", "P15", "P20", "P09", "P14", "P27", "P28"]

STREET_HALF = 3.5      # 차도 반폭 (m)
WALK_HALF = 6.5        # 인도 바깥 경계
LANE_Y = 5.0           # 인도 보행선
SIDE_LEN = 25.0        # 골목 길이
REC_MIN_H = 40         # GT 기록 최소 bbox 높이 (px)


# ---------------------------------------------------------------- 카메라
class Camera:
    """핀홀 카메라. yaw 0 = +y(북), 90 = +x(동). pitch = 아래로 숙인 각."""

    def __init__(self, cid, name, x, y, h, yaw, pitch, fov, W, H, video):
        self.id, self.name, self.x, self.y, self.h = cid, name, x, y, h
        self.yaw, self.pitch, self.fov, self.W, self.H, self.video = yaw, pitch, fov, W, H, video
        self.f = (H / 2) / math.tan(math.radians(fov) / 2)
        yr, pr = math.radians(yaw), math.radians(pitch)
        fh = np.array([math.sin(yr), math.cos(yr), 0.0])
        up = np.array([0.0, 0.0, 1.0])
        self.right = np.array([math.cos(yr), -math.sin(yr), 0.0])
        self.fwd = math.cos(pr) * fh - math.sin(pr) * up
        self.cup = math.sin(pr) * fh + math.cos(pr) * up
        self.pos = np.array([x, y, h])

    def project(self, X, Y, Z):
        d = np.array([X, Y, Z]) - self.pos
        zc = d @ self.fwd
        if zc < 0.5:
            return None
        return (self.W / 2 + self.f * (d @ self.right) / zc, self.H / 2 - self.f * (d @ self.cup) / zc, zc)

    def billboard(self, x, y, height, width):
        """세로 막대(사람·가림막)의 화면 사각형 (클리핑 전) + 깊이."""
        b, t = self.project(x, y, 0.0), self.project(x, y, height)
        if b is None or t is None:
            return None
        hpx = b[1] - t[1]
        wpx = self.f * width / b[2]
        cx = (b[0] + t[0]) / 2
        return (cx - wpx / 2, t[1], cx + wpx / 2, b[1]), b[2], hpx

    def manifest(self):
        return {"id": self.id, "name": self.name, "x": round(self.x, 2), "y": round(self.y, 2),
                "height_m": self.h, "yaw_deg": self.yaw, "pitch_deg": self.pitch, "fov_deg": self.fov,
                "video": self.video}


def render_background(cam, side_xs, street_x):
    """픽셀마다 광선-지면 교차로 배경(도로·인도·건물·하늘)을 그린다."""
    W, H = cam.W, cam.H
    u, v = np.meshgrid(np.arange(W) + 0.5, np.arange(H) + 0.5)
    a, b = (u - W / 2) / cam.f, -(v - H / 2) / cam.f
    dirs = cam.fwd[None, None, :] + a[..., None] * cam.right + b[..., None] * cam.cup
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (225, 205, 170)  # 하늘
    dz = dirs[..., 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        tg = np.where(dz < -1e-6, -cam.h / dz, np.inf)
    gx, gy = cam.x + tg * dirs[..., 0], cam.y + tg * dirs[..., 1]
    ground = np.isfinite(tg)
    ay = np.abs(gy)
    in_side = np.zeros_like(ground)
    for sx in side_xs:
        in_side |= (np.abs(gx - sx) < 2.5) & (ay > STREET_HALF) & (ay < STREET_HALF + SIDE_LEN)
    road = ground & ((ay <= STREET_HALF) | in_side)
    walk = ground & ~road & (ay <= WALK_HALF)
    plaza = ground & ~road & ~walk
    img[plaza] = (120, 150, 140)
    img[walk] = (175, 178, 182)
    tile = walk & ((np.mod(gx, 1.0) < 0.05) | (np.mod(gy, 1.0) < 0.05))
    img[tile] = (150, 152, 156)
    img[road] = (80, 78, 76)
    lane = road & (np.abs(gy) < 0.08) & (np.mod(gx, 4.0) < 2.0) & ~in_side
    img[lane] = (60, 200, 230)
    # 횡단보도 (가운데 카메라 앞)
    cross = road & (np.abs(gx - street_x) < 2.0) & (ay <= STREET_HALF) & (np.mod(gy, 1.0) < 0.5)
    img[cross] = (225, 225, 225)
    # 건물 정면: 카메라 반대편 y = ±(WALK_HALF+2.5) 평면
    by = (WALK_HALF + 2.5) * (1 if cam.yaw < 90 or cam.yaw > 270 else -1)
    dy = dirs[..., 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        tb = np.where(np.abs(dy) > 1e-6, (by - cam.y) / dy, np.inf)
    bz = cam.h + tb * dz
    bxw = cam.x + tb * dirs[..., 0]
    gap = np.zeros_like(ground)
    for sx in side_xs:
        gap |= np.abs(bxw - sx) < 2.5
    bld = (tb > 0) & (bz >= 0) & (bz <= 14) & (tb < tg) & ~gap
    shade = (np.floor(bxw / 12.0).astype(int) % 3)
    for k, col in enumerate([(150, 170, 200), (170, 160, 150), (140, 150, 160)]):
        img[bld & (shade == k)] = col
    win = bld & (np.mod(bxw, 3.0) < 1.4) & (np.mod(bz, 3.2) > 1.2) & (np.mod(bz, 3.2) < 2.6) & (bz > 3.0)
    img[win] = (110, 95, 80)
    return img


# ---------------------------------------------------------------- 인물
def make_path(t0, pts, speed, pauses=None):
    """waypoint + 속도 + 정지 → 시간 키프레임 [(t, x, y)]."""
    pauses = pauses or {}
    keys = [(t0, *pts[0])]
    t = t0
    for i in range(1, len(pts)):
        if (i - 1) in pauses:
            t += pauses[i - 1]
            keys.append((t, *pts[i - 1]))
        t += math.dist(pts[i - 1], pts[i]) / speed
        keys.append((t, *pts[i]))
    return keys


def sample_path(keys, t):
    """t 시각 위치 (없으면 None) + 이동 중 여부."""
    if t < keys[0][0] or t > keys[-1][0]:
        return None
    for (ta, xa, ya), (tb, xb, yb) in zip(keys, keys[1:]):
        if ta <= t <= tb:
            if tb - ta < 1e-9:
                return xa, ya, False
            r = (t - ta) / (tb - ta)
            return xa + r * (xb - xa), ya + r * (yb - ya), (xa, ya) != (xb, yb)
    return keys[-1][1], keys[-1][2], False


def person_height(attrs, rng):
    age, g = attrs.get("age_group"), attrs.get("gender")
    if age == "child":
        return 1.2 + rng.uniform(-0.05, 0.05)
    base = 1.74 if g == "male" else 1.62
    if age == "senior":
        base -= 0.06
    return base + rng.uniform(-0.03, 0.03)


def plan_routes(persons, cams, X, side_xs, duration, rng):
    """인물별 경로. 타깃은 정해진 경로, 헷갈리는 인물 일부는 타깃과 겹치게, 나머지는 무작위."""
    mid = cams[len(cams) // 2].x
    routes = {}
    hn = 0
    for p in persons:
        pid, role = p["pid"], p.get("role", "normal")
        jit = rng.uniform(-0.6, 0.6)
        if role == "target":
            pts = [(-X, -LANE_Y), (mid + 3, -LANE_Y), (mid + 3, LANE_Y), (X, LANE_Y)]
            routes[pid] = make_path(1.0, pts, 1.35, {1: 3.0})
        elif role == "hard_negative" and hn < 3:
            if hn == 0:  # 같은 경로, 몇 초 뒤
                pts = [(-X, -LANE_Y + jit), (mid + 4, -LANE_Y + jit), (mid + 4, LANE_Y + jit), (X, LANE_Y + jit)]
                routes[pid] = make_path(9.0, pts, 1.45)
            elif hn == 1:  # 반대 방향
                pts = [(X, LANE_Y + jit), (mid - 2, LANE_Y + jit), (mid - 2, -LANE_Y + jit), (-X, -LANE_Y + jit)]
                routes[pid] = make_path(4.0, pts, 1.3)
            else:  # 골목에서 나와 타깃 뒤를 따라감
                sx = side_xs[0] if side_xs else -X / 2
                pts = [(sx, SIDE_LEN), (sx, LANE_Y + jit), (X, LANE_Y + jit)]
                routes[pid] = make_path(14.0, pts, 1.25, {1: 2.0})
            hn += 1
        else:
            routes[pid] = random_route(X, side_xs, duration, rng)
    return routes


def random_route(X, side_xs, duration, rng):
    ends = ["west", "east"] + (["side"] if side_xs else [])
    o = rng.choice(ends)
    d = rng.choice([e for e in ends if e != o] or ["east"])
    lane = rng.choice([-1, 1]) * (LANE_Y + rng.uniform(-0.7, 0.7))

    def endpoint(kind):
        if kind == "west":
            return [(-X, lane)]
        if kind == "east":
            return [(X, lane)]
        sx = float(rng.choice(side_xs))
        sgn = 1 if lane > 0 else -1
        return [(sx, sgn * SIDE_LEN), (sx, lane)]

    pts = endpoint(o) + list(reversed(endpoint(d)))
    if rng.random() < 0.35:  # 도로 건너기
        cx = rng.uniform(-X * 0.6, X * 0.6)
        a, b = pts[-2], pts[-1]
        r = (cx - a[0]) / (b[0] - a[0]) if b[0] != a[0] else 0.5
        if 0.05 < r < 0.95:
            pts = pts[:-1] + [(cx, lane), (cx, -lane), (b[0], -b[1])]
    pauses = {}
    if rng.random() < 0.4 and len(pts) >= 2:  # 중간에 잠깐 정지
        a, b = pts[0], pts[1]
        r = rng.uniform(0.3, 0.7)
        pts = [a, (a[0] + r * (b[0] - a[0]), a[1] + r * (b[1] - a[1]))] + pts[1:]
        pauses[1] = rng.uniform(2.0, 6.0)
    return make_path(rng.uniform(0.0, duration * 0.5), pts, rng.uniform(1.0, 1.6), pauses)


def draw_person(img, box, attrs, phase, moving):
    """bbox 안에 단순한 사람 모양을 그린다 (정면 billboard)."""
    x1, y1, x2, y2 = box
    H, W = y2 - y1, x2 - x1
    if H < 6:
        return
    cx = (x1 + x2) / 2
    col = lambda k: COLOR_BGR.get(attrs.get(k) or "", (128, 128, 128))  # noqa: E731
    top, bot = col("top_color"), col("bottom_color")
    ttype, btype = attrs.get("top_type"), attrs.get("bottom_type")
    P = lambda fx, fy: (int(round(cx + fx * W)), int(round(y1 + fy * H)))  # noqa: E731
    th = lambda r: max(1, int(round(r * W)))  # noqa: E731
    sw = math.sin(phase) * 0.14 if moving else 0.0
    hip = 0.66 if ttype == "coat" else 0.54
    # 다리
    knee_y, foot_y = 0.76, 0.97
    for s in (-1, 1):
        hipp, foot = P(s * 0.12, 0.52), P(s * 0.12 + s * sw, foot_y)
        leg_col = bot if btype in ("pants", "jeans") else SKIN
        cv2.line(img, hipp, foot, leg_col, th(0.2))
        if btype == "shorts":
            cv2.line(img, hipp, P(s * 0.12 + s * sw * 0.5, knee_y - 0.05), bot, th(0.22))
        cv2.line(img, P(s * 0.12 + s * sw, foot_y - 0.02), P(s * 0.12 + s * sw + 0.06, foot_y), (30, 30, 30), th(0.16))
    if btype == "skirt":
        pts = np.array([P(-0.2, 0.52), P(0.2, 0.52), P(0.3, 0.74), P(-0.3, 0.74)], np.int32)
        cv2.fillConvexPoly(img, pts, bot)
    if btype == "jeans":
        cv2.line(img, P(-0.12, 0.6), P(-0.12 - sw, 0.9), tuple(max(0, c - 40) for c in bot), 1)
    # 팔 (소매 = 상의 색, 손 = 피부)
    for s in (-1, 1):
        sh, hand = P(s * 0.32, 0.2), P(s * 0.4 - s * sw * 0.8, 0.52)
        cv2.line(img, sh, hand, top, th(0.13))
        if ttype == "tshirt":
            mid = ((sh[0] + hand[0]) // 2, (sh[1] + hand[1]) // 2)
            cv2.line(img, mid, hand, SKIN, th(0.11))
        cv2.circle(img, hand, th(0.07), SKIN, -1)
    # 몸통
    wide = 0.4 if ttype == "padding" else 0.34
    torso = np.array([P(-wide, 0.17), P(wide, 0.17), P(wide * 0.85, hip), P(-wide * 0.85, hip)], np.int32)
    cv2.fillConvexPoly(img, torso, top)
    dark = tuple(max(0, c - 45) for c in top)
    if ttype == "padding":
        for fy in np.linspace(0.25, hip - 0.04, 4):
            cv2.line(img, P(-wide * 0.9, fy), P(wide * 0.9, fy), dark, 1)
    elif ttype in ("jacket", "coat", "cardigan"):
        cv2.line(img, P(0, 0.18), P(0, hip), dark, th(0.04 if ttype == "jacket" else 0.08))
    elif ttype == "shirt":
        cv2.fillConvexPoly(img, np.array([P(-0.1, 0.16), P(0.1, 0.16), P(0, 0.24)], np.int32), (240, 240, 240))
    elif ttype == "hoodie":
        cv2.rectangle(img, P(-0.15, hip - 0.12), P(0.15, hip - 0.04), dark, -1)
    # 머리
    hc, hr = P(0, 0.085), max(2, int(round(0.075 * H)))
    senior = attrs.get("age_group") == "senior"
    hair = (185, 185, 185) if senior else (30, 40, 55)
    if attrs.get("gender") == "female":
        cv2.ellipse(img, (hc[0], hc[1] + hr // 2), (int(hr * 1.15), int(hr * 1.5)), 0, 0, 360, hair, -1)
    if ttype == "hoodie":
        cv2.circle(img, (hc[0], hc[1] + 1), int(hr * 1.3), top, -1)
    cv2.circle(img, hc, hr, SKIN, -1)
    cv2.ellipse(img, (hc[0], hc[1] - hr // 3), (hr, int(hr * 0.7)), 0, 180, 360, hair, -1)
    hat = attrs.get("hat")
    if hat == "cap":
        cv2.ellipse(img, (hc[0], hc[1] - hr // 3), (hr + 1, hr), 0, 180, 360, (60, 40, 170), -1)
        cv2.line(img, (hc[0], hc[1] - hr // 3), (hc[0] + int(hr * 1.6), hc[1] - hr // 3), (60, 40, 170), max(1, hr // 3))
    elif hat == "beanie":
        cv2.ellipse(img, (hc[0], hc[1] - hr // 4), (hr + 1, int(hr * 1.2)), 0, 180, 360, (60, 110, 60), -1)
    elif hat == "hat":
        cv2.ellipse(img, (hc[0], hc[1] - hr // 2), (hr, int(hr * 0.9)), 0, 180, 360, (50, 70, 90), -1)
        cv2.line(img, (hc[0] - int(hr * 1.6), hc[1] - hr // 2), (hc[0] + int(hr * 1.6), hc[1] - hr // 2), (50, 70, 90), max(1, hr // 3))
    # 가방
    bag = attrs.get("bag")
    if bag == "backpack":
        cv2.rectangle(img, P(-0.48, 0.2), P(-0.36, 0.45), (40, 60, 90), -1)
        cv2.rectangle(img, P(0.36, 0.2), P(0.48, 0.45), (40, 60, 90), -1)
        for s in (-1, 1):
            cv2.line(img, P(s * 0.2, 0.17), P(s * 0.22, 0.42), (40, 60, 90), th(0.06))
    elif bag == "handbag":
        cv2.rectangle(img, P(0.3, 0.5), P(0.48, 0.62), (60, 50, 140), -1)
    elif bag == "shoulder":
        cv2.line(img, P(-0.25, 0.18), P(0.3, 0.5), (40, 40, 40), th(0.05))
        cv2.rectangle(img, P(0.22, 0.48), P(0.46, 0.6), (50, 50, 70), -1)
    elif bag == "suitcase":
        cv2.rectangle(img, P(0.3, 0.62), P(0.5, 0.95), (120, 60, 40), -1)
        cv2.line(img, P(0.4, 0.52), P(0.4, 0.62), (30, 30, 30), th(0.04))
    # 소지품
    carry = attrs.get("carry")
    if carry == "cane":
        cv2.line(img, P(-0.4 + sw * 0.8, 0.52), P(-0.46, 0.98), (30, 60, 110), th(0.05))
    elif carry == "umbrella":
        cv2.line(img, P(0.4 - sw * 0.8, 0.52), P(0.47, 0.95), (50, 30, 30), th(0.06))
        cv2.line(img, P(0.4 - sw * 0.8, 0.52), P(0.33, 0.5), (50, 30, 30), th(0.05))


# ---------------------------------------------------------------- 지도
def draw_map(cams, occluders, places, side_xs, X, mp):
    W, H = mp["width_px"], mp["height_px"]
    to_px = lambda x, y: (int(round((x - mp["origin_x"]) * mp["px_per_m"])),  # noqa: E731
                          int(round((mp["origin_y"] - y) * mp["px_per_m"])))
    img = np.full((H, W, 3), (120, 150, 140), np.uint8)
    cv2.rectangle(img, to_px(-X - 10, WALK_HALF), to_px(X + 10, -WALK_HALF), (175, 178, 182), -1)
    cv2.rectangle(img, to_px(-X - 10, STREET_HALF), to_px(X + 10, -STREET_HALF), (80, 78, 76), -1)
    for sx in side_xs:  # 골목 (도로 양쪽)
        cv2.rectangle(img, to_px(sx - 2.5, STREET_HALF + SIDE_LEN), to_px(sx + 2.5, -STREET_HALF - SIDE_LEN), (80, 78, 76), -1)
    for x in np.arange(-X - 10, X + 10, 4.0):
        cv2.line(img, to_px(x, 0), to_px(x + 2, 0), (60, 200, 230), 1)
    for o in occluders:
        cv2.rectangle(img, to_px(o["x"] - o["w"] / 2, o["y"] + 0.4), to_px(o["x"] + o["w"] / 2, o["y"] - 0.4), (60, 90, 60), -1)
    for c in cams:
        hf = math.degrees(2 * math.atan(math.tan(math.radians(c.fov) / 2) * c.W / c.H))
        p0 = to_px(c.x, c.y)
        pts = [p0]
        for a in np.linspace(c.yaw - hf / 2, c.yaw + hf / 2, 12):
            r = 16.0
            pts.append(to_px(c.x + r * math.sin(math.radians(a)), c.y + r * math.cos(math.radians(a))))
        overlay = img.copy()
        cv2.fillPoly(overlay, [np.array(pts, np.int32)], (0, 200, 255))
        img = cv2.addWeighted(overlay, 0.3, img, 0.7, 0)
        cv2.circle(img, p0, 6, (0, 0, 220), -1)
        cv2.putText(img, c.id, (p0[0] + 8, p0[1] + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 2, cv2.LINE_AA)
        cv2.putText(img, c.id, (p0[0] + 8, p0[1] + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    for i, pl in enumerate(places):
        p = to_px(pl["x"], pl["y"])
        cv2.drawMarker(img, p, (200, 0, 0), cv2.MARKER_STAR, 14, 2)
        cv2.putText(img, f"place{i + 1}", (p[0] + 6, p[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 0, 0), 1, cv2.LINE_AA)
    return img


# ---------------------------------------------------------------- GT 정리
def appearances_from_frames(frames, fps, start, cam):
    """contracts §4.3: 조건 만족 프레임 연속 구간, 1초 미만 끊김 이어붙임, 0.5초 미만 버림."""
    segs = []
    for f in frames:
        if segs and (f - segs[-1][1] - 1) < fps:
            segs[-1][1] = f
        else:
            segs.append([f, f])
    out = []
    for a, b in segs:
        if (b - a + 1) < 0.5 * fps:
            continue
        out.append({"cam": cam, "f_in": a, "f_out": b,
                    "t_in": iso_ms(frame_time(start, a, fps)), "t_out": iso_ms(frame_time(start, b, fps))})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(REPO / "dataset" / "FAKE"))
    ap.add_argument("--scenario-id", default=None, help="기본: 출력 폴더 이름")
    ap.add_argument("--cameras", type=int, default=3)
    ap.add_argument("--duration", type=float, default=60.0)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--num-persons", type=int, default=7)
    ap.add_argument("--pids", default=None, help="쉼표 구분 (기본: P01 + 헷갈리는 인물 + 일반)")
    ap.add_argument("--persons-json", default=str(REPO / "asset-gen" / "persons.json"))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--start-time", default="2026-12-05T14:00:00+09:00")
    ap.add_argument("--spacing", type=float, default=25.0, help="카메라 간격 (m)")
    ap.add_argument("--crf", type=int, default=23)
    ap.add_argument("--no-video", action="store_true", help="GT만 생성 (빠른 테스트)")
    args = ap.parse_args()

    if not 1 <= args.cameras <= len(CAM_NAMES):
        sys.exit(f"--cameras must be 1..{len(CAM_NAMES)}")
    out = Path(args.out)
    (out / "gt").mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)
    start = parse_iso(args.start_time)
    fps, W, H = args.fps, args.width, args.height
    F = int(round(args.duration * fps))

    catalog = {p["pid"]: p for p in json.load(open(args.persons_json, encoding="utf-8"))["persons"]}
    pids = args.pids.split(",") if args.pids else DEFAULT_PIDS[: args.num_persons]
    persons = [{"pid": pid, "role": catalog[pid]["role"], "attributes": merge_values(catalog[pid]["attributes"])}
               for pid in pids]
    if not any(p["role"] == "target" for p in persons):
        persons[0]["role"] = "target"
    target = next(p["pid"] for p in persons if p["role"] == "target")

    # 카메라 배치: 도로 따라 일정 간격, 남/북 번갈아
    N = args.cameras
    X = (N - 1) / 2 * args.spacing + 20.0
    cams = []
    for i in range(N):
        cx = (i - (N - 1) / 2) * args.spacing
        north = i % 2 == 1
        cams.append(Camera(f"cam{i + 1:02d}", CAM_NAMES[i], cx, 9.0 if north else -9.0, 3.5,
                           180.0 if north else 0.0, 25.0, 62.0, W, H, f"cam{i + 1:02d}.mp4"))
    side_xs = [(cams[i].x + cams[i + 1].x) / 2 for i in range(N - 1)]
    # 카메라별 고정 가림막 (키오스크 / 광고판 / 화단)
    occluders = []
    for i, c in enumerate(cams):
        sgn = 1 if c.y < 0 else -1
        kind = i % 3
        if kind == 0:
            occluders.append({"cam": c.id, "x": c.x + 2.5, "y": c.y + sgn * 2.5, "w": 1.4, "h": 2.3, "col": (60, 110, 150)})
        elif kind == 1:
            occluders.append({"cam": c.id, "x": c.x - 3.0, "y": c.y + sgn * 3.0, "w": 2.2, "h": 2.0, "col": (150, 90, 40)})
        else:
            occluders.append({"cam": c.id, "x": c.x + 1.0, "y": c.y + sgn * 2.8, "w": 5.0, "h": 0.9, "col": (50, 120, 50)})

    places = [{"name": "중앙공원", "x": -X, "y": 0.0},
              {"name": "버스정류장", "x": cams[N // 2].x, "y": WALK_HALF},
              {"name": "시장", "x": X, "y": 0.0}]
    ppm = 8.0
    mp = {"image": "map.png", "origin_x": -(X + 10), "origin_y": SIDE_LEN + 6.0, "px_per_m": ppm,
          "width_px": int(round(2 * (X + 10) * ppm)), "height_px": int(round(2 * (SIDE_LEN + 6.0) * ppm))}

    routes = plan_routes(persons, cams, X, side_xs, args.duration, rng)
    heights = {p["pid"]: person_height(p["attributes"], rng) for p in persons}
    attrs = {p["pid"]: p["attributes"] for p in persons}

    # 프레임별 위치·걸음 위상
    pos = {}
    for pid, keys in routes.items():
        dist, prev, arr = 0.0, None, []
        for f in range(F):
            s = sample_path(keys, f / fps)
            if s is None:
                arr.append(None)
                prev = None
                continue
            x, y, moving = s
            if prev is not None:
                dist += math.dist(prev, (x, y))
            prev = (x, y)
            arr.append((x, y, moving, dist / (0.75 * heights[pid] / 1.7) * math.pi))
        pos[pid] = arr

    bgs = {c.id: render_background(c, side_xs, cams[N // 2].x + 3) for c in cams}
    writers = {} if args.no_video else {c.id: FFmpegWriter(out / c.video, W, H, fps, crf=args.crf) for c in cams}
    gt_files = {c.id: open(out / "gt" / f"{c.id}.jsonl", "w", encoding="utf-8") for c in cams}
    app_frames = {(pid, c.id): [] for pid in pids for c in cams}
    MS = 4  # 가림 계산용 마스크 축소 배율
    n_objs = 0

    try:
        for f in range(F):
            tf = frame_time(start, f, fps)
            for c in cams:
                items = []  # (depth, kind, data)
                for o in occluders:
                    if o["cam"] != c.id:
                        continue
                    bb = c.billboard(o["x"], o["y"], o["h"], o["w"])
                    if bb:
                        items.append((bb[1], "occ", o, bb[0], bb[2]))
                for pid in pids:
                    s = pos[pid][f]
                    if s is None:
                        continue
                    bb = c.billboard(s[0], s[1], heights[pid], heights[pid] * 0.42)
                    if bb:
                        items.append((bb[1], "person", (pid, s), bb[0], bb[2]))
                # 가림: 가까운 것부터 덮어가며 가시율 계산
                cover = np.zeros((math.ceil(H / MS), math.ceil(W / MS)), bool)
                objs = []
                for depth, kind, data, box, hpx in sorted(items, key=lambda it: it[0]):
                    x1, y1, x2, y2 = box
                    full = max(1.0, (x2 - x1) * (y2 - y1)) / (MS * MS)
                    # 화면 안 부분만 (화면 밖은 안 보이는 것으로 계산)
                    mx1, my1 = max(0, int(x1 // MS)), max(0, int(y1 // MS))
                    mx2, my2 = int(math.ceil(min(x2, W) / MS)), int(math.ceil(min(y2, H) / MS))
                    if kind == "person" and mx2 > mx1 and my2 > my1:
                        region = cover[my1:my2, mx1:mx2]
                        vis = float((~region).sum()) / full
                        vis = max(0.0, min(1.0, vis))
                        cx1, cy1 = min(W - 1, max(0, int(round(x1)))), min(H - 1, max(0, int(round(y1))))
                        cx2, cy2 = min(W - 1, max(0, int(round(x2)))), min(H - 1, max(0, int(round(y2))))
                        trunc = x1 < 0 or y1 < 0 or x2 > W - 1 or y2 > H - 1
                        bh = cy2 - cy1
                        if vis > 0 and bh >= REC_MIN_H and cx2 - cx1 >= 2:
                            objs.append({"pid": data[0], "bbox": [cx1, cy1, cx2, cy2], "vis": round(vis, 3), "trunc": bool(trunc)})
                            if vis >= 0.3:
                                app_frames[(data[0], c.id)].append(f)
                    if mx2 > mx1 and my2 > my1:
                        cover[my1:my2, mx1:mx2] = True
                objs.sort(key=lambda o: o["pid"])
                n_objs += len(objs)
                gt_files[c.id].write(json.dumps({"f": f, "t": iso_ms(tf), "objs": objs}, ensure_ascii=False) + "\n")

                if writers:
                    img = bgs[c.id].copy()
                    for depth, kind, data, box, hpx in sorted(items, key=lambda it: -it[0]):
                        if kind == "occ":
                            x1, y1, x2, y2 = [int(round(v)) for v in box]
                            cv2.rectangle(img, (x1, y1), (x2, y2), data["col"], -1)
                            cv2.rectangle(img, (x1, y1), (x2, y2), (30, 30, 30), 2)
                        else:
                            pid, s = data
                            draw_person(img, box, attrs[pid], s[3], s[2])
                    osd = f"{c.id}  {tf.strftime('%Y-%m-%d %H:%M:%S')}"
                    sc = H / 720
                    cv2.putText(img, osd, (int(16 * sc), int(36 * sc)), cv2.FONT_HERSHEY_SIMPLEX, 0.9 * sc, (0, 0, 0), max(2, int(4 * sc)), cv2.LINE_AA)
                    cv2.putText(img, osd, (int(16 * sc), int(36 * sc)), cv2.FONT_HERSHEY_SIMPLEX, 0.9 * sc, (255, 255, 255), max(1, int(2 * sc)), cv2.LINE_AA)
                    writers[c.id].write(img)
    finally:
        for fh in gt_files.values():
            fh.close()
        for w in writers.values():
            w.close()

    # tracks.json
    tracks = {"fps": fps, "persons": {}}
    for pid in pids:
        traj = []
        for ts in range(int(args.duration) + 1):
            s = sample_path(routes[pid], float(ts))
            if s is not None:
                traj.append({"t_sec": float(ts), "x": round(s[0], 2), "y": round(s[1], 2)})
        apps = []
        for c in cams:
            apps += appearances_from_frames(app_frames[(pid, c.id)], fps, start, c.id)
        apps.sort(key=lambda a: (a["f_in"], a["cam"]))
        tracks["persons"][pid] = {"trajectory": traj, "appearances": apps}
    json.dump(tracks, open(out / "tracks.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    manifest = {
        "scenario_id": args.scenario_id or out.name,
        "seed": args.seed,
        "start_time": iso_ms(start).replace(".000", ""),
        "duration_sec": args.duration if args.duration % 1 else int(args.duration),
        "fps": fps,
        "resolution": [W, H],
        "cameras": [c.manifest() for c in cams],
        "places": places,
        "persons": persons,
        "target": target,
        "map": mp,
    }
    json.dump(manifest, open(out / "manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    cv2.imwrite(str(out / "map.png"), draw_map(cams, occluders, places, side_xs, X, mp))

    print(f"[fake] {out}  cams={N} frames={F} persons={len(pids)} gt_objs={n_objs}")
    for pid in pids:
        seq = " -> ".join(f"{a['cam']}[{a['f_in']}-{a['f_out']}]" for a in tracks["persons"][pid]["appearances"])
        print(f"  {pid} ({attrs[pid]['top_color']} {attrs[pid]['top_type']}): {seq or '(no appearance)'}")


if __name__ == "__main__":
    main()
