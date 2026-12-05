"""AI 워커: 크롭 큐 → VLM 속성 + CLIP 임베딩 → 서버 업로드 (POST /api/sightings/).

검출 스레드와 분리 (VLM이 느려도 검출·추적은 안 막힘). 큐에서는 품질 높은 크롭부터 꺼냄.
VLM 추론은 Ollama 프로세스에서, CLIP은 MPS에서 돌아서 이 스레드는 대부분 대기 상태 (GIL 영향 적음).
"""
import json
import logging
import threading
import time
import uuid

from .attributes import merge_yolo_items
from .bestshot import to_jpg
from .embedder import encode_b64
from .timeutil import iso_ms
from .uploader import AuthError, post_sighting
from .vocab import FIELDS, UNKNOWN, build_sentence, describe_ko

log = logging.getLogger("edge.ai")


class CropQueue:
    """크롭 큐: 품질 높은 크롭부터 꺼냄. maxsize를 넘으면 품질이 가장 낮은 크롭을 버림 (새 크롭일 수도 있음)."""

    def __init__(self, maxsize=None):
        self.maxsize = maxsize  # None = 제한 없음 (파일 모드: 평가 데이터 보존)
        self.items = []  # 품질 낮은 것 → 높은 것 순으로 정렬해 둠
        self.busy = 0  # 꺼내서 처리 중인 개수
        self.cond = threading.Condition()

    def put(self, job):
        """버린 크롭을 반환 (없으면 None)"""
        with self.cond:
            self.items.append(job)
            self.items.sort(key=lambda j: j.quality)
            dropped = self.items.pop(0) if self.maxsize and len(self.items) > self.maxsize else None
            self.cond.notify()
        return dropped

    def get(self, timeout):
        """품질이 가장 높은 크롭을 꺼냄 (timeout초 동안 없으면 None)"""
        with self.cond:
            if not self.cond.wait_for(lambda: self.items, timeout):
                return None
            self.busy += 1
            return self.items.pop()

    def task_done(self):
        with self.cond:
            self.busy -= 1

    def qsize(self):
        return len(self.items)

    def pending(self):
        """큐 안 + 처리 중 (종료 때 0이 될 때까지 기다림)"""
        return len(self.items) + self.busy


class AIWorker(threading.Thread):
    def __init__(self, crops, vlm, embedder, client, metrics, edge_id, stop):
        super().__init__(name="ai-worker", daemon=True)
        self.crops = crops
        self.vlm = vlm
        self.embedder = embedder
        self.client = client  # None이면 업로드 없이 로그만 (server.enabled: false)
        self.metrics = metrics
        self.edge_id = edge_id
        self.stop_event = stop
        self.fatal = None  # 계정·권한 오류 메시지 (있으면 run.py가 에지를 멈춤)

    def handle(self, job):
        try:
            t0 = time.perf_counter()
            attrs = self.vlm.extract(job.crop)
            vlm_sec = time.perf_counter() - t0
            if self.vlm.name != "none":
                self.metrics.add(job.cam, "vlm_calls")
                self.metrics.observe(job.cam, "vlm_sec", vlm_sec)
        except Exception as e:  # VLM이 죽어도 임베딩만으로 목격 기록은 올림
            log.warning("VLM 실패 (%s) → 속성 unknown으로 전송", e)
            attrs, vlm_sec = {f: UNKNOWN for f in FIELDS}, 0.0
        merged = merge_yolo_items(attrs, job.yolo_items)
        desc, sentence = describe_ko(merged), build_sentence(merged)

        t0 = time.perf_counter()
        emb_img = self.embedder.image(job.crop)
        emb_txt = self.embedder.text(sentence)
        clip_ms = (time.perf_counter() - t0) * 1000
        log.info("속성 %s VLM %.2fs CLIP %.0fms → %s | %s", job.track_id, vlm_sec, clip_ms, sentence, desc)

        fields = {  # multipart 텍스트 필드 (contracts §5.4). JSON 필드는 JSON 문자열로
            "client_uid": str(uuid.uuid4()),  # 서버의 중복 방지용 (필수)
            "camera_id": job.cam,
            "edge_id": self.edge_id,
            "track_id": job.track_id,  # {edge_id}:{camera_id}:{run_id}-{n} (events.py에서 만듦)
            "t_start": iso_ms(job.t_start),
            "t_end": iso_ms(job.t_end),
            "t_best": iso_ms(job.t_best),
            "frame_w": str(job.frame_w),
            "frame_h": str(job.frame_h),
            "bbox": json.dumps(job.bbox),
            "attributes": json.dumps(merged, ensure_ascii=False),
            "description_ko": desc,
            "sentence_en": sentence,
            "yolo_items": json.dumps(job.yolo_items),
            "quality": f"{job.quality:.4f}",
            "emb_image": encode_b64(emb_img),
            "emb_text": encode_b64(emb_txt),
            "emb_model": self.embedder.emb_model,
            "emb_dim": str(emb_img.shape[0]),
        }
        if job.frame_idx is not None:  # 파일 모드만 (평가용)
            fields["frame_idx"] = str(job.frame_idx)
        if self.client is None:
            log.info("(업로드 꺼짐) %s", job.track_id)
            return
        files = {"image": ("crop.jpg", to_jpg(job.crop), "image/jpeg"),
                 "frame_image": ("frame.jpg", to_jpg(job.frame_img), "image/jpeg")}
        if post_sighting(self.client, fields, files, self.stop_event):
            self.metrics.add(job.cam, "sightings_sent")
            self.metrics.observe(job.cam, "upload_latency", time.monotonic() - job.created_mono)
        else:
            self.metrics.add(job.cam, "upload_failed")

    def run(self):
        while not self.stop_event.is_set():
            job = self.crops.get(timeout=0.5)
            if job is None:
                continue
            try:
                self.handle(job)
            except AuthError as e:  # 계정·권한 오류는 재시도해도 안 됨 → 에지를 멈춤
                log.error("설정 오류: %s → 에지를 멈춤", e)
                self.fatal = str(e)
                self.stop_event.set()
            except Exception:
                log.exception("AI 워커 처리 실패 (%s)", job.track_id)
            finally:
                self.crops.task_done()
