#!/usr/bin/env python3
"""앱·시연 테스트용 가짜 에지: 데이터셋(contracts §4)의 GT 등장 구간마다 목격 기록 1개를 서버에 올린다.

Unity 실제 데이터와 에지가 준비되기 전에 Android 앱 전체 흐름(수색 생성 → 후보 → 동선 → 알림 → 이 사람 맞음)을
확인하기 위한 도구. 에지·VLM 없이 GT로 만든 값을 쓴다.

    eval/.venv/bin/python tools/seed_demo_data.py                        # dataset/FAKE → http://127.0.0.1:8000
    eval/.venv/bin/python tools/seed_demo_data.py --reset                # 초기화 + 업로드
    eval/.venv/bin/python tools/seed_demo_data.py --no-base --skip-manifest --replay 1   # 타깃이 다시 카메라에 잡힘 → 알림
    eval/.venv/bin/python tools/seed_demo_data.py --dataset dataset/S1 --no-base   # 카메라·지도만 등록 (목격 업로드 없음)

하는 일
  1. (--reset) `manage.py clear_sightings --edge-id demo-5578` (로컬 서버 전용, 이 edge_id 기록만 삭제)
  2. manifest → 관리자 API: POST /api/cameras/bulk/, /api/map/ (map.png)
     (서버에 이미 다른 카메라 좌표가 있으면 경고 후 확인. 평가 서버(S1)에서는 --skip-manifest)
  3. tracks.json의 등장 구간마다: 가운데 프레임에서 GT bbox로 크롭(세로 256px)·전체 프레임(가로 640px, bbox 표시)을 잘라
     GT 속성(+가끔 오류·unknown), common/sentence.py 문장으로 POST /api/sightings/ (edge1, edge_id=demo-5578)
     ※ demo-5578 은 실제 에지(edge-5578)와 일부러 다르게 둠 → 실제 기록과 섞이지 않고 --reset 도 데모 기록만 지움
  4. (--replay N / --replay-every SEC) 영상 반복 재생처럼 시각을 duration_sec씩 미룬 목격을 다시 올림 → 새 목격 알림
  수색은 서버가 만들 때 바로 속성으로 순위를 매기므로 검색어 쪽은 할 일이 없다.

같은 사람 묶기는 서버가 한다 (인상착의 9개가 모두 같음 + 이동 가능). 속성에 오류·unknown을 섞은 기록(noisy_attrs)은
9개가 같지 않으므로 따로 후보가 된다. 1초 미만이거나 많이 가려진 등장은 오류·unknown을 더 많이 섞는다.

실행 환경: eval/.venv (opencv-python, numpy, requests).
"""
import argparse
import importlib.util
import json
import os
import random
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import requests

REPO = Path(__file__).resolve().parents[1]
# Django 프로젝트 폴더 (이름 변경 전/후 모두 찾음)
SERVER_DIR = next((d for d in (REPO / "PhotoBlogServer", REPO / "Service_System") if (d / "manage.py").exists()),
                  REPO / "PhotoBlogServer")
DEMO_EDGE_ID = "demo-5578"  # 실제 에지 edge-5578 과 달라야 함
FIELDS = ("gender", "age_group", "top_type", "top_color", "bottom_type",
          "bottom_color", "hat", "bag", "carry")
COLOR_FIELDS = ("top_color", "bottom_color")
HARD_MIN_SEC = 1.0         # 이보다 짧은 등장은 품질 낮음
HARD_MIN_VIS = 0.5         # 베스트샷 가시율이 이보다 낮으면 품질 낮음
NS = uuid.UUID("6f1c3c1e-6c55-4c43-9a43-2b1e0d5f0a11")


def log(*a):
    print(*a, flush=True)


