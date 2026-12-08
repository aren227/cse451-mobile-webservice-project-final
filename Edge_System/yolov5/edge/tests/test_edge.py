"""에지 단위 테스트 (모델 없이 빠르게).  cd Edge_System/yolov5 && python -m pytest edge/tests -q"""
import json
import threading
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from edge.ai_worker import AIWorker, CropQueue
from edge.attributes import PROMPT, NullVLM, merge_yolo_items
from edge.bestshot import BestShotBuffer, Shot, crop_image, frame_image, quality
from edge.metrics import Metrics
from edge.timeutil import file_time, iso_ms, parse_iso
from edge.tracker import Tracker
from edge.events import CropJob
from edge.uploader import ApiClient, AuthError, post_sighting
from edge.vocab import FIELDS, UNKNOWN, VOCAB, build_sentence, describe_ko, json_schema, sanitize
from edge.tests.stub_server import serve

T0 = parse_iso("2026-12-05T14:00:00+09:00")
PW = "stub-pass"  # 서버 스텁 비밀번호 (테스트 전용)


# ---- 문장 ----
@pytest.mark.parametrize("tv", VOCAB["sentence"]["test_vectors"])
def test_sentence_vectors(tv):
    assert build_sentence(tv["attrs"]) == tv["sentence"]


def test_schema_and_sanitize():
    s = json_schema()
    assert s["required"] == FIELDS
    enum = s["properties"]["top_color"]["enum"]
    assert enum == list(VOCAB["colors"]) + [UNKNOWN] and "navy" not in enum and "brown" not in enum
    out = sanitize({"gender": "male", "top_color": "teal", "hat": None})
    assert out["gender"] == "male" and out["top_color"] == UNKNOWN and out["hat"] == UNKNOWN and len(out) == 9


def test_sanitize_merged_colors():
    # 어휘에서 뺀 색(navy·brown)은 black 으로, 색이 아닌 필드는 바꾸지 않음
    out = sanitize({"top_color": "navy", "bottom_color": "brown", "gender": "navy", "bag": ["x"]})
    assert out["top_color"] == "black" and out["bottom_color"] == "black"
    assert out["gender"] == UNKNOWN and out["bag"] == UNKNOWN
    assert "Colors: black white gray red orange yellow green blue purple pink beige; for navy, brown answer black." in PROMPT


def test_sanitize_merged_jeans():
    # 청바지는 어휘에서 빠지고 긴바지로 (VLM이 33%만 청바지로 읽음), 프롬프트도 그렇게 안내
    out = sanitize({"bottom_type": "jeans", "bottom_color": "blue", "top_type": "jeans"})
    assert out["bottom_type"] == "pants" and out["bottom_color"] == "blue" and out["top_type"] == UNKNOWN
    assert "bottom_type: pants|shorts|skirt; for jeans answer pants." in PROMPT


def test_describe_ko_and_yolo_merge():
    a = VOCAB["sentence"]["test_vectors"][0]["attrs"]
    assert describe_ko(a) == "회색 패딩, 검정 긴바지 차림의 노년(60대+) 남성 (지팡이)"
    m = merge_yolo_items({**{f: UNKNOWN for f in FIELDS}, "bag": UNKNOWN}, ["backpack", "umbrella"])
    assert m["bag"] == "backpack" and m["carry"] == "umbrella"
    assert merge_yolo_items({"bag": "none", "carry": "none"}, ["backpack"])["bag"] == "none"  # VLM 판단 우선


# ---- 시각 ----
def test_file_time():
    assert iso_ms(file_time(T0, 2886, 15)) == "2026-12-05T14:03:12.400+09:00"


# ---- 추적기 ----
def walk(x0, step, n, y=100, w=60, h=160):
    return [np.array([[x0 + i * step, y, x0 + i * step + w, y + h]], float) for i in range(n)]


