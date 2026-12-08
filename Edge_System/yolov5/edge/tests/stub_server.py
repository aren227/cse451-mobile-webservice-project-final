"""에지 테스트용 서버 스텁 (stdlib http.server). 실제 Django 서버 대신 계약(contracts §5)대로 받고 검증만 함.

구현: POST /api-token-auth/, POST /api/sightings/

    python -m edge.tests.stub_server --port 8765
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

REQUIRED = ["camera_id", "edge_id", "track_id", "t_start", "t_end", "t_best", "frame_w", "frame_h",
            "bbox", "attributes", "sentence_en", "emb_image", "emb_model", "emb_dim"]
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
        return
    if v.shape[0] != dim:
        errors[key] = f"차원 {v.shape[0]} != emb_dim {dim}"
    elif abs(float(np.linalg.norm(v)) - 1) > 1e-3:
        errors[key] = f"L2 정규화 안 됨 (norm={np.linalg.norm(v):.4f})"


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
        return e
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
    check_emb(f["emb_image"], int(f["emb_dim"]), e, "emb_image")
    crop = cv2.imdecode(np.frombuffer(files["image"], np.uint8), cv2.IMREAD_COLOR)
    frame = cv2.imdecode(np.frombuffer(files["frame_image"], np.uint8), cv2.IMREAD_COLOR)
    if crop is None or crop.shape[0] != 256:
        e["image"] = f"jpg 세로 256px 아님 ({None if crop is None else crop.shape})"
    if frame is None or frame.shape[1] != 640:
        e["frame_image"] = f"jpg 가로 640px 아님 ({None if frame is None else frame.shape})"
    return e


class Stub:
    def __init__(self, cameras, fail_first=0, save_dir=None, username="edge1", password="stub-pass"):
        self.lock = threading.Lock()
        self.sightings = {}  # (edge_id, track_id) → record (서버처럼 한 트랙 = 기록 1개)
        self.cameras = set(cameras)
        self.fail_left = fail_first
        self.save_dir = Path(save_dir) if save_dir else None
        self.creds = (username, password)
        self.token = "stub" + uuid.uuid4().hex[:16]
        self.stats = {"posts": 0, "created": 0, "dup": 0, "rejected": 0, "failed": 0}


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
            errors = validate_sighting(f, files, stub.cameras)
            if errors:
                stub.stats["rejected"] += 1
                say(f"sightings 400 {errors}")
                return self._send(400, errors)
            key = (f["edge_id"], f["track_id"])
            with stub.lock:
                if key in stub.sightings:  # 같은 트랙 재전송 → 서버는 기존 기록을 갱신하고 200 (스텁은 그대로 둠)
                    stub.stats["dup"] += 1
                    say(f"sightings 200 (같은 트랙) {f['track_id']}")
                    return self._send(200, stub.sightings[key]["resp"])
                sid = len(stub.sightings) + 1
                resp = {"id": sid, "track_id": f["track_id"], "t_best": f["t_best"]}
                stub.sightings[key] = {"resp": resp, "f": f}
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

    return H


def serve(port=8765, cameras=(), fail_first=0, save_dir=None, password="stub-pass"):
    stub = Stub(cameras, fail_first, save_dir, password=password)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(stub))
    srv.stub = stub
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--cameras", default="", help="허용 카메라 (쉼표 구분, 비우면 모두 허용)")
    ap.add_argument("--fail-first", type=int, default=0)
    ap.add_argument("--save", help="받은 크롭·프레임·필드 저장 폴더")
    ap.add_argument("--password", default=os.environ.get("EDGE_PASSWORD", "stub-pass"),
                    help="edge1 계정 비밀번호 (에지와 같은 EDGE_PASSWORD)")
    args = ap.parse_args()
    srv = serve(args.port, [c for c in args.cameras.split(",") if c], args.fail_first, args.save, args.password)
    say(f"http://127.0.0.1:{args.port} 대기 (fail_first={args.fail_first})")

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
