"""보고서 증빙용 표시: --show 미리보기 창, --all-classes 검출 클래스 로그.

macOS는 cv2.imshow / waitKey를 메인 스레드에서만 호출해야 하므로 run.py 검출 루프(메인 스레드)에서 부른다.
"""
from collections import Counter

import cv2

from .timeutil import iso_ms

GRAY = (200, 200, 200)  # 일반 검출 (클래스 conf)
GREEN = (0, 200, 0)  # 확정 트랙 (track_id)


def _label(img, text, x, y, color):
    (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
    y = max(y, h + 4)
    cv2.rectangle(img, (x, y - h - 4), (x + w + 4, y), color, -1)
    cv2.putText(img, text, (x + 2, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)


def draw(frame, det, names, tracks):
    """프레임에 검출 박스(클래스 conf), 확정 트랙(track_id), 카메라 id·시각을 그림"""
    img = frame.image.copy()
    for x1, y1, x2, y2, conf, cls in det:
        cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)), GRAY, 1)
        _label(img, f"{names[int(cls)]} {conf:.2f}", int(x1), int(y1), GRAY)
    for track_id, (x1, y1, x2, y2) in tracks:
        cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)), GREEN, 2)
        _label(img, track_id, int(x1), int(y2) + 18, GREEN)
    _label(img, f"{frame.cam}  {iso_ms(frame.t)}  frame {frame.frame_idx}", 8, 24, (255, 255, 255))
    return img


_grid = None  # --show-grid: (열 수, 창 가로 px, 시작 x, 시작 y, 카메라 순서)
_placed = set()


def set_grid(spec, cams):
    """미리보기 창을 카메라 순서대로 격자에 배치 (spec = "열,가로,x,y", 예: "2,295,0,25")"""
    global _grid
    cols, width, x0, y0 = (int(v) for v in spec.split(","))
    _grid = (cols, width, x0, y0, list(cams))


def show(frame, det, names, tracks, width=960):
    img = draw(frame, det, names, tracks)
    if _grid:
        width = _grid[1]
    s = width / img.shape[1]
    h = round(img.shape[0] * s)
    name = f"edge {frame.cam}"
    cv2.imshow(name, cv2.resize(img, (width, h)))
    if _grid and name not in _placed and frame.cam in _grid[4]:
        cols, w, x0, y0, cams = _grid
        i = cams.index(frame.cam)
        cv2.moveWindow(name, x0 + (i % cols) * w, y0 + (i // cols) * (h + 28))  # 28 = 창 제목 줄
        _placed.add(name)


def quit_pressed():
    """창을 갱신하고 q·ESC가 눌렸는지"""
    return cv2.waitKey(1) & 0xFF in (ord("q"), 27)


def close():
    cv2.destroyAllWindows()


def class_summary(det, names, min_conf=0.4):
    """검출 클래스 요약 문자열, 예: 'car×2, person×3'"""
    c = Counter(names[int(cls)] for *_, conf, cls in det if conf >= min_conf)
    return ", ".join(f"{k}×{v}" for k, v in sorted(c.items())) or "(없음)"
