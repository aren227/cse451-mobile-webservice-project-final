"""에지 테스트용 서버 스텁 (stdlib http.server). 실제 Django 서버 대신 계약(contracts §5)대로 받고 검증만 함.

구현: POST /api-token-auth/, POST /api/sightings/, GET /api/search-jobs/, POST /api/search-jobs/{id}/embedding/

    python -m edge.tests.stub_server --port 8765 --job "a photo of a man wearing a black jacket."
    --fail-first N : 처음 N번의 sightings 요청은 503 (재시도 확인용)
"""
import argparse
import base64
import json
import os
import re
import signal
import threading
import time
import uuid
from datetime import datetime
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

from edge.vocab import FIELDS, UNKNOWN, build_sentence, field_values

REQUIRED = ["client_uid", "camera_id", "edge_id", "track_id", "t_start", "t_end", "t_best", "frame_w", "frame_h",
            "bbox", "attributes", "sentence_en", "emb_image", "emb_text", "emb_model", "emb_dim"]
ITEMS = {"backpack", "handbag", "umbrella", "suitcase"}
ISO_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?\+09:00$")


def say(msg):
    """로그 한 줄 (앞에 시각)"""
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [stub] {msg}", flush=True)


def parse_multipart(ctype, body):
    """multipart/form-data → (필드 dict, 파일 dict{name: bytes})"""
    msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body)
    fields, files = {}, {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        data = part.get_payload(decode=True)
        if part.get_filename():
            files[name] = data
        else:
            fields[name] = data.decode("utf-8")
    return fields, files


def check_emb(s, dim, errors, key):
    try:
        v = np.frombuffer(base64.b64decode(s, validate=True), dtype="<f4")
    except Exception:
        errors[key] = "base64 아님"
        return None
    if v.shape[0] != dim:
        errors[key] = f"차원 {v.shape[0]} != emb_dim {dim}"
    elif abs(float(np.linalg.norm(v)) - 1) > 1e-3:
        errors[key] = f"L2 정규화 안 됨 (norm={np.linalg.norm(v):.4f})"
    return v


def validate_sighting(f, files, cameras):
    """contracts §5.4 검증 → errors dict (비어 있으면 통과)"""
    e = {}
    for k in REQUIRED:
        if k not in f:
            e[k] = "필수"
    for k in ("image", "frame_image"):
        if k not in files:
            e[k] = "필수 파일"
    if e:
        return e, None
    try:
        if uuid.UUID(f["client_uid"]).version != 4:
            e["client_uid"] = "uuid4 아님"
    except ValueError:
        e["client_uid"] = "uuid 형식 아님"
    if cameras and f["camera_id"] not in cameras:
        e["camera_id"] = "등록 안 된 카메라"
    if not re.fullmatch(rf"{re.escape(f['edge_id'])}:{re.escape(f['camera_id'])}:[0-9A-Za-z]+-\d+", f["track_id"]):
        e["track_id"] = "형식 {edge_id}:{camera_id}:{run_id}-{n} 아님"
    ts = {}
    for k in ("t_start", "t_end", "t_best"):
        if not ISO_RE.match(f[k]):
            e[k] = "ISO 8601 + +09:00 아님"
        else:
            ts[k] = datetime.fromisoformat(f[k])
    if len(ts) == 3 and not ts["t_start"] <= ts["t_best"] <= ts["t_end"]:
        e["t_best"] = "t_start ≤ t_best ≤ t_end 아님"
    fw, fh = int(f["frame_w"]), int(f["frame_h"])
    bbox = json.loads(f["bbox"])
    if not (len(bbox) == 4 and all(isinstance(v, int) for v in bbox) and 0 <= bbox[0] < bbox[2] <= fw
            and 0 <= bbox[1] < bbox[3] <= fh):
        e["bbox"] = f"잘못된 bbox {bbox}"
    attrs = json.loads(f["attributes"])
    if sorted(attrs) != sorted(FIELDS):
        e["attributes"] = f"필드가 9개가 아님: {sorted(attrs)}"
    else:
        bad = {k: v for k, v in attrs.items() if v not in field_values(k) + [UNKNOWN]}
        if bad:
            e["attributes"] = f"어휘 밖 값 {bad}"
        elif f["sentence_en"] != build_sentence(attrs):
            e["sentence_en"] = f"build_sentence 결과와 다름: {build_sentence(attrs)!r}"
    if "yolo_items" in f and not set(json.loads(f["yolo_items"])) <= ITEMS:
        e["yolo_items"] = "허용 안 된 값"
    if "quality" in f and not 0 <= float(f["quality"]) <= 1:
        e["quality"] = "0~1 아님"
    if "frame_idx" in f:
        int(f["frame_idx"])
    dim = int(f["emb_dim"])
    vi = check_emb(f["emb_image"], dim, e, "emb_image")
    vt = check_emb(f["emb_text"], dim, e, "emb_text")
    crop = cv2.imdecode(np.frombuffer(files["image"], np.uint8), cv2.IMREAD_COLOR)
    frame = cv2.imdecode(np.frombuffer(files["frame_image"], np.uint8), cv2.IMREAD_COLOR)
    if crop is None or crop.shape[0] != 256:
        e["image"] = f"jpg 세로 256px 아님 ({None if crop is None else crop.shape})"
    if frame is None or frame.shape[1] != 640:
        e["frame_image"] = f"jpg 가로 640px 아님 ({None if frame is None else frame.shape})"
    return e, (vi, vt)


class Stub:
    def __init__(self, jobs, cameras, fail_first=0, save_dir=None, username="edge1", password="stub-pass",
                 job_after=0.0, job_after_sightings=0):
        self.lock = threading.Lock()
        self.job_visible_at = time.monotonic() + job_after  # 이 시각 이후에 search-job 공개
        self.job_after_sightings = job_after_sightings  # 목격 기록이 이만큼 쌓인 뒤에 공개
        self.sightings = {}  # client_uid → record
        self.jobs = {i + 1: {"id": i + 1, "query_text_en": q, "created_at": "2026-12-05T14:05:00.000+09:00",
                             "status": "pending"} for i, q in enumerate(jobs)}
        self.cameras = set(cameras)
        self.fail_left = fail_first
        self.save_dir = Path(save_dir) if save_dir else None
        self.creds = (username, password)
        self.token = "stub" + uuid.uuid4().hex[:16]
        self.stats = {"posts": 0, "created": 0, "dup": 0, "rejected": 0, "failed": 0, "embeddings": 0}


def make_handler(stub):
    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code, obj):
            b = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _body(self):
            return self.rfile.read(int(self.headers.get("Content-Length", 0)))

        def _authed(self):
            if self.headers.get("Authorization") != "Token " + stub.token:
                self._send(401, {"detail": "Authentication credentials were not provided."})
                return False
            return True

        def do_POST(self):
            path = self.path.split("?")[0]
            body = self._body()
            if path == "/api-token-auth/":
                d = json.loads(body or b"{}")
                if (d.get("username"), d.get("password")) != stub.creds:
                    return self._send(400, {"non_field_errors": ["Unable to log in with provided credentials."]})
                say(f"토큰 발급 → {d['username']}")
                return self._send(200, {"token": stub.token})
            if not self._authed():
                return None
            if path == "/api/sightings/":
                return self.sighting(body)
            m = re.fullmatch(r"/api/search-jobs/(\d+)/embedding/", path)
            if m:
                return self.embedding(int(m.group(1)), json.loads(body))
            return self._send(404, {"detail": "Not found."})

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if not self._authed():
                return None
            if path == "/api/search-jobs/":
                with stub.lock:
                    pending = [{k: j[k] for k in ("id", "query_text_en", "created_at")} for j in stub.jobs.values()
                               if (j["status"] == "pending" or "status=pending" not in query)
                               and time.monotonic() >= stub.job_visible_at
                               and len(stub.sightings) >= stub.job_after_sightings]
                return self._send(200, pending)
            return self._send(404, {"detail": "Not found."})

        def sighting(self, body):
            with stub.lock:
                stub.stats["posts"] += 1
                if stub.fail_left > 0:
                    stub.fail_left -= 1
                    stub.stats["failed"] += 1
                    say("sightings → 503 (일부러 실패)")
                    return self._send(503, {"detail": "stub: temporarily unavailable"})
            f, files = parse_multipart(self.headers["Content-Type"], body)
            errors, embs = validate_sighting(f, files, stub.cameras)
            if errors:
                stub.stats["rejected"] += 1
                say(f"sightings 400 {errors}")
                return self._send(400, errors)
            with stub.lock:
                if f["client_uid"] in stub.sightings:
                    stub.stats["dup"] += 1
                    say(f"sightings 200 (중복 client_uid) {f['track_id']}")
                    return self._send(200, stub.sightings[f["client_uid"]]["resp"])
                sid = len(stub.sightings) + 1
                resp = {"id": sid, "track_id": f["track_id"], "t_best": f["t_best"]}
                stub.sightings[f["client_uid"]] = {"resp": resp, "f": f, "emb_image": embs[0], "emb_text": embs[1]}
                stub.stats["created"] += 1
            if stub.save_dir:
                stub.save_dir.mkdir(parents=True, exist_ok=True)
                (stub.save_dir / f"{sid}_crop.jpg").write_bytes(files["image"])
                (stub.save_dir / f"{sid}_frame.jpg").write_bytes(files["frame_image"])
                meta = {k: v for k, v in f.items() if not k.startswith("emb_")}
                (stub.save_dir / f"{sid}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
            say(f"sightings 201 id={sid} {f['track_id']} t={f['t_start'][11:23]}~{f['t_end'][11:23]} "
                f"best={f['t_best'][11:23]} f={f.get('frame_idx')} bbox={f['bbox']} q={f.get('quality')} "
                f"items={f.get('yolo_items')} | {f['sentence_en']} | {f.get('description_ko')}")
            return self._send(201, resp)

        def embedding(self, jid, d):
            with stub.lock:
                job = stub.jobs.get(jid)
            if job is None:
                return self._send(404, {"detail": "Not found."})
            e = {}
            for k in ("emb", "emb_model", "emb_dim"):
                if k not in d:
                    e[k] = "필수"
            if e:
                return self._send(400, e)
            q = check_emb(d["emb"], int(d["emb_dim"]), e, "emb")
            if e:
                say(f"embedding 400 {e}")
                return self._send(400, e)
            with stub.lock:
                job["status"] = "ready"
                stub.stats["embeddings"] += 1
                # 같은 emb_model의 목격 기록과 코사인 유사도 (서버 랭킹 흉내, 로그용)
                scores = sorted(((float(q @ s["emb_text"]), float(q @ s["emb_image"]), s["f"]["track_id"],
                                  s["f"]["sentence_en"]) for s in stub.sightings.values()
                                 if s["f"]["emb_model"] == d["emb_model"]), reverse=True)
            say(f"search-job {jid} 임베딩 수신 ({d['emb_model']}, dim={d['emb_dim']}) "
                f"\"{job['query_text_en']}\"")
            for st, si, tid, sent in scores[:5]:
                say(f"  text={st:.3f} image={si:.3f} {tid} | {sent}")
            return self._send(200, {"emb_status": "ready", "ranking_mode": "full", "num_candidates": min(5, len(scores))})

    return H


def serve(port=8765, jobs=(), cameras=(), fail_first=0, save_dir=None, job_after=0.0, job_after_sightings=0,
          password="stub-pass"):
    stub = Stub(jobs, cameras, fail_first, save_dir, password=password, job_after=job_after,
                job_after_sightings=job_after_sightings)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(stub))
    srv.stub = stub
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--job", action="append", default=[], help="대기 중 search-job 문장 (여러 번 가능)")
    ap.add_argument("--cameras", default="", help="허용 카메라 (쉼표 구분, 비우면 모두 허용)")
    ap.add_argument("--fail-first", type=int, default=0)
    ap.add_argument("--save", help="받은 크롭·프레임·필드 저장 폴더")
    ap.add_argument("--job-after", type=float, default=0, help="search-job을 이 시간(초) 후에 공개")
    ap.add_argument("--job-after-sightings", type=int, default=0, help="목격 기록이 N개 쌓인 뒤 search-job 공개")
    ap.add_argument("--password", default=os.environ.get("EDGE_PASSWORD", "stub-pass"),
                    help="edge1 계정 비밀번호 (에지와 같은 EDGE_PASSWORD)")
    args = ap.parse_args()
    srv = serve(args.port, args.job, [c for c in args.cameras.split(",") if c], args.fail_first, args.save,
                args.job_after, args.job_after_sightings, args.password)
    say(f"http://127.0.0.1:{args.port} 대기 (jobs={len(args.job)}, fail_first={args.fail_first})")

    def _term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _term)  # kill 로 끝내도 통계 출력
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    say(f"통계 {srv.stub.stats}")


if __name__ == "__main__":
    main()
