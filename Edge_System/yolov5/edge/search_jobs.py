"""검색어 임베딩 작업 워커 (PLAN §1.1): 서버에 모델이 없으므로 에지가 query_text_en을 CLIP 텍스트 임베딩."""
import logging
import threading
import time

from .embedder import encode_b64
from .uploader import AuthError

log = logging.getLogger("edge.search")


class SearchJobWorker(threading.Thread):
    def __init__(self, client, embedder, stop, interval=2.0):
        super().__init__(name="search-jobs", daemon=True)
        self.client = client
        self.embedder = embedder
        self.stop_event = stop
        self.interval = interval
        self.done = 0
        self.last_warn = 0.0
        self.fatal = None  # 계정·권한 오류 메시지 (있으면 run.py가 에지를 멈춤)

    def poll_once(self):
        r = self.client.request("GET", "/api/search-jobs/", params={"status": "pending"})
        r.raise_for_status()
        jobs = r.json()
        if isinstance(jobs, dict):  # 페이지네이션 응답도 허용
            jobs = jobs.get("results", [])
        for job in jobs:  # 임베딩을 보내면 서버가 바로 ready로 바꿔서 다음 폴링에는 안 나옴
            jid = job["id"]
            t0 = time.perf_counter()
            emb = self.embedder.text(job["query_text_en"])
            body = {"emb": encode_b64(emb), "emb_model": self.embedder.emb_model, "emb_dim": int(emb.shape[0])}
            res = self.client.request("POST", f"/api/search-jobs/{jid}/embedding/", json=body)
            ms = (time.perf_counter() - t0) * 1000
            if res.ok:
                self.done += 1
                log.info("검색어 임베딩 완료 job=%s (%.0fms) \"%s\" → %s", jid, ms, job["query_text_en"], res.text[:200])
            else:
                log.warning("검색어 임베딩 전송 실패 job=%s %d: %.200s", jid, res.status_code, res.text)

    def run(self):
        while not self.stop_event.wait(self.interval):
            try:
                self.poll_once()
            except AuthError as e:
                log.error("설정 오류: %s → 에지를 멈춤", e)
                self.fatal = str(e)
                self.stop_event.set()
                return
            except Exception as e:  # 서버 꺼짐 등. 스레드는 계속
                if time.monotonic() - self.last_warn > 30:  # 로그 폭주 방지
                    log.warning("search-job 폴링 실패: %s", e.__class__.__name__)
                    self.last_warn = time.monotonic()
