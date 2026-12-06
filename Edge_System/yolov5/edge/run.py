"""에지 진입점: 설정 로드 → 입력·검출·추적·AI(+업로드)·search-job·지표 워커 실행.

    cd Edge_System/yolov5 && python -m edge.run --config edge/config.yaml

구조:
  FrameSource ×N (스레드) → 검출 루프(메인 스레드, 카메라 배치 YOLOv5) → 카메라별 추적·이벤트·베스트샷
  → 크롭 큐(품질 높은 것부터) → AI 워커(VLM + CLIP → POST /api/sightings/)
  SearchJobWorker (독립, CLIP 텍스트 인코더 공유) / Metrics (10초마다)
"""
import argparse
import json
import logging
import secrets
import threading
import time
from pathlib import Path

import requests
import yaml

from .ai_worker import AIWorker, CropQueue
from .attributes import make_vlm
from .detector import Detector
from .embedder import ClipEmbedder
from . import preview
from .events import CameraEvents
from .metrics import Metrics
from .search_jobs import SearchJobWorker
from .sources import FileSource, RtspSource
from .timeutil import parse_iso
from .uploader import ApiClient, AuthError
from .vocab import YOLO_DIR

log = logging.getLogger("edge")


def resolve(p):
    """상대 경로는 Edge_System/yolov5/ 기준"""
    p = Path(p)
    return p if p.is_absolute() else (YOLO_DIR / p).resolve()


def camera_specs(cfg):
    """설정의 cameras + (파일 모드) manifest → [(id, source)], start_time, fps"""
    cams = [dict(c) for c in cfg.get("cameras") or []]
    start_time = parse_iso(cfg["start_time"]) if cfg.get("start_time") else None
    fps = None
    if cfg.get("mode", "file") == "file" and cfg.get("manifest"):
        mpath = resolve(cfg["manifest"])
        man = json.loads(mpath.read_text(encoding="utf-8"))
        start_time, fps = parse_iso(man["start_time"]), float(man["fps"])
        by_id = {c["id"]: str(mpath.parent / c["video"]) for c in man["cameras"]}
        if not cams:  # cameras를 비워두면 manifest의 모든 카메라
            cams = [{"id": cid} for cid in by_id]
        for c in cams:
            c.setdefault("source", by_id.get(c["id"]))
    for c in cams:
        if not c.get("source"):
            raise ValueError(f"카메라 {c['id']}: source 없음")
    return cams, start_time, fps