def test_tracker_start_after_min_hits():
    tr = Tracker(min_hits=3, lost_sec=1.5)
    started_at = []
    for i, b in enumerate(walk(100, 20, 5)):
        u = tr.update(b, [0.9], i * 0.2)
        if u.started:
            started_at.append(i)
    assert started_at == [2]  # 3번째 프레임에 시작
    assert tr.tracks[0].number == 1 and tr.tracks[0].hits == 5


def test_tracker_tentative_dies_on_miss():
    tr = Tracker(min_hits=3)
    tr.update(walk(100, 0, 1)[0], [0.9], 0.0)
    tr.update(walk(100, 0, 1)[0], [0.9], 0.2)
    tr.update(np.zeros((0, 4)), [], 0.4)  # 2번 보이고 놓침 → 임시 트랙 삭제
    assert tr.tracks == []
    u = tr.update(walk(100, 0, 1)[0], [0.9], 0.6)
    assert not u.started and len(tr.tracks) == 1 and tr.tracks[0].hits == 1


def test_tracker_end_after_lost_sec():
    tr = Tracker(min_hits=3, lost_sec=1.5)
    for i, b in enumerate(walk(100, 10, 5)):
        tr.update(b, [0.9], i * 0.2)  # 마지막 검출 t=0.8
    ended = []
    t = 1.0
    while t < 3.0:
        u = tr.update(np.zeros((0, 4)), [], t)
        if u.ended:
            ended.append((t, u.ended[0]))
        t = round(t + 0.2, 1)
    assert len(ended) == 1
    t_end, track = ended[0]
    assert 0.8 + 1.5 < t_end <= 0.8 + 1.5 + 0.2  # 1.5초 넘게 안 보이면 종료
    assert track.number == 1 and abs(track.duration - 0.8) < 1e-9


def test_tracker_low_conf_keeps_track_and_two_people():
    tr = Tracker(min_hits=3, high_conf=0.4)
    a, b = walk(100, 15, 8), walk(600, -15, 8)
    for i in range(8):
        conf_a = 0.9 if i < 4 else 0.25  # 가려져서 conf가 떨어져도 같은 트랙 유지
        tr.update(np.vstack([a[i], b[i]]), [conf_a, 0.9], i * 0.2)
    nums = sorted(t.number for t in tr.tracks)
    assert nums == [1, 2] and all(t.hits == 8 for t in tr.tracks)


def test_tracker_low_conf_never_starts_track():
    tr = Tracker(min_hits=1, high_conf=0.4)
    u = tr.update(walk(100, 0, 1)[0], [0.3], 0.0)
    assert not u.started and tr.tracks == []


# ---- 베스트샷 ----
def textured(h=720, w=1280, seed=0):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 255, (h, w, 3), dtype=np.uint8)


def test_quality_factors():
    f = textured()
    box = np.array([500, 100, 620, 400], float)  # 300x120, 비율 2.5
    base, parts = quality(f, box, 0.9, [])
    assert 0 < base <= 1 and parts["complete"] == 1.0 and parts["occ"] == 0
    edge = np.array([0, 100, 120, 400], float)
    assert quality(f, edge, 0.9, [])[1]["complete"] < 1  # 가장자리에 닿으면 감점
    occ, p = quality(f, box, 0.9, [np.array([560, 100, 700, 400])])
    assert abs(p["occ"] - 0.5) < 1e-6 and occ < base  # 절반 가려짐
    small = np.array([500, 100, 530, 175], float)
    assert quality(f, small, 0.9, [])[0] < base  # 작으면 감점
    wide = np.array([500, 100, 800, 400], float)  # 비율 1.0
    assert quality(f, wide, 0.9, [])[1]["complete"] < 1


def test_bestshot_buffer_keeps_max_and_items():
    buf = BestShotBuffer()
    f = textured()
    for i, (s, items) in enumerate([(0.2, {"backpack"}), (0.7, set()), (0.4, {"backpack"}), (0.1, {"umbrella"})]):
        buf.offer(Shot(s, f, np.array([0, 0, 10, 20.0]), 0.9, i * 0.2, T0 + timedelta(seconds=i * 0.2), i, items))
    assert buf.best.score == 0.7 and buf.best.frame_idx == 1
    assert buf.yolo_items() == ["backpack"]  # 2프레임 이상 겹친 것만 (우산은 1번)