def load_common():
    spec = importlib.util.spec_from_file_location("cse451_common_sentence", REPO / "common" / "sentence.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.load_vocab(), mod.build_sentence


def field_values(vocab, f):
    return list(vocab["colors"]) if f in COLOR_FIELDS else list(vocab["fields"][f]["values"])


def seed_of(*parts):
    return uuid.uuid5(NS, ":".join(map(str, parts))).int % (2 ** 32)


# ---------------------------------------------------------------- 서버

class Api:
    def __init__(self, base, user, password):
        self.base = base.rstrip("/")
        self.s = requests.Session()
        r = self.s.post(self.base + "/api-token-auth/", json={"username": user, "password": password}, timeout=15)
        if r.status_code != 200:
            raise SystemExit(f"로그인 실패 ({user}): HTTP {r.status_code} {r.text[:200]}")
        self.s.headers["Authorization"] = "Token " + r.json()["token"]
        self.user = user

    def call(self, method, path, ok=(200, 201), **kw):
        r = self.s.request(method, self.base + path, timeout=30, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"{method} {path} → HTTP {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None


def reset_server(edge_id):
    py = SERVER_DIR / ".venv" / "bin" / "python"
    # --with-cases 는 모든 수색을 지우므로 쓰지 않음 (이 edge_id 목격만 삭제, 빈 후보는 서버가 정리)
    cmd = [str(py if py.exists() else sys.executable), "manage.py", "clear_sightings", "--edge-id", edge_id]
    log("초기화:", " ".join(cmd[1:]))
    # 로컬 manage.py 는 DJANGO_DEBUG=1 이 있어야 SECRET_KEY 없이 실행됨 (서버 설정)
    env = {**os.environ, "DJANGO_DEBUG": os.environ.get("DJANGO_DEBUG", "1")}
    subprocess.run(cmd, cwd=SERVER_DIR, check=True, env=env)


def confirm_overwrite(admin, m, yes):
    """서버 카메라가 이 manifest 와 다르면 경고하고 확인받음 (S1 좌표를 FAKE 좌표로 덮어쓰는 사고 방지)."""
    server = {c["id"]: c for c in admin.call("GET", "/api/cameras/")}
    diff = [c["id"] for c in m["cameras"] if c["id"] in server
            and (abs(server[c["id"]]["x"] - c["x"]) > 0.01 or abs(server[c["id"]]["y"] - c["y"]) > 0.01)]
    if not diff:
        return
    log(f"경고: 서버 카메라 {', '.join(diff)} 의 좌표가 {m['scenario_id']} manifest 와 다릅니다. "
        "계속하면 카메라·지도를 이 manifest 로 덮어씁니다 (평가 서버라면 --skip-manifest).")
    if yes:
        return
    if not sys.stdin.isatty() or input("덮어쓸까요? [y/N] ").strip().lower() != "y":
        raise SystemExit("중단 (--skip-manifest 로 건너뛰거나 --yes 로 덮어쓰기)")


def load_manifest(admin, ds, m):
    cams = [{k: c[k] for k in ("id", "name", "x", "y", "yaw_deg", "fov_deg") if k in c} for c in m["cameras"]]
    log("카메라", admin.call("POST", "/api/cameras/bulk/", json={"cameras": cams}))
    info = m.get("map")
    if info:
        img = ds / info.get("image", "map.png")
        with open(img, "rb") as f:
            r = admin.call("POST", "/api/map/", files={"image": (img.name, f, "image/png")},
                           data={k: str(info[k]) for k in ("origin_x", "origin_y", "px_per_m")})
        log("지도", r["image_url"], f'{r["width_px"]}x{r["height_px"]}')


# ---------------------------------------------------------------- 데이터셋 → 목격 기록

def noisy_attrs(gt, vocab, rng, hard):
    p_unknown = 0.30 if hard else 0.04
    p_err = 0.05 if hard else 0.03
    merged = vocab.get("merged_colors", {})  # Unity GT 의 navy·brown → black (어휘에서 뺀 색)
    merged_v = vocab.get("merged_values", {})  # jeans → pants
    out = {}
    for f in FIELDS:
        g = gt.get(f)
        if f in COLOR_FIELDS:
            g = merged.get(g, g)
        g = merged_v.get(f, {}).get(g, g)
        r = rng.random()
        if g is None or r < p_unknown:
            out[f] = "unknown"
        elif r < p_unknown + p_err:
            out[f] = rng.choice([v for v in field_values(vocab, f) if v != g])  # 틀린 값 = 같은 필드의 다른 값
        else:
            out[f] = g
    return out


def describe_ko(attrs, vocab):
    def ko(f, v):
        if v in (None, "unknown"):
            return ""
        spec = vocab["colors"].get(v) if f in COLOR_FIELDS else vocab["fields"][f]["values"].get(v)
        return (spec or {}).get("ko", v).split("(")[0]

    parts = []
    for c, t in (("top_color", "top_type"), ("bottom_color", "bottom_type")):
        s = (ko(c, attrs.get(c)) + " " + ko(t, attrs.get(t))).strip()
        if s:
            parts.append(s)
    for f in ("hat", "bag", "carry"):
        if attrs.get(f) not in (None, "unknown", "none"):
            parts.append(ko(f, attrs[f]))
    who = (ko("age_group", attrs.get("age_group")) + " " + ko("gender", attrs.get("gender"))).strip()
    return ", ".join(parts) + (f" 차림의 {who}" if who else "")


def yolo_items(attrs):
    items = []
    bag = attrs.get("bag")
    if bag in ("backpack", "handbag", "suitcase"):
        items.append(bag)
    elif bag == "shoulder":
        items.append("handbag")
    if attrs.get("carry") == "umbrella":
        items.append("umbrella")
    return items


class Dataset:
    def __init__(self, path):
        self.dir = Path(path)
        self.m = json.loads((self.dir / "manifest.json").read_text(encoding="utf-8"))
        self.tracks = json.loads((self.dir / "tracks.json").read_text(encoding="utf-8"))
        self.fps = float(self.m["fps"])
        self.start = datetime.fromisoformat(self.m["start_time"])
        self.persons = {p["pid"]: p["attributes"] for p in self.m["persons"]}
        self.cams = {c["id"]: c for c in self.m["cameras"]}
        self._gt = {}
        self._frames = {}

    def gt(self, cam):
        if cam not in self._gt:
            with open(self.dir / "gt" / f"{cam}.jsonl", encoding="utf-8") as f:
                self._gt[cam] = [json.loads(line) for line in f if line.strip()]
        return self._gt[cam]

    def time_of(self, f, shift_sec=0.0):
        return (self.start + timedelta(seconds=f / self.fps + shift_sec)).isoformat(timespec="milliseconds")

    def appearances(self):
        """[(pid, cam, f_in, f_out, 인물 안 순번)] t_in 순"""
        out = []
        for pid, p in self.tracks["persons"].items():
            for i, a in enumerate(sorted(p["appearances"], key=lambda a: a["f_in"])):
                out.append((pid, a["cam"], a["f_in"], a["f_out"], i))
        out.sort(key=lambda x: (x[2], x[1], x[0]))
        return out

    def best_frame(self, pid, cam, f_in, f_out):
        """가운데 프레임 (그 프레임에 인물이 없으면 가장 가까운 프레임)"""
        rows = self.gt(cam)
        mid = (f_in + f_out) // 2
        for off in range(0, f_out - f_in + 1):
            for f in (mid - off, mid + off):
                if f_in <= f <= f_out and f < len(rows):
                    for o in rows[f]["objs"]:
                        if o["pid"] == pid:
                            return f, o
        raise RuntimeError(f"GT에 {pid}가 없음: {cam} {f_in}-{f_out}")

    def load_frames(self, needed):
        """needed: {cam: set(frame)} → 영상을 처음부터 읽으며 필요한 프레임만 보관"""
        for cam, frames in needed.items():
            frames = sorted(set(frames) - {f for (c, f) in self._frames if c == cam})
            if not frames:
                continue
            cap = cv2.VideoCapture(str(self.dir / self.cams[cam].get("video", f"{cam}.mp4")))
            want, f = set(frames), 0
            while f <= frames[-1]:
                ok, img = cap.read()
                if not ok:
                    break
                if f in want:
                    self._frames[(cam, f)] = img
                f += 1
            cap.release()
            missing = want - {fr for (c, fr) in self._frames if c == cam}
            if missing:
                raise RuntimeError(f"{cam} 프레임을 읽지 못함: {sorted(missing)[:5]}")

    def images(self, cam, f, bbox):
        img = self._frames[(cam, f)]
        h, w = img.shape[:2]
        x1, y1, x2, y2 = bbox
        mx, my = int((x2 - x1) * 0.1), int((y2 - y1) * 0.06)
        crop = img[max(0, y1 - my):min(h, y2 + my), max(0, x1 - mx):min(w, x2 + mx)]
        ch, cw = crop.shape[:2]
        crop = cv2.resize(crop, (max(1, round(cw * 256 / ch)), 256), interpolation=cv2.INTER_AREA)
        frame = img.copy()
        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 220, 0), 3)
        frame = cv2.resize(frame, (640, round(h * 640 / w)), interpolation=cv2.INTER_AREA)
        enc = lambda im: cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
        return enc(crop), enc(frame), w, h


