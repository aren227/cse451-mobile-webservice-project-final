"""§17.4 기본 시스템(중간 코드) 게시물 수 측정.

중간 코드 `detect.py` + `changedetection.py` 를 **수정 없이** 그대로 돌리고, ChangeDetection.add / send 를
감싸서 게시물마다 프레임 번호를 기록한 뒤 GT 와 비교한다. 중간 코드 venv(torch)로 실행
:

    Edge_System/yolov5/.venv/bin/python -m eval.baseline --dataset dataset/S1 --cam cam01 [--device mps]
    Edge_System/yolov5/.venv/bin/python -m eval.baseline --video my_walk.mp4               # 실제 영상: GT 없이 개수만
    BLOG_USERNAME=baseline5578 BLOG_PASSWORD=... Edge_System/yolov5/.venv/bin/python -m eval.baseline \
        --dataset dataset/S1 --cam cam01 --post http://127.0.0.1:8010        # 로컬 서버 /api_root/Post/ 에도 실제 게시

- 기본(--post 없음): 서버 없이 실행. changedetection 모듈의 requests 만 가짜로 바꿔 로그인·게시 요청을 보내지 않음
- 게시물 판정은 중간 코드 그대로 (클래스별 0→1 전환이면 게시, 본문 = 클래스 이름 + 시각)
- 게시 이미지에 찍힌 인물 = 그 프레임의 YOLO person 박스(--save-txt 라벨)와 IoU ≥ --iou 인 GT 인물
출력: eval/out/<dataset>/baseline_<cam>/ 또는 eval/out/baseline_<영상 이름>/ → baseline.json, baseline.md,
      yolo/labels/(프레임별 검출), yolo/detected/(중간 코드가 저장한 게시 이미지)
"""
import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from .common import REPO, iou, save_json
from .dataset import Dataset

PERSON = 0  # COCO person
# 중간 코드 폴더 (이름 변경 전/후 모두 찾음)
YOLO_DIRS = [REPO / "YOLOv5", REPO / "Edge_System" / "yolov5"]


def find_yolo_dir():
    for d in YOLO_DIRS:
        if (d / "detect.py").exists() and (d / "changedetection.py").exists():
            return d
    sys.exit(f"중간 코드(detect.py, changedetection.py)를 찾지 못함: {[str(d) for d in YOLO_DIRS]}")


# ---------------------------------------------------------------- 중간 코드 실행 + 기록

class _OfflineResponse:
    status_code = 201

    def raise_for_status(self):
        pass

    def json(self):
        return {"token": "offline-baseline"}

    def __repr__(self):
        return "<Response [201] (오프라인: 기록만)>"


class _OfflineRequests:
    """서버 없이 실행할 때 changedetection.requests 대신 사용: 요청을 보내지 않고 성공 응답."""

    def post(self, *args, **kwargs):
        return _OfflineResponse()


def install_recorder(cd_module):
    """ChangeDetection.add/send 를 감싸 프레임 번호·게시물을 기록 (원래 함수는 그대로 호출)."""
    rec = {"frame": -1, "person": [], "posts": []}
    cls = cd_module.ChangeDetection
    orig_add, orig_send = cls.add, cls.send

    def add(self, names, detected_current, save_dir, image):
        rec["frame"] += 1  # detect.py 는 프레임마다 add 를 한 번 부름 → 0부터 프레임 번호
        rec["person"].append(int(detected_current[PERSON]))
        return orig_add(self, names, detected_current, save_dir, image)

    def send(self, save_dir, image):
        rec["posts"].append({"frame": rec["frame"], "title": self.title,
                             "classes": [c.strip() for c in self.text.split(",") if c.strip()],
                             "wall": datetime.now().astimezone().isoformat(timespec="milliseconds")})
        return orig_send(self, save_dir, image)

    cls.add, cls.send = add, send
    return rec


def run_midterm(video, out_dir, post_url=None, device="", conf=0.25):
    """중간 코드 detect.run 을 그대로 실행 → (기록, 라벨 폴더, 걸린 초)."""
    yolo = find_yolo_dir()
    sys.path.insert(0, str(yolo))
    os.environ.pop("FACE_DB", None)  # 얼굴 인식 모드(편의 기능 10-1)가 아닌 기본 변화 감지로
    import changedetection  # noqa: E402  (YOLOv5 venv 에서만 import 가능)
    import detect  # noqa: E402

    if post_url:
        changedetection.ChangeDetection.HOST = post_url.rstrip("/")
    else:
        changedetection.requests = _OfflineRequests()
    rec = install_recorder(changedetection)
    shutil.rmtree(out_dir / "yolo", ignore_errors=True)  # 라벨 파일은 덧붙여 쓰므로 이전 결과 삭제
    t0 = time.monotonic()
    detect.run(weights=yolo / "yolov5s.pt", source=str(video), project=str(out_dir), name="yolo", exist_ok=True,
               nosave=True, save_txt=True, device=device, conf_thres=conf)
    return rec, out_dir / "yolo" / "labels", time.monotonic() - t0