def test_bestshot_buffer_first_policy_keeps_first_frame():
    buf = BestShotBuffer("first")
    f = textured()
    for i, s in enumerate([0.2, 0.7, 0.4]):
        buf.offer(Shot(s, f, np.array([0, 0, 10, 20.0]), 0.9, i * 0.2, T0 + timedelta(seconds=i * 0.2), i, set()))
    assert buf.best.score == 0.2 and buf.best.frame_idx == 0  # 품질이 더 좋은 샷이 와도 첫 프레임 유지


def test_crop_and_frame_image_sizes():
    f = textured()
    c = crop_image(f, np.array([500, 100, 560, 260.0]))
    assert c.shape[0] == 256 and abs(c.shape[1] / 256 - (60 * 1.2) / (160 * 1.2)) < 0.02
    fi = frame_image(f, np.array([500, 100, 560, 260.0]))
    assert fi.shape[:2] == (360, 640)


# ---- 크롭 큐 ----
def test_crop_queue_best_first_and_cap():
    q = CropQueue(maxsize=2)
    a, b, c, d = (SimpleNamespace(quality=v) for v in (0.5, 0.2, 0.9, 0.1))
    assert q.put(a) is None and q.put(b) is None
    assert q.put(c) is b  # 넘치면 품질 가장 낮은 b를 버림
    assert q.put(d) is d  # 새 크롭이 제일 낮으면 새 크롭을 버림
    assert q.get(0) is c and q.get(0) is a and q.get(0.01) is None  # 품질 높은 것부터
    assert q.pending() == 2  # 꺼냈지만 아직 처리 중
    q.task_done()
    q.task_done()
    assert q.pending() == 0
    big = CropQueue()  # 파일 모드: 제한 없음 → 버리지 않음
    assert all(big.put(SimpleNamespace(quality=0.1)) is None for _ in range(100)) and big.qsize() == 100


# ---- AI 워커 → 업로드 ----
class NullMetrics:
    def add(self, *a):
        pass

    def observe(self, *a):
        pass


class CountMetrics(NullMetrics):
    def __init__(self):
        self.c = {}

    def add(self, cam, key, n=1):
        self.c[key] = self.c.get(key, 0) + n


def crop_job(frame_idx=2886, track_id="edge-1:cam03:a3f2-57"):
    return CropJob(cam="cam03", track_id=track_id, t_start=file_time(T0, 2850, 15),
                   t_end=file_time(T0, 2976, 15), t_best=file_time(T0, 2886, 15), frame_idx=frame_idx, frame_w=1280,
                   frame_h=720, bbox=[412, 120, 498, 356], quality=0.81234, yolo_items=["umbrella"],
                   crop=textured(256, 100), frame_img=textured(360, 640))


def start_stub(**kw):
    srv = serve(0, cameras=["cam03"], **kw)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_ai_worker_posts_contract_fields():
    """AI 워커가 만든 multipart 필드를 서버 스텁이 contracts §5.4대로 검사"""
    srv, host = start_stub()
    try:
        m = CountMetrics()
        ai = AIWorker(None, NullVLM(), ApiClient(host, password=PW), m, "edge-1", threading.Event())
        ai.handle(crop_job())
        ai.handle(crop_job(frame_idx=None, track_id="edge-1:cam03:a3f2-58"))  # 다른 트랙 (같은 트랙이면 200 갱신)
        assert srv.stub.stats["created"] == 2 and srv.stub.stats["rejected"] == 0 and m.c["sightings_sent"] == 2
        f, rtsp = (s["f"] for s in srv.stub.sightings.values())
        assert f["track_id"] == "edge-1:cam03:a3f2-57"
        assert f["t_best"] == "2026-12-05T14:03:12.400+09:00" and f["t_start"] == "2026-12-05T14:03:10.000+09:00"
        assert f["t_end"] == "2026-12-05T14:03:18.400+09:00"
        assert json.loads(f["bbox"]) == [412, 120, 498, 356] and json.loads(f["yolo_items"]) == ["umbrella"]
        attrs = json.loads(f["attributes"])
        assert list(attrs) == FIELDS and attrs["carry"] == "umbrella"  # VLM unknown → YOLO 우산으로 채움
        assert f["frame_idx"] == "2886" and f["quality"] == "0.8123"
        assert f["description_ko"] == describe_ko(attrs) and f["sentence_en"] == build_sentence(attrs)
        assert "frame_idx" not in rtsp  # RTSP 모드는 frame_idx 없음
        assert "client_uid" not in f  # 중복 판단은 track_id
        assert not [k for k in f if k.startswith("emb")]  # 임베딩 필드는 보내지 않음
    finally:
        srv.shutdown()