def build_sightings(ds, vocab, build_sentence, edge_id, pids, passes, seed):
    """passes: 반복 재생 회차 목록 (0 = 원본 시각). → [(meta, fields, crop, frame)]"""
    apps = [a for a in ds.appearances() if pids is None or a[0] in pids]
    # 카메라별 트랙 번호 (회차 k 를 run_id "p{k}" 로 → 회차끼리 (edge_id, track_id) 가 겹치지 않음)
    cam_no = defaultdict(int)
    track_no = {}
    for pid, cam, f_in, f_out, _ in ds.appearances():
        cam_no[cam] += 1
        track_no[(pid, cam, f_in)] = cam_no[cam]
    needed = defaultdict(set)
    picks = {}
    for pid, cam, f_in, f_out, _ in apps:
        f, obj = ds.best_frame(pid, cam, f_in, f_out)
        picks[(pid, cam, f_in)] = (f, obj)
        needed[cam].add(f)
    ds.load_frames(needed)

    out = []
    dur = float(ds.m["duration_sec"])
    for k in passes:
        for pid, cam, f_in, f_out, _ in apps:
            f, obj = picks[(pid, cam, f_in)]
            rng = random.Random(seed_of(seed, pid, cam, f_in, k))
            hard = (f_out - f_in) / ds.fps < HARD_MIN_SEC or obj.get("vis", 1.0) < HARD_MIN_VIS
            attrs = noisy_attrs(ds.persons[pid], vocab, rng, hard)
            crop, frame, w, h = ds.images(cam, f, obj["bbox"])
            bh = obj["bbox"][3] - obj["bbox"][1]
            quality = round(min(1.0, 0.35 + 0.6 * obj.get("vis", 1.0) * min(1.0, bh / 220)) * (0.75 if hard else 1.0), 3)
            shift = k * dur
            fields = {
                "camera_id": cam,
                "edge_id": edge_id,
                # §5.4 {edge_id}:{cam}:{run_id}-{n}, run_id = 회차. 데이터셋으로 정해지는 값이라 다시 실행하면 같은 트랙 → 서버 upsert(200)
                "track_id": f"{edge_id}:{cam}:p{k}-{track_no[(pid, cam, f_in)]}",
                "t_start": ds.time_of(f_in, shift),
                "t_end": ds.time_of(f_out, shift),
                "t_best": ds.time_of(f, shift),
                "frame_w": str(w),
                "frame_h": str(h),
                "bbox": json.dumps(obj["bbox"]),
                "attributes": json.dumps(attrs),
                "description_ko": describe_ko(attrs, vocab),
                "sentence_en": build_sentence(attrs, vocab),
                "yolo_items": json.dumps(yolo_items(attrs)),
                "quality": str(quality),
            }
            if k == 0:
                fields["frame_idx"] = str(f)  # 파일 시각 그대로일 때만
            meta = {"pid": pid, "cam": cam, "f": f, "pass": k, "hard": hard}
            out.append((meta, fields, crop, frame))
    out.sort(key=lambda x: x[1]["t_best"])
    return out


