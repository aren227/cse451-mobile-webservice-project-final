"""트랙 시작/종료 이벤트 = Change Detection.

중간 프로젝트의 "클래스 등장 0→1" 감지를 트랙 단위로 확장: 같은 사람(같은 트랙)은 한 번만 처리.
트랙이 끝나면(또는 max_track_sec 넘게 이어지면) 베스트샷 1장을 크롭 큐로 보냄.
"""
import logging
import time
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from .bestshot import POLICIES, BestShotBuffer, Shot, crop_image, frame_image, ioa, quality
from .detector import PERSON
from .timeutil import iso_ms
from .tracker import Tracker
from .vocab import YOLO_ITEMS

log = logging.getLogger("edge.events")


@dataclass
class CropJob:
    """크롭 큐 항목 (AI 워커 입력)"""

    cam: str
    track_id: str  # {edge_id}:{camera_id}:{run_id}-{n}
    t_start: datetime
    t_end: datetime
    t_best: datetime
    frame_idx: int | None
    frame_w: int
    frame_h: int
    bbox: list
    quality: float
    yolo_items: list
    crop: np.ndarray  # 세로 256px
    frame_img: np.ndarray  # 가로 640px, bbox 표시
    created_mono: float = 0.0


class CameraEvents:
    def __init__(self, cam_id, mode, emit, metrics, edge_id="edge-1", run_id="0000", tracker_cfg=None,
                 min_track_sec=1.0, min_box_h=80, max_track_sec=20.0, item_conf=0.3, item_ioa=0.3,
                 final_improve=0.1, crop_margin=0.1, crop_height=256, frame_width=640, quality_cfg=None,
                 shot_policy="best"):
        self.cam = cam_id
        self.mode = mode
        self.track_prefix = f"{edge_id}:{cam_id}:{run_id}-"  # 실행마다 run_id가 달라 재시작해도 track_id가 안 겹침
        self.emit = emit  # CropJob을 받는 함수 (크롭 큐에 넣기)
        self.metrics = metrics
        self.tracker = Tracker(**(tracker_cfg or {}))
        self.min_track_sec = min_track_sec
        self.min_box_h = min_box_h
        self.max_track_sec = max_track_sec
        self.item_conf = item_conf
        self.item_ioa = item_ioa
        self.final_improve = final_improve  # 중간 전송 후 종료 때 이만큼 더 좋은 샷이면 갱신 전송
        self.crop_margin = crop_margin
        self.crop_height = crop_height
        self.frame_width = frame_width
        self.quality_cfg = quality_cfg or {}
        if shot_policy not in POLICIES:
            raise ValueError(f"shot_policy는 {POLICIES} 중 하나: {shot_policy}")
        self.shot_policy = shot_policy  # best(베스트샷) | first(첫 프레임, 적용 전 비교용)
        self.shot_label = "베스트샷" if shot_policy == "best" else "첫 프레임"

    def track_id(self, t):
        return f"{self.track_prefix}{t.number}"

    def process(self, frame, det):
        """프레임 하나의 검출 결과 처리. det: (n,6) [x1,y1,x2,y2,conf,cls]
        반환: 이번 프레임에 보인 확정 트랙 [(track_id, box)] (미리보기 표시용)"""
        ts = frame.video_sec if frame.video_sec is not None else frame.recv_mono
        persons = det[det[:, 5] == PERSON] if len(det) else np.zeros((0, 6))
        items = [(YOLO_ITEMS[int(c)], b) for *b, cf, c in det if int(c) in YOLO_ITEMS and cf >= self.item_conf]

        upd = self.tracker.update(persons[:, :4], persons[:, 4], ts)

        for t, d in upd.matched:
            box = persons[d, :4]
            others = np.delete(persons[:, :4], d, axis=0)
            score, _ = quality(frame.image, box, float(persons[d, 4]), others, **self.quality_cfg)
            held = {name for name, ib in items if ioa(np.asarray(ib, float), [box])[0] >= self.item_ioa}
            if "buf" not in t.data:
                t.data.update(buf=BestShotBuffer(self.shot_policy), t_first=frame.t, interim=None)
            t.data["t_last"] = frame.t
            t.data["buf"].offer(Shot(score, frame.image, box.copy(), float(persons[d, 4]), ts, frame.t,
                                     frame.frame_idx, held))

        for t in upd.started:
            self.metrics.add(self.cam, "tracks_started")
            log.info("트랙 시작 %s (t=%s)", self.track_id(t), iso_ms(t.data["t_first"]))

        for t in self.tracker.tracks:  # 오래 이어지는 트랙은 중간에 한 번 전송 (업로드 조건 max_h도 같이 확인)
            if (t.confirmed and t.data.get("interim") is None and t.duration >= self.max_track_sec
                    and t.max_h >= self.min_box_h):
                job = self._job(t)
                if job:
                    t.data["interim"] = job.quality
                    t.data["buf"] = BestShotBuffer(self.shot_policy)  # 이후 구간의 베스트샷을 새로 모음
                    log.info("트랙 %s %.0f초 경과 → 중간 전송 q=%.3f", self.track_id(t), t.duration, job.quality)
                    self.emit(job)

        for t in upd.ended:
            self._finish(t)
        return [(self.track_id(t), persons[d, :4]) for t, d in upd.matched if t.confirmed]

    def flush(self):
        """영상 끝: 남은 트랙 모두 종료 처리"""
        for t in self.tracker.flush():
            self._finish(t)

    def _finish(self, t):
        reason = None
        if t.duration < self.min_track_sec:
            reason = f"짧음 {t.duration:.1f}s"
        elif t.max_h < self.min_box_h:
            reason = f"작음 max_h={t.max_h:.0f}"
        prev = t.data.get("interim")
        best = t.data["buf"].best
        if reason is None and prev is not None and (best is None or best.score <= prev * (1 + self.final_improve)):
            reason = "중간 전송으로 충분"
        log.info("트랙 종료 %s dur=%.1fs hits=%d max_h=%.0f → %s", self.track_id(t), t.duration, t.hits,
                 t.max_h, f"제외({reason})" if reason else f"{self.shot_label} q={best.score:.3f} f={best.frame_idx}")
        if reason is None:
            job = self._job(t)
            if job:
                self.emit(job)

    def _job(self, t):
        buf = t.data.get("buf")
        s = buf.best if buf else None
        if s is None:
            return None
        h, w = s.frame.shape[:2]
        return CropJob(
            cam=self.cam, track_id=self.track_id(t), t_start=t.data["t_first"], t_end=t.data["t_last"], t_best=s.t,
            frame_idx=s.frame_idx if self.mode == "file" else None, frame_w=w, frame_h=h,
            bbox=[int(v) for v in s.box], quality=s.score, yolo_items=buf.yolo_items(),
            crop=crop_image(s.frame, s.box, self.crop_margin, self.crop_height),
            frame_img=frame_image(s.frame, s.box, self.frame_width), created_mono=time.monotonic())