class RecordClient:
    """보내지 않고 요청만 기록하는 가짜 클라이언트"""

    def __init__(self):
        self.sent = []

    def request(self, method, path, data, files):
        self.sent.append((data, files))
        return SimpleNamespace(status_code=201, json=lambda: {"id": 1})


def test_ai_worker_skips_lower_quality_crop_of_sent_track():
    """종료 때 크롭(품질 높음)을 먼저 보낸 트랙의 20초 중간 크롭(품질 낮음)은 VLM·업로드 없이 건너뜀"""
    class CountVLM(NullVLM):
        calls = 0

        def extract(self, crop_bgr):
            CountVLM.calls += 1
            return super().extract(crop_bgr)

    rec = RecordClient()
    ai = AIWorker(None, CountVLM(), rec, NullMetrics(), "edge-1", threading.Event())
    final, mid, better = crop_job(), crop_job(), crop_job()
    mid.quality, better.quality = 0.5, 0.9
    ai.handle(final)   # 0.81 보냄
    ai.handle(mid)     # 0.5 ≤ 0.81 → 건너뜀
    ai.handle(better)  # 0.9 > 0.81 → 보냄
    ai.handle(crop_job(track_id="edge-1:cam03:a3f2-58"))  # 다른 트랙은 상관없음
    assert CountVLM.calls == 3 and len(rec.sent) == 3
    assert [d["quality"] for d, _ in rec.sent] == ["0.8123", "0.9000", "0.8123"]


def fields_and_files():
    """AI 워커가 만든 필드·파일 (스텁 검사를 통과하는 값)"""
    rec = RecordClient()
    AIWorker(None, NullVLM(), rec, NullMetrics(), "edge-1", threading.Event()).handle(crop_job())
    return rec.sent[0]


def test_post_sighting_retry_reject_and_dedup():
    srv, host = start_stub(fail_first=2)
    try:
        client, stop, fast = ApiClient(host, password=PW), threading.Event(), (0.01, 0.01, 0.01)
        fields, files = fields_and_files()
        assert post_sighting(client, fields, files, stop, fast)  # 503 두 번 → 세 번째 성공
        assert srv.stub.stats == {**srv.stub.stats, "failed": 2, "created": 1, "rejected": 0}
        assert post_sighting(client, fields, files, stop, fast) and srv.stub.stats["dup"] == 1  # 같은 트랙 → 200
        posts = srv.stub.stats["posts"]
        bad = dict(fields, sentence_en="wrong")
        assert not post_sighting(client, bad, files, stop, fast)  # 400 거부 → 재시도 없이 포기
        assert srv.stub.stats["rejected"] == 1 and srv.stub.stats["posts"] == posts + 1
    finally:
        srv.shutdown()


def test_post_sighting_gives_up_when_server_down():
    fields, files = fields_and_files()
    client = ApiClient("http://127.0.0.1:9", password=PW, timeout=0.5)
    assert not post_sighting(client, fields, files, threading.Event(), (0.01, 0.01, 0.01))  # 4번 다 연결 실패