def upload(edge, items):
    created = updated = 0
    for meta, fields, crop, frame in items:
        r = edge.s.post(edge.base + "/api/sightings/", data=fields, timeout=30,
                        files={"image": ("crop.jpg", crop, "image/jpeg"), "frame_image": ("frame.jpg", frame, "image/jpeg")})
        if r.status_code not in (200, 201):
            raise RuntimeError(f"업로드 실패 {meta}: HTTP {r.status_code} {r.text[:300]}")
        s = r.json()
        created += r.status_code == 201
        updated += r.status_code == 200
        log(f"  {'+' if r.status_code == 201 else '='} #{s['id']:<4} {meta['pid']} {meta['cam']} {s['t_best'][11:19]}"
            f" pass{meta['pass']}{' (품질 낮음)' if meta['hard'] else ''}")
    log(f"목격 기록: 새로 {created}건, 이미 있음 {updated}건")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--dataset", default=str(REPO / "dataset" / "FAKE"))
    ap.add_argument("--password", default=os.environ.get("DEMO_PASSWORD"),
                    help="seed_demo 계정 비밀번호 (기본: 환경변수 DEMO_PASSWORD)")
    ap.add_argument("--admin", default="admin")
    ap.add_argument("--edge-user", default="edge1")
    ap.add_argument("--edge-id", default=DEMO_EDGE_ID, help="데모 목격의 edge_id (실제 에지와 다르게)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--reset", action="store_true", help="manage.py clear_sightings --edge-id <id> (로컬 서버, 이 edge_id만)")
    ap.add_argument("--yes", action="store_true", help="서버 카메라 좌표가 달라도 묻지 않고 manifest 로 덮어씀")
    ap.add_argument("--skip-manifest", action="store_true", help="카메라·지도 등록 건너뜀")
    ap.add_argument("--no-base", action="store_true", help="원본 시각 목격 업로드 건너뜀")
    ap.add_argument("--replay", type=int, default=0, help="반복 재생 1..N회차 목격을 바로 올림 (시각 +k·duration)")
    ap.add_argument("--replay-every", type=float, default=0, help="대기 중 SEC초마다 다음 회차를 올림")
    ap.add_argument("--replay-pids", default="target", help="반복 재생할 인물: target(기본) / all / P01,P03")
    args = ap.parse_args()
    if not args.password:
        ap.error("DEMO_PASSWORD 환경변수 또는 --password가 필요합니다 (기본값 없음)")

    ds = Dataset(args.dataset)
    vocab, build_sentence = load_common()
    if args.reset:
        reset_server(args.edge_id)
    edge = Api(args.server, args.edge_user, args.password)
    if not args.skip_manifest:  # 관리자 계정은 카메라·지도 등록에만 필요
        admin = Api(args.server, args.admin, args.password)
        confirm_overwrite(admin, ds.m, args.yes)
        load_manifest(admin, ds.dir, ds.m)

    if args.replay_pids == "all":
        replay_pids = None
    elif args.replay_pids == "target":
        replay_pids = {ds.m.get("target") or sorted(ds.persons)[0]}
    else:
        replay_pids = set(args.replay_pids.split(","))

    if not args.no_base:
        log(f"원본 목격 업로드 ({ds.m['scenario_id']}, edge_id={args.edge_id})")
        upload(edge, build_sightings(ds, vocab, build_sentence, args.edge_id, None, [0], args.seed))
    if args.replay > 0:
        log(f"반복 재생 1~{args.replay}회차 업로드 ({','.join(sorted(replay_pids)) if replay_pids else '전체'})")
        upload(edge, build_sightings(ds, vocab, build_sentence, args.edge_id, replay_pids,
                                     list(range(1, args.replay + 1)), args.seed))

    if args.replay_every <= 0:
        return
    log(f"대기 중 (Ctrl-C로 종료) — {args.replay_every:g}초마다 반복 재생")
    next_pass = args.replay + 1
    try:
        while True:
            time.sleep(args.replay_every)
            try:
                log(f"반복 재생 {next_pass}회차")
                upload(edge, build_sightings(ds, vocab, build_sentence, args.edge_id, replay_pids,
                                             [next_pass], args.seed))
                next_pass += 1
            except (requests.RequestException, RuntimeError) as e:
                log("오류 (다음 회차에 다시 시도):", e)
    except KeyboardInterrupt:
        log("종료")


if __name__ == "__main__":
    main()