def load_person_boxes(labels_dir, stem, W, H):
    """detect.py --save-txt 라벨 (<stem>_<frame>.txt, frame 은 1부터, 정규화 xywh) → {0부터 프레임: [bbox]}."""
    out = {}
    for p in Path(labels_dir).glob(f"{stem}_*.txt"):
        f = int(p.stem.rsplit("_", 1)[1]) - 1
        for line in p.read_text().splitlines():
            c, x, y, w, h = (float(v) for v in line.split()[:5])
            if int(c) == PERSON:
                out.setdefault(f, []).append([(x - w / 2) * W, (y - h / 2) * H, (x + w / 2) * W, (y + h / 2) * H])
    return out


# ---------------------------------------------------------------- 집계

def count_only(rec, fps):
    """GT 없이 셀 수 있는 것: 게시물 수, 클래스별 수, 분당 게시물, person 검출 프레임 비율."""
    n_frames = len(rec["person"])
    minutes = n_frames / fps / 60 if fps else None
    by_class = {}
    for p in rec["posts"]:
        for c in p["classes"]:
            by_class[c] = by_class.get(c, 0) + 1
    return {
        "frames": n_frames, "fps": fps, "minutes": round(minutes, 3) if minutes else None,
        "posts": len(rec["posts"]),
        "posts_with_person": sum(1 for p in rec["posts"] if "person" in p["classes"]),
        "posts_by_class": dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
        "posts_per_minute": round(len(rec["posts"]) / minutes, 2) if minutes else None,
        "person_frames_ratio": round(sum(rec["person"]) / n_frames, 4) if n_frames else None,
        "attr_fields_in_post": 0,  # 본문 = 클래스 이름 + 시각 → 인상착의 9개 필드 중 0개
    }


def compare_with_gt(ds, cam, rec, boxes, iou_thr=0.5):
    """게시물 ↔ GT: 포착 인물, 놓친 인물, 중복 게시, 타깃까지 넘겨볼 게시물 수, 가려진 등장."""
    gt = ds.gt[cam]
    seen, rows = set(), []
    for i, p in enumerate(rec["posts"], 1):
        pids = set()
        for b in boxes.get(p["frame"], []):  # 그 프레임 YOLO person 박스와 겹치는 GT 인물
            best = max(gt.get(p["frame"], []), key=lambda o: iou(b, o["bbox"]), default=None)
            if best and iou(b, best["bbox"]) >= iou_thr:
                pids.add(best["pid"])
        new = pids - seen
        seen |= pids
        kind = "new" if new else ("duplicate" if pids else "empty")
        rows.append({"no": i, "frame": p["frame"], "classes": p["classes"], "pids": sorted(pids), "new": sorted(new),
                     "kind": kind})
    apps = [a for a in ds.appearances() if a["cam"] == cam]
    present = {a["pid"] for a in apps}
    # 등장 시작 직전 프레임에 이미 person 이 검출 중 → 0→1 전환이 없어 게시될 수 없는 등장
    masked = [a for a in apps if a["f_in"] > 0 and a["f_in"] - 1 < len(rec["person"]) and rec["person"][a["f_in"] - 1]]
    target_no = next((r["no"] for r in rows if ds.target in r["pids"]), None)
    return {
        "persons_in_camera": len(present),
        "persons_captured": len(seen & present),
        "persons_missed": sorted(present - seen),
        "posts_new_person": sum(r["kind"] == "new" for r in rows),
        "posts_duplicate": sum(r["kind"] == "duplicate" for r in rows),
        "posts_empty": sum(r["kind"] == "empty" for r in rows),
        "appearances": len(apps),
        "appearances_started_while_person_present": len(masked),
        "target": ds.target, "target_in_camera": ds.target in present,
        "posts_until_target": target_no,
        "iou_thr": iou_thr,
        "posts_detail": rows,
    }