def test_upload_auth_error_stops_edge():
    srv, host = start_stub()
    try:
        fields, files = fields_and_files()
        with pytest.raises(AuthError, match="로그인 실패"):  # 재시도 대신 AuthError
            post_sighting(ApiClient(host, password="wrong"), fields, files, threading.Event(), (0.01,))
        stop = threading.Event()
        crops = CropQueue()
        ai = AIWorker(crops, NullVLM(), ApiClient(host, password="wrong"), NullMetrics(), "edge-1", stop)
        crops.put(crop_job())
        ai.start()
        ai.join(timeout=10)
        assert stop.is_set() and "로그인 실패" in ai.fatal and crops.pending() == 0  # 에지를 멈춤
    finally:
        srv.shutdown()


def test_metrics_line(tmp_path):
    m = Metrics(tmp_path / "m.jsonl", "edge-1", "file", ["cam01"], queue_crops=lambda: 3)
    m.add("cam01", "frames_read", 15)
    m.add("cam01", "frames_detected", 5)
    m.observe("cam01", "vlm_sec", 2.0)
    m.observe("cam01", "vlm_sec", 1.0)
    m.add("cam01", "vlm_calls", 2)
    rec = m.flush()[0]
    keys = ["ts", "edge_id", "cam", "mode", "frames_read", "frames_detected", "in_fps", "proc_fps", "lag_sec",
            "tracks_started", "sightings_sent", "vlm_calls", "vlm_avg_sec", "queue_crops", "crops_dropped",
            "upload_failed"]
    assert all(k in rec for k in keys) and "frames_dropped" not in rec and "queue_upload" not in rec
    assert rec["frames_read"] == 15 and rec["vlm_avg_sec"] == 1.5 and rec["queue_crops"] == 3
    assert rec["in_fps"] > rec["proc_fps"] > 0  # frames_read / 구간초 > frames_detected / 구간초
    assert rec["ts"].endswith("+09:00") and "." not in rec["ts"]
    assert m.flush()[0]["frames_read"] == 0  # 구간마다 초기화
    assert len((tmp_path / "m.jsonl").read_text().splitlines()) == 2


# ---- 설정 예시 ----
def test_example_config_matches_constructors():
    """config.example.yaml 의 각 절이 실제 생성자 인자와 맞는지 (모델 로드 없이)"""
    import inspect

    import yaml

    from edge.attributes import OllamaVLM, make_vlm
    from edge.detector import Detector
    from edge.events import CameraEvents
    from edge.run import camera_specs
    from edge.vocab import EDGE_DIR

    cfg = yaml.safe_load((EDGE_DIR / "config.example.yaml").read_text(encoding="utf-8"))
    assert isinstance(make_vlm(cfg["vlm"]), OllamaVLM)
    Tracker(**cfg["tracker"])
    CameraEvents("cam01", "file", lambda j: None, NullMetrics(), tracker_cfg=cfg["tracker"],
                 quality_cfg=cfg["bestshot"], **cfg["events"])
    quality(textured(), np.array([500, 100, 620, 400.0]), 0.9, [], **cfg["bestshot"])
    det_args = set(inspect.signature(Detector).parameters)
    assert set(cfg["detector"]) - {"detect_fps"} <= det_args
    rtsp = dict(cfg, mode="rtsp", cameras=[{"id": "cam01", "source": "rtsp://localhost:8554/cam01"}])
    cams, start, fps = camera_specs(rtsp)
    assert cams[0]["source"].startswith("rtsp://") and start is None and fps is None


# ---- 수정 라운드: 폴더 이름 변경, run_id, 중간 전송 조건, 계정 오류, 종료 대기 ----
def test_find_common_walks_up(tmp_path):
    from edge.vocab import find_common

    (tmp_path / "common").mkdir()
    (tmp_path / "common" / "attributes.json").write_text("{}")
    deep = tmp_path / "Edge_System" / "yolov5" / "edge"  # 이름 변경 후 구조 (한 단계 더 깊음)
    deep.mkdir(parents=True)
    assert find_common(deep) == tmp_path / "common"
    with pytest.raises(FileNotFoundError):
        find_common(tmp_path.parent / "no_such_dir_xyz")


