from eval.edge import max_realtime_feeds, summarize_run
from eval.fake_sightings import make_fake_edge_metrics


def _rows(mode, n=6):
    base = {"edge_id": "edge-1", "mode": mode, "tracks_started": 1, "sightings_sent": 1, "queue_crops": 0}
    rows = []
    for k in range(n):
        ts = f"2026-12-05T14:00:{k * 10:02d}+09:00"
        rows.append({**base, "ts": ts, "cam": "cam01", "frames_read": 150, "frames_detected": 50, "vlm_calls": 2,
                     "proc_fps": 5.0, "lag_sec": 0.2})
        rows.append({**base, "ts": ts, "cam": "cam02", "frames_read": 150, "frames_detected": 30, "vlm_calls": 1,
                     "proc_fps": 3.0, "lag_sec": 0.5 * k * 10})
    return rows


def test_ratios_and_file_mode_lag_rule():
    s = summarize_run(_rows("file"))
    c1, c2 = s["cameras"]["cam01"], s["cameras"]["cam02"]
    assert c1["frames_read"] == 900 and c1["vlm_calls"] == 12
    assert c1["vlm_per_processed"] == round(12 / 300, 5) and c1["vlm_per_read"] == round(12 / 900, 5)
    assert s["vlm_per_processed"] == round(18 / 480, 5)
    # 파일 모드: lag 기울기로 판정 (proc_fps 는 안 봄)
    assert c1["lag_slope"] == 0.0 and c1["realtime"] is True
    assert abs(c2["lag_slope"] - 0.5) < 1e-9 and c2["realtime"] is False and "lag" in c2["reason"]
    assert s["realtime"] is False


def test_rtsp_rule_uses_proc_fps_not_lag():
    # RTSP: cam02 는 lag 가 늘어도(이 행에서는) proc_fps 3.0 < 0.9×5 라서 실패, cam01 은 통과
    s = summarize_run(_rows("rtsp"), rule={"detect_fps": 5})
    assert s["cameras"]["cam01"]["realtime"] is True
    assert s["cameras"]["cam02"]["realtime"] is False and "proc_fps" in s["cameras"]["cam02"]["reason"]
    # detect_fps 를 3 으로 설정했던 실행이라면 둘 다 통과
    s3 = summarize_run(_rows("rtsp"), rule={"detect_fps": 3})
    assert s3["realtime"] is True


def test_rtsp_crop_queue_rule():
    # RTSP: proc_fps 가 충분해도 AI(VLM) 크롭 큐가 계속 늘거나 크롭을 버리면 실시간 아님
    rows = [r for r in _rows("rtsp") if r["cam"] == "cam01"]
    assert summarize_run(rows)["realtime"] is True
    grow = [{**r, "queue_crops": k} for k, r in enumerate(rows)]   # 10초마다 1개씩 = 0.1개/s > 0.02
    s = summarize_run(grow)
    assert s["realtime"] is False and "크롭 큐" in s["reason"] and s["cameras"]["cam01"]["queue_slope"] == 0.1
    dropped = [{**r, "crops_dropped": 1 if k == 3 else 0} for k, r in enumerate(rows)]
    assert summarize_run(dropped)["realtime"] is False and "버린 크롭" in summarize_run(dropped)["reason"]
    # 파일 모드는 크롭 큐를 안 봄 (평가는 크롭을 버리지 않고 끝까지 처리)
    assert summarize_run([{**r, "mode": "file"} for r in grow])["realtime"] is True


def test_sparse_run_is_undetermined():
    # 행 2개 → 두 카메라 모두 판정 불가 (proc_fps 가 낮은 cam02 도 실패로 단정하지 않음)
    s = summarize_run(_rows("rtsp", n=2))
    assert s["cameras"]["cam01"]["realtime"] is None and s["cameras"]["cam02"]["realtime"] is None
    assert s["realtime"] is None
    # --min-rows 1 로 명시하면 판정함
    s1 = summarize_run(_rows("rtsp", n=2), rule={"min_rows": 1})
    assert s1["cameras"]["cam01"]["realtime"] is True and s1["realtime"] is False


def test_max_realtime_feeds_rtsp_flat_lag():
    runs = [(f"{n}cam", make_fake_edge_metrics(n, capacity_fps=25, mode="rtsp")) for n in (1, 2, 4, 8)]
    assert all(r["lag_sec"] < 1 for _, rows in runs for r in rows)   # RTSP: 과부하여도 lag 는 그대로
    res = max_realtime_feeds(runs)
    assert [r["realtime"] for r in res["runs"]] == [True, True, True, False]
    assert res["max_realtime_feeds"] == 4


def test_max_realtime_feeds_file_mode_lag_growth():
    runs = [(f"{n}cam", make_fake_edge_metrics(n, capacity_fps=25, mode="file")) for n in (1, 2, 4, 8)]
    res = max_realtime_feeds(runs)
    assert res["max_realtime_feeds"] == 4 and "lag" in res["runs"][-1]["reason"]


def test_max_realtime_feeds_skips_undetermined_and_uses_first_failure():
    runs = [("1cam", make_fake_edge_metrics(1)), ("2cam", make_fake_edge_metrics(2, capacity_fps=6)),
            ("4cam", make_fake_edge_metrics(4)), ("8cam", make_fake_edge_metrics(8, duration_sec=20))]
    res = max_realtime_feeds(runs)
    assert res["runs"][-1]["realtime"] is None and res["num_undetermined"] == 1
    assert res["max_realtime_feeds"] == 1   # 2대에서 처음 실패 → 4대 통과는 인정 안 함
