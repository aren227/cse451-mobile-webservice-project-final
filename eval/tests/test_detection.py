from eval.detection import detection_metrics
from eval.match_gt import match_all
from eval.tests.conftest import sighting


def test_detection_metrics(small_ds):
    ss = [
        sighting(1, "cam01", 5, [100, 100, 140, 200]),    # P01 cam01 등장
        sighting(2, "cam01", 18, [101, 100, 140, 200]),   # P01 cam01 중복
        sighting(3, "cam01", 20, [300, 100, 340, 200]),   # P02 cam01 등장
        sighting(4, "cam01", 50, [500, 10, 540, 100]),    # GT 없음 → 비매칭
        sighting(5, "cam02", 61, [50, 50, 90, 150]),      # 프레임 61: GT 없음(40~60) → 비매칭
    ]
    ms = match_all(ss, small_ds)
    d = detection_metrics(small_ds, ms)
    assert d["num_appearances"] == 3
    assert d["num_detected"] == 2                  # cam02 P01 등장 놓침
    assert abs(d["appearance_recall"] - 2 / 3) < 1e-3
    assert d["dup_per_detected_appearance"] == 1.5  # 3 목격 / 2 검출 등장
    assert d["extra_per_detected_appearance"] == 0.5
    assert d["num_unmatched"] == 2 and d["unmatched_rate"] == 0.4
    assert d["sightings_per_appearance_hist"] == {"0": 1, "1": 1, "2": 1}
    assert d["per_camera"]["cam02"]["recall"] == 0.0
    assert d["target"]["appearances"] == 2 and d["target"]["detected"] == 1
    assert {"pid": "P01", "cam": "cam02", "f_in": 40, "f_out": 60} in d["missed_appearances"]


def test_matched_outside_appearance_with_tolerance(small_ds):
    from eval.detection import assign_appearances
    apps = small_ds.appearances()
    ms = [{"id": 1, "pid": "P01", "cam": "cam01", "frame": 28},   # f_out=20, 8 프레임 밖 (fps 10 → 허용 10)
          {"id": 2, "pid": "P01", "cam": "cam01", "frame": 35}]   # 15 프레임 밖 → 구간 밖
    assign_appearances(ms, apps, small_ds.fps, tol_sec=1.0)
    assert ms[0]["app_idx"] is not None and ms[1]["app_idx"] is None