def write_md(path, title, counts, cmp_, meta):
    L = [f"# 기본 시스템(중간 코드) 게시물 측정 — {title}", "",
         f"- 입력: `{meta['video']}` ({counts['frames']}프레임, {counts['fps']}fps, {counts['minutes']}분)",
         f"- 실행: 중간 코드 `detect.py` + `changedetection.py` 수정 없이, {meta['mode']}, 처리 {meta['elapsed_sec']}초",
         f"- 생성: {meta['generated_at']}", "",
         "| 항목 | 값 |", "|---|---|",
         f"| 게시물 수 | {counts['posts']} |",
         f"| 분당 게시물 | {counts['posts_per_minute']} |",
         f"| person 이 포함된 게시물 | {counts['posts_with_person']} |",
         f"| 클래스별 게시 | {', '.join(f'{k} {v}' for k, v in counts['posts_by_class'].items()) or '–'} |",
         f"| person 검출 프레임 비율 | {counts['person_frames_ratio']} |",
         "| 게시물의 인상착의 정보 | 0/9 (본문 = 클래스 이름 + 시각) |"]
    if cmp_:
        L += [f"| 카메라에 나온 인물 (GT) | {cmp_['persons_in_camera']} |",
              f"| **서로 다른 인물 포착** | {cmp_['persons_captured']} |",
              f"| **놓친 인물** | {len(cmp_['persons_missed'])} ({', '.join(cmp_['persons_missed']) or '–'}) |",
              f"| 새 인물이 찍힌 게시물 | {cmp_['posts_new_person']} |",
              f"| **중복 게시** (이미 찍힌 인물만) | {cmp_['posts_duplicate']} |",
              f"| 인물 없는 게시물 (다른 클래스·오검출) | {cmp_['posts_empty']} |",
              f"| 등장 시작 때 이미 person 검출 중 (게시 불가) | {cmp_['appearances_started_while_person_present']} / {cmp_['appearances']} |",
              f"| 타깃 {cmp_['target']} 이 처음 찍힌 게시물 번호 (넘겨볼 게시물 수) | "
              f"{cmp_['posts_until_target'] if cmp_['target_in_camera'] else '이 카메라에 안 나옴'} |"]
        L += ["", f"포착 판정: 게시 프레임의 YOLO person 박스와 GT 박스 IoU ≥ {cmp_['iou_thr']}. "
              "같은 입력으로 우리 시스템: `python -m eval.run --dataset … --edge-id <평가용> --cams <cam> --skip-search`."]
    Path(path).write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m eval.baseline", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--dataset", help="데이터셋 폴더 (--cam 과 함께, GT 비교)")
    src.add_argument("--video", help="실제 영상 (GT 없이 개수만)")
    ap.add_argument("--cam", default="cam01")
    ap.add_argument("--post", default=None, help="이 서버의 /api_root/Post/ 에도 게시 (BLOG_USERNAME/BLOG_PASSWORD)")
    ap.add_argument("--device", default="", help="'' = 중간 코드 기본(CPU/CUDA), 'mps' = Apple GPU")
    ap.add_argument("--conf", type=float, default=0.25, help="detect.py --conf-thres (중간 코드 기본 0.25)")
    ap.add_argument("--iou", type=float, default=0.5, help="게시 이미지 인물 판정 IoU")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)

    ds = None
    if a.dataset:
        ds = Dataset(a.dataset)
        if a.cam not in ds.cameras:
            sys.exit(f"manifest 에 없는 카메라: {a.cam}")
        video, fps, (W, H) = ds.root / ds.cameras[a.cam]["video"], ds.fps, ds.resolution
        out = Path(a.out) if a.out else REPO / "eval" / "out" / ds.name / f"baseline_{a.cam}"
        title = f"{ds.name} {a.cam}"
    else:
        import cv2
        video = Path(a.video)
        cap = cv2.VideoCapture(str(video))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        out = Path(a.out) if a.out else REPO / "eval" / "out" / f"baseline_{video.stem}"
        title = video.name
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    rec, labels, elapsed = run_midterm(video.resolve(), out, a.post, a.device, a.conf)
    counts = count_only(rec, fps)
    cmp_ = compare_with_gt(ds, a.cam, rec, load_person_boxes(labels, video.stem, W, H), a.iou) if ds else None
    meta = {"video": str(video), "mode": f"게시 → {a.post}" if a.post else "오프라인(게시 요청 안 보냄, 기록만)",
            "elapsed_sec": round(elapsed, 1), "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "device": a.device or "default", "conf": a.conf}
    save_json({"meta": meta, "counts": counts, "gt": cmp_, "posts": rec["posts"]}, out / "baseline.json")
    write_md(out / "baseline.md", title, counts, cmp_, meta)
    print(json.dumps({k: v for k, v in {**counts, **(cmp_ or {})}.items() if k != "posts_detail"},
                     ensure_ascii=False, indent=1))
    print(f"-> {out / 'baseline.md'}")


if __name__ == "__main__":
    main()
