"""카메라별 사람 추적기 (IoU + 등속 예측, ByteTrack식 2단계 매칭).

- 트랙 시작: min_hits 프레임 연속 검출되면 확정 (그 전엔 임시 트랙)
- 트랙 종료: lost_sec 동안 안 보이면 종료
"""
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment


def iou_matrix(a, b):
    """a (n,4), b (m,4) xyxy → (n,m) IoU"""
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0])
    y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2])
    y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (area_a[:, None] + area_b[None, :] - inter + 1e-9)


@dataclass
class Track:
    tid: int  # 내부 번호 (임시 트랙 포함)
    box: np.ndarray
    first_ts: float  # 처음 검출된 시각(초)
    last_ts: float  # 마지막으로 검출된 시각(초)
    hits: int = 1
    confirmed: bool = False
    number: int | None = None  # 확정될 때 붙는 카메라별 트랙 번호 (track_id 끝자리)
    vel: np.ndarray = field(default_factory=lambda: np.zeros(4))  # 박스 좌표 속도(px/초)
    max_h: float = 0.0
    data: dict = field(default_factory=dict)  # 이벤트 계층이 쓰는 저장 공간 (베스트샷 등)

    def predict(self, ts, max_dt):
        dt = min(ts - self.last_ts, max_dt)
        return self.box + self.vel * dt

    @property
    def duration(self):
        return self.last_ts - self.first_ts


@dataclass
class TrackUpdate:
    started: list  # 이번 프레임에 확정된 트랙
    ended: list  # 이번 프레임에 종료된 트랙 (확정된 것만)
    matched: list  # (track, det_index) — 이번 프레임에 검출과 연결된 트랙


class Tracker:
    def __init__(self, min_hits=3, lost_sec=1.5, high_conf=0.4, match_iou=0.2, low_match_iou=0.4, alpha=0.6):
        self.min_hits = min_hits
        self.lost_sec = lost_sec
        self.high_conf = high_conf  # 이 conf 이상만 새 트랙 생성 / 1단계 매칭
        self.match_iou = match_iou
        self.low_match_iou = low_match_iou  # 2단계(낮은 conf 검출) 매칭 기준
        self.alpha = alpha  # 속도 갱신 비율
        self.tracks = []
        self._next_tid = 1
        self._next_number = 1

    def _match(self, tracks, boxes, idxs, ts, thr):
        """Hungarian 매칭 → [(track, det_idx)], 남은 트랙, 남은 검출"""
        if not tracks or len(idxs) == 0:
            return [], list(tracks), list(idxs)
        pred = np.stack([t.predict(ts, self.lost_sec) for t in tracks])
        iou = iou_matrix(pred, boxes[idxs])
        rows, cols = linear_sum_assignment(-iou)
        pairs, used_t, used_d = [], set(), set()
        for r, c in zip(rows, cols):
            if iou[r, c] >= thr:
                pairs.append((tracks[r], idxs[c]))
                used_t.add(r)
                used_d.add(c)
        rest_t = [t for i, t in enumerate(tracks) if i not in used_t]
        rest_d = [d for j, d in enumerate(idxs) if j not in used_d]
        return pairs, rest_t, rest_d

    def update(self, boxes, confs, ts):
        """boxes (n,4) xyxy, confs (n,), ts = 프레임 시각(초) → TrackUpdate"""
        boxes = np.asarray(boxes, dtype=float).reshape(-1, 4)
        confs = np.asarray(confs, dtype=float).reshape(-1)
        high = np.where(confs >= self.high_conf)[0]
        low = np.where(confs < self.high_conf)[0]

        # 1단계: 모든 트랙 ↔ 높은 conf 검출, 2단계: 남은 확정 트랙 ↔ 낮은 conf 검출 (가림으로 conf가 떨어진 경우)
        pairs, rest_t, rest_high = self._match(self.tracks, boxes, high, ts, self.match_iou)
        pairs2, rest_t, _ = self._match([t for t in rest_t if t.confirmed], boxes, low, ts, self.low_match_iou)
        pairs += pairs2
        rest_t = [t for t in self.tracks if all(t is not p[0] for p in pairs)]

        started = []
        for t, d in pairs:
            dt = max(ts - t.last_ts, 1e-3)
            t.vel = self.alpha * (boxes[d] - t.box) / dt + (1 - self.alpha) * t.vel
            t.box = boxes[d].copy()
            t.last_ts = ts
            t.hits += 1
            t.max_h = max(t.max_h, t.box[3] - t.box[1])
            if not t.confirmed and t.hits >= self.min_hits:
                self._confirm(t)
                started.append(t)

        # 임시 트랙은 연속으로 못 찾으면 바로 삭제 (min_hits 연속 확인 규칙)
        dead = {id(t) for t in rest_t if not t.confirmed}
        ended = [t for t in rest_t if t.confirmed and ts - t.last_ts > self.lost_sec]
        dead |= {id(t) for t in ended}
        self.tracks = [t for t in self.tracks if id(t) not in dead]

        for d in rest_high:  # 새 임시 트랙
            t = Track(self._next_tid, boxes[d].copy(), ts, ts, max_h=boxes[d][3] - boxes[d][1])
            self._next_tid += 1
            self.tracks.append(t)
            pairs.append((t, d))
            if self.min_hits <= 1:
                self._confirm(t)
                started.append(t)
        return TrackUpdate(started, ended, pairs)

    def _confirm(self, t):
        t.confirmed = True
        t.number = self._next_number
        self._next_number += 1

    def flush(self):
        """영상 끝: 남은 확정 트랙을 모두 종료"""
        ended = [t for t in self.tracks if t.confirmed]
        self.tracks = []
        return ended