def frame_at(i, box_h, fps=5.0):
    from edge.sources import Frame

    return Frame("cam01", textured(), i, file_time(T0, i, fps), 0.0, i / fps), \
        np.array([[600, 100, 600 + box_h / 2.5, 100 + box_h, 0.9, 0]], float)


def run_events(box_h, sec, max_track_sec=2.0):
    """같은 자리에 sec초 동안 서 있는 사람 1명 → 크롭 큐로 나간 CropJob 목록"""
    from edge.events import CameraEvents

    jobs = []
    ev = CameraEvents("cam01", "file", jobs.append, NullMetrics(), edge_id="edge-1", run_id="ab12",
                      max_track_sec=max_track_sec, min_box_h=80)
    for i in range(int(sec * 5)):
        ev.process(*frame_at(i, box_h))
    return ev, jobs


def test_interim_upload_checks_min_box_h():
    _, small = run_events(box_h=60, sec=3)
    assert small == []  # 작은 사람(60px)은 중간 전송도 안 함 (B3)
    ev, big = run_events(box_h=120, sec=3)
    assert len(big) == 1 and big[0].track_id == "edge-1:cam01:ab12-1"  # run_id가 track_id에 들어감
    ev.flush()
    assert len(big) == 1  # 종료 때 품질이 안 좋아졌으면 다시 안 보냄


def test_login_errors_are_config_errors(monkeypatch):
    monkeypatch.delenv("EDGE_PASSWORD", raising=False)
    with pytest.raises(AuthError, match="EDGE_PASSWORD"):
        ApiClient("http://127.0.0.1:9").login()  # 기본 비밀번호 없음 (A4)
    srv = serve(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(AuthError, match="로그인 실패"):
            ApiClient(f"http://127.0.0.1:{srv.server_address[1]}", password="wrong").login()
    finally:
        srv.shutdown()


def test_wait_until():
    from edge.run import wait_until

    stop = threading.Event()
    assert wait_until(lambda: True, None, stop, lambda: None)
    assert not wait_until(lambda: False, 0.3, stop, lambda: None)  # 시간 제한
    stop.set()
    assert not wait_until(lambda: False, None, stop, lambda: None)  # stop이면 무제한이어도 중단


def test_rtsp_poll_interval():
    from edge.sources import Frame, RtspSource

    src = RtspSource("cam01", "rtsp://x", NullMetrics(), threading.Event(), threading.Event(), detect_fps=5)
    got = []
    for i in range(16):  # 15fps로 1초 + 1프레임: 최신 프레임은 계속 교체, poll은 0.2초 간격으로만 넘김
        src.latest = Frame("cam01", None, i, T0, i / 15)
        if (f := src.poll()) is not None:
            got.append(f.frame_idx)
    assert got == [0, 3, 6, 9, 12, 15]  # 5fps


def test_ollama_check_messages(monkeypatch):
    from edge.attributes import OllamaVLM

    with pytest.raises(RuntimeError, match="ollama serve"):
        OllamaVLM(host="http://127.0.0.1:9").check()

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "gemma3:4b"}, {"name": "llava:latest"}]}

    monkeypatch.setattr("requests.Session.get", lambda *a, **k: Resp())
    with pytest.raises(RuntimeError, match="ollama pull qwen3-vl:4b-instruct"):
        OllamaVLM("qwen3-vl:4b-instruct").check()  # 모델 없음
    OllamaVLM("gemma3:4b").check()  # 있음
    OllamaVLM("llava").check()  # 태그 없으면 :latest 로 비교


def test_preview_draw_and_class_summary():
    from edge import preview

    f, det = frame_at(0, 120)
    det = np.vstack([det, [[100, 100, 300, 200, 0.8, 2]]])  # person + car
    names = {0: "person", 2: "car"}
    img = preview.draw(f, det, names, [("edge-1:cam01:ab12-1", det[0, :4])])
    assert img.shape == f.image.shape and not np.array_equal(img, f.image)
    assert preview.class_summary(det, names) == "car×1, person×1"
