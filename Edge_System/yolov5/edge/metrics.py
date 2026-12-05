"""에지 지표 기록 (contracts §6): 10초마다 카메라별 한 줄 → edge_metrics.jsonl"""
import json
import logging
import threading
import time
from collections import defaultdict
from pathlib import Path

from .timeutil import iso_s, now_kst

log = logging.getLogger("edge.metrics")

COUNTS = ["frames_read", "frames_detected", "tracks_started", "sightings_sent", "vlm_calls"]
EXTRA = ["crops_dropped", "upload_failed"]  # 계약 외 추가 항목: 크롭 큐가 차서 버린 크롭, 업로드 포기


class Metrics(threading.Thread):
    def __init__(self, path, edge_id, mode, cams, interval=10.0, queue_crops=lambda: 0):
        super().__init__(name="metrics", daemon=True)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.edge_id = edge_id
        self.mode = mode
        self.cams = list(cams)
        self.interval = interval
        self.queue_crops = queue_crops  # 크롭 큐 길이를 돌려주는 함수
        self.lock = threading.Lock()
        self.counts = defaultdict(lambda: defaultdict(int))  # 이번 구간
        self.obs = defaultdict(lambda: defaultdict(list))
        self.totals = defaultdict(lambda: defaultdict(float))  # 전체 누적 (종료 요약용)
        self.last_lag = {}
        self.stop_event = threading.Event()
        self.t_last = time.monotonic()

    def add(self, cam, key, n=1):
        with self.lock:
            self.counts[cam][key] += n
            self.totals[cam][key] += n

    def observe(self, cam, key, value):
        with self.lock:
            self.obs[cam][key].append(float(value))
            self.totals[cam][key + "_sum"] += value
            self.totals[cam][key + "_n"] += 1

    def flush(self):
        now = time.monotonic()
        dt = max(now - self.t_last, 1e-6)
        self.t_last = now
        queue_crops = int(self.queue_crops())
        ts = iso_s(now_kst())
        with self.lock:
            counts, obs = self.counts, self.obs
            self.counts = defaultdict(lambda: defaultdict(int))
            self.obs = defaultdict(lambda: defaultdict(list))
        lines = []
        for cam in self.cams:
            c, o = counts[cam], obs[cam]
            # lag 부호: 양수 = 실시간보다 늦음. 계속 늘어나면 실시간 처리 불가
            if o["lag"]:
                self.last_lag[cam] = sum(o["lag"]) / len(o["lag"])
            vlm = o["vlm_sec"]
            rec = {"ts": ts, "edge_id": self.edge_id, "cam": cam, "mode": self.mode,
                   "frames_read": c["frames_read"], "frames_detected": c["frames_detected"],
                   "in_fps": round(c["frames_read"] / dt, 2),  # 입력 프레임 속도
                   "proc_fps": round(c["frames_detected"] / dt, 2),  # YOLO까지 처리한 속도 (detect_fps가 상한)
                   "lag_sec": round(self.last_lag.get(cam, 0.0), 3),
                   "tracks_started": c["tracks_started"], "sightings_sent": c["sightings_sent"],
                   "vlm_calls": c["vlm_calls"], "vlm_avg_sec": round(sum(vlm) / len(vlm), 3) if vlm else 0.0,
                   "queue_crops": queue_crops}
            rec.update({k: c[k] for k in EXTRA})
            lines.append(rec)
        with open(self.path, "a", encoding="utf-8") as f:
            for rec in lines:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        for rec in lines:
            log.info("metrics %s", json.dumps(rec, ensure_ascii=False))
        return lines

    def run(self):
        while not self.stop_event.wait(self.interval):
            self.flush()

    def stop(self):
        self.stop_event.set()
        self.flush()  # 마지막 구간도 기록

    def summary(self):
        with self.lock:
            return {cam: dict(v) for cam, v in self.totals.items()}