def setup_logging(level):
    """모든 로그 줄 앞에 날짜·시각 (YOLOv5 모델 요약을 찍는 ultralytics 로거도 같은 형식으로)"""
    fmt = logging.Formatter("%(asctime)s %(levelname).1s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    logging.basicConfig(level=level)
    for name in ("", "ultralytics"):
        for h in logging.getLogger(name).handlers:
            h.setFormatter(fmt)


def mean(totals, key):
    """Metrics.summary()의 누적 합·개수 → 평균"""
    return totals.get(key + "_sum", 0) / totals[key + "_n"] if totals.get(key + "_n") else 0.0


def wait_until(done, limit, stop, progress, every=10.0):
    """done()이 참이 될 때까지 대기 (limit초, None이면 무제한). stop이 켜지면 중단. every초마다 progress()"""
    t0 = last = time.monotonic()
    while not done():
        if stop.is_set() or (limit is not None and time.monotonic() - t0 > limit):
            return False
        if time.monotonic() - last >= every:
            progress()
            last = time.monotonic()
        time.sleep(0.2)
    return True


def main():
    ap = argparse.ArgumentParser(description="CCTV 에지: 검출·추적·베스트샷·VLM·임베딩·업로드")
    ap.add_argument("--config", default="edge/config.yaml")
    ap.add_argument("--edge-id", help="설정의 edge_id 덮어쓰기 (평가 실행마다 다르게, 예: edge-eval-S1)")
    ap.add_argument("--cameras", help="이 에지가 맡을 카메라만 (쉼표 구분, 예: cam01,cam02)")
    ap.add_argument("--max-sec", type=float, default=0, help="이 시간(초) 후 종료 (처리량 측정용)")
    ap.add_argument("--linger", type=float, default=0, help="파일 처리 후 search-job 워커를 더 유지할 시간(초)")
    ap.add_argument("--show", action="store_true", help="미리보기 창 (bbox·track_id·클래스·카메라·시각), q로 종료")
    ap.add_argument("--all-classes", action="store_true", help="COCO 80클래스 전부 검출·표시·로그 (요구조건 1-2 증빙)")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args()

    setup_logging(args.log_level)
    cfg_path = resolve(args.config)
    if not cfg_path.exists():
        raise SystemExit(f"설정 파일 없음: {cfg_path} (edge/config.example.yaml을 복사해서 만드세요)")
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    edge_id, mode = args.edge_id or cfg.get("edge_id", "edge-1"), cfg.get("mode", "file")
    run_id = secrets.token_hex(2)  # 실행 구분자: track_id = {edge_id}:{cam}:{run_id}-{n} (재시작해도 안 겹침)
    cams, start_time, fps = camera_specs(cfg)
    if args.cameras:
        keep = set(args.cameras.split(","))
        cams = [c for c in cams if c["id"] in keep]
    log.info("edge_id=%s run_id=%s mode=%s cameras=%s", edge_id, run_id, mode, [c["id"] for c in cams])

    # ---- 시작 전 확인: 서버 계정, Ollama (모델 로드 전에 설정 오류를 바로 알림) ----
    scfg = cfg.get("server") or {}
    upload_on = bool(scfg.get("enabled", True))
    client = ApiClient(scfg.get("host", "http://127.0.0.1:8000"), timeout=float(scfg.get("timeout", 10)))
    if upload_on:
        try:
            client.login()
        except AuthError as e:
            raise SystemExit(f"서버 설정 오류: {e}") from None
        except requests.RequestException as e:
            raise SystemExit(f"서버에 연결할 수 없음 ({client.host}, {e.__class__.__name__}): "
                             "서버가 켜져 있는지, server.host가 맞는지 확인") from None
    vlm = make_vlm(cfg.get("vlm"))
    try:
        vlm.check()
    except RuntimeError as e:
        raise SystemExit(f"VLM 설정 오류: {e}") from None
    log.info("VLM: %s", vlm.name)

    stop, wake = threading.Event(), threading.Event()
    dcfg = dict(cfg.get("detector") or {})
    detect_fps = float(dcfg.pop("detect_fps", 5))
    if args.all_classes:
        dcfg["classes"] = "all"
    # 크롭 큐: 품질 높은 것부터 처리. RTSP는 크기 제한(넘치면 품질 가장 낮은 것 버림) / 파일 모드(평가)는 버리지 않음
    crops = CropQueue(None if mode == "file" else int((cfg.get("ai") or {}).get("queue_size", 32)))
    metrics = Metrics(resolve((cfg.get("metrics") or {}).get("path", "runs/edge/edge_metrics.jsonl")), edge_id, mode,
                      [c["id"] for c in cams], float((cfg.get("metrics") or {}).get("interval", 10)), crops.qsize)

    # ---- 모델 ----
    t0 = time.perf_counter()
    detector = Detector(**dcfg)
    log.info("YOLOv5 로드 %.1fs (device=%s, classes=%s)", time.perf_counter() - t0, detector.device,
             "80개 전부" if detector.classes is None else detector.classes)
    t0 = time.perf_counter()
    embedder = ClipEmbedder(**(cfg.get("clip") or {}))
    log.info("CLIP 로드 %.1fs (%s, dim=%d)", time.perf_counter() - t0, embedder.emb_model, embedder.emb_dim)

    # ---- 서버 (search-job) ----
    jcfg = cfg.get("search_jobs") or {}
    jobs = None
    if upload_on and jcfg.get("enabled", True):
        jobs = SearchJobWorker(ApiClient(client.host, timeout=client.timeout), embedder, stop,
                               float(jcfg.get("interval", 2.0)))

    # ---- 입력·이벤트 ----
    ecfg = dict(cfg.get("events") or {})
    ccfg = cfg.get("crop") or {}
    if ecfg.get("shot_policy", "best") != "best":
        log.warning("events.shot_policy=%s — 베스트샷 대신 트랙 첫 프레임을 씀 (적용 전 비교 측정용)", ecfg["shot_policy"])

    def emit(job):
        dropped = crops.put(job)
        if dropped is not None:
            metrics.add(dropped.cam, "crops_dropped")
            log.warning("크롭 큐 가득 → 품질 가장 낮은 크롭 버림 (%s q=%.3f)", dropped.track_id, dropped.quality)

    sources, events = [], {}
    for c in cams:
        if mode == "rtsp":
            src = RtspSource(c["id"], c["source"], metrics, wake, stop, detect_fps)
        else:
            src = FileSource(c["id"], resolve(c["source"]), metrics, wake, stop, detect_fps, fps, start_time)
            log.info("[%s] %s %dx%d %.1ffps stride=%d start=%s", c["id"], src.path, *src.frame_size, src.fps,
                     src.stride, src.start_time.isoformat())
        sources.append(src)
        events[c["id"]] = CameraEvents(
            c["id"], mode, emit, metrics, edge_id=edge_id, run_id=run_id, tracker_cfg=cfg.get("tracker"),
            quality_cfg=cfg.get("bestshot"), crop_margin=ccfg.get("margin", 0.1), crop_height=ccfg.get("height", 256),
            frame_width=ccfg.get("frame_width", 640), **ecfg)

    ai = AIWorker(crops, vlm, embedder, client if upload_on else None, metrics, edge_id, stop)
    workers = [metrics, ai] + ([jobs] if jobs else []) + sources
    for w in workers:
        w.start()

    # ---- 검출 루프 (메인 스레드) ----
    t_start = time.monotonic()
    det_time, det_frames, det_batches = 0.0, 0, 0
    last_classes = {}  # --all-classes: 카메라별 마지막으로 로그한 클래스 요약
    try:
        while not stop.is_set():
            if args.max_sec and time.monotonic() - t_start > args.max_sec:
                log.info("--max-sec %.0f초 도달", args.max_sec)
                break
            wake.clear()
            frames = [f for s in sources if (f := s.poll()) is not None]
            if not frames:
                if mode == "file" and all(s.finished for s in sources):
                    break
                wake.wait(0.05)
                continue
            t0 = time.perf_counter()
            dets = detector.detect([f.image for f in frames])
            det_time += time.perf_counter() - t0
            det_frames += len(frames)
            det_batches += 1
            for f, d in zip(frames, dets):
                tracks = events[f.cam].process(f, d)
                metrics.add(f.cam, "frames_detected")
                now = time.monotonic()
                if f.video_sec is not None:  # 파일: 처리 시작 후 경과 시간 − 영상 시각 (양수면 실시간보다 늦음)
                    src = next(s for s in sources if s.cam_id == f.cam)
                    metrics.observe(f.cam, "lag", (now - src.start_mono) - f.video_sec)
                else:  # RTSP: 프레임 수신 → 처리 완료
                    metrics.observe(f.cam, "lag", now - f.recv_mono)
                if args.all_classes:  # 검출 클래스 구성이 바뀔 때만 로그
                    summary = preview.class_summary(d, detector.names)
                    if summary != last_classes.get(f.cam):
                        log.info("[%s] frame %d 검출 클래스: %s", f.cam, f.frame_idx, summary)
                        last_classes[f.cam] = summary
                if args.show:
                    preview.show(f, d, detector.names, tracks)
            if args.show and preview.quit_pressed():
                log.info("미리보기 창에서 q → 종료")
                break
    except KeyboardInterrupt:
        log.info("중단 (Ctrl+C)")
    except Exception:  # 어떤 오류가 나도 아래 정리(남은 트랙·크롭)는 실행
        log.exception("검출 루프 오류 → 정리 후 종료")
    wall = time.monotonic() - t_start
    if args.show:
        preview.close()

    # ---- 종료: 남은 트랙 → 크롭 큐(VLM·업로드) ----
    try:
        for ev in events.values():
            ev.flush()
        # 파일 모드(평가)는 크롭을 끝까지 처리 (평가 데이터 보존), RTSP는 drain_timeout까지
        drain = None if mode == "file" else float(cfg.get("drain_timeout", 300))
        wait_until(lambda: crops.pending() == 0, drain, stop,
                   lambda: log.info("마무리: 크롭 %d개 남음 (VLM 처리 중)", crops.pending()))
        if args.linger and jobs:
            log.info("search-job 워커 %.0f초 더 유지", args.linger)
            stop.wait(args.linger)
    except KeyboardInterrupt:
        log.warning("마무리 중 강제 종료 (Ctrl+C)")
    finally:
        stop.set()
        ai.join(timeout=15)  # 처리 중인 크롭 1개는 마무리
        if jobs:
            jobs.join(timeout=5)
        metrics.stop()
        if crops.pending():
            log.warning("미처리 크롭 %d개를 버림 → 목격 기록 누락 (평가라면 다시 실행할 것)", crops.pending())

    tot = metrics.summary()
    fps_all = det_frames / det_time if det_time else 0
    log.info("요약: 검출 %d프레임 / %d배치, YOLO 순수 %.1f fps (배치 %.1fms), 전체 %.1fs", det_frames, det_batches,
             fps_all, 1000 * det_time / max(det_batches, 1), wall)
    for cam, v in tot.items():
        log.info("요약 [%s] read=%d detected=%d tracks=%d vlm=%d (평균 %.2fs) sent=%d (트랙 종료→등록 평균 %.1fs) "
                 "upload_failed=%d dropped_crops=%d", cam, v.get("frames_read", 0), v.get("frames_detected", 0),
                 v.get("tracks_started", 0), v.get("vlm_calls", 0), mean(v, "vlm_sec"), v.get("sightings_sent", 0),
                 mean(v, "upload_latency"), v.get("upload_failed", 0), v.get("crops_dropped", 0))
    if jobs:
        log.info("요약: search-job 처리 %d건", jobs.done)
    fatal = ai.fatal or (jobs.fatal if jobs else None)
    if fatal:
        raise SystemExit(f"설정 오류로 종료: {fatal}")


if __name__ == "__main__":
    main()
