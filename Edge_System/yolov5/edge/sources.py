"""영상 입력: RtspSource(최신 프레임만 유지) / FileSource(최대 속도, 정확한 frame_idx)."""
import logging
import os
import queue
import threading
import time
from dataclasses import dataclass
from datetime import datetime

import cv2
import numpy as np

from .timeutil import file_time, now_kst

log = logging.getLogger("edge.sources")

# RTSP는 TCP로 받음 (UDP 패킷 손실로 화면 깨짐 방지)
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")


@dataclass
class Frame:
    cam: str
    image: np.ndarray
    frame_idx: int
    t: datetime  # 목격 시각 (contracts §7)
    recv_mono: float  # 프레임을 받은 시점 (time.monotonic, lag 계산용)
    video_sec: float | None = None  # 파일 모드: 영상 안의 시각(초)


class FrameSource(threading.Thread):
    """카메라 하나의 입력 스레드. 검출 워커는 poll()로 새 프레임을 가져감."""

    mode = ""

    def __init__(self, cam_id, metrics, wake, stop):
        super().__init__(name=f"src-{cam_id}", daemon=True)
        self.cam_id = cam_id
        self.metrics = metrics
        self.wake = wake  # 새 프레임이 오면 검출 워커를 깨우는 Event
        self.stop_event = stop
        self.finished = False  # 파일 끝까지 다 보냈으면 True
        self.frame_size = None  # (w, h)

    def poll(self):
        raise NotImplementedError


class FileSource(FrameSource):
    """mp4 파일 입력. detect_fps에 맞춰 stride 간격 프레임만 디코드해서 넘김.
    최대 속도로 읽고, 검출이 밀리면 읽기를 멈춤(역압) → 버리는 프레임 없음 (평가용)."""

    mode = "file"

    def __init__(self, cam_id, path, metrics, wake, stop, detect_fps=5.0, fps=None, start_time=None):
        super().__init__(cam_id, metrics, wake, stop)
        self.path = str(path)
        cap = cv2.VideoCapture(self.path)
        if not cap.isOpened():
            raise FileNotFoundError(f"영상을 열 수 없음: {self.path}")
        self.fps = float(fps or cap.get(cv2.CAP_PROP_FPS) or 15.0)
        self.frame_size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        cap.release()
        self.stride = max(1, round(self.fps / detect_fps))  # 15fps 중 5fps → 3프레임마다 1장
        self.start_time = start_time or now_kst()
        self.q = queue.Queue(maxsize=4)
        self.start_mono = None

    def run(self):
        cap = cv2.VideoCapture(self.path)
        self.start_mono = time.monotonic()
        idx = 0
        while not self.stop_event.is_set():
            if idx % self.stride:
                ok = cap.grab()  # 검출 안 할 프레임은 변환 생략
                img = None
            else:
                ok, img = cap.read()
            if not ok:
                break
            self.metrics.add(self.cam_id, "frames_read")
            if img is not None:
                f = Frame(self.cam_id, img, idx, file_time(self.start_time, idx, self.fps), time.monotonic(),
                          idx / self.fps)
                while not self.stop_event.is_set():
                    try:
                        self.q.put(f, timeout=0.2)  # 큐가 차면 검출이 따라올 때까지 읽기를 멈춤 (역압)
                        break
                    except queue.Full:
                        continue
                self.wake.set()
            idx += 1
        cap.release()
        # 남은 프레임을 검출 워커가 다 가져갈 때까지 기다렸다가 종료 표시
        while not self.q.empty() and not self.stop_event.is_set():
            time.sleep(0.01)
        self.finished = True
        self.wake.set()
        log.info("[%s] 파일 끝: %d프레임 (%s)", self.cam_id, idx, self.path)

    def poll(self):
        try:
            return self.q.get_nowait()
        except queue.Empty:
            return None


class RtspSource(FrameSource):
    """RTSP 입력. 읽기 스레드가 계속 받아서 최신 프레임 1장만 유지 (버퍼가 쌓여 지연되는 것 방지)."""

    mode = "rtsp"

    def __init__(self, cam_id, url, metrics, wake, stop, detect_fps=5.0):
        super().__init__(cam_id, metrics, wake, stop)
        self.url = url
        self.interval = 0.9 / detect_fps  # 10% 여유: 프레임 도착 시각이 조금 흔들려도 detect_fps 유지
        self.lock = threading.Lock()
        self.latest = None
        self.last_given = -1e9
        self.count = 0

    def _open(self):
        cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def run(self):
        backoff = 1.0
        while not self.stop_event.is_set():
            cap = self._open()
            if not cap.isOpened():
                log.warning("[%s] RTSP 연결 실패, %.0f초 후 재시도: %s", self.cam_id, backoff, self.url)
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 10.0)
                continue
            log.info("[%s] RTSP 연결: %s", self.cam_id, self.url)
            backoff = 1.0
            while not self.stop_event.is_set():
                ok, img = cap.read()
                if not ok:
                    log.warning("[%s] RTSP 끊김, 재연결", self.cam_id)
                    break
                self.metrics.add(self.cam_id, "frames_read")
                with self.lock:  # 최신 프레임으로 교체 (검출 루프가 안 가져간 이전 프레임은 버려짐)
                    self.latest = Frame(self.cam_id, img, self.count, now_kst(), time.monotonic())  # 받은 실제 시각
                self.count += 1
                self.wake.set()
            cap.release()

    def poll(self):
        """마지막으로 넘긴 프레임 뒤로 1/detect_fps초가 지났으면 최신 프레임을 반환 (아니면 None)"""
        with self.lock:
            f = self.latest
            if f is None or f.recv_mono - self.last_given < self.interval:
                return None
            self.latest = None
            self.last_given = f.recv_mono
        return f
