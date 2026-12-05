from eval.match_gt import match_all, match_sighting, select_sightings
from eval.tests.conftest import _t, sighting


def test_exact_frame_match_with_jitter(small_ds):
    m = match_sighting(sighting(1, "cam01", 15, [102, 98, 141, 203]), small_ds)
    assert m["pid"] == "P01" and m["gt_frame"] == 15 and m["iou"] > 0.8


def test_picks_max_iou_person(small_ds):
    m = match_sighting(sighting(1, "cam01", 15, [298, 100, 342, 198]), small_ds)
    assert m["pid"] == "P02"


def test_low_iou_is_unmatched(small_ds):
    m = match_sighting(sighting(1, "cam01", 15, [120, 150, 180, 260]), small_ds)
    assert m["pid"] is None and m["reason"] == "low_iou" and 0 < m["iou"] < 0.5


def test_missing_frame_falls_back_within_2(small_ds):
    # 프레임 25 줄이 없음 → 24/26 중 IoU 최대 (P02 는 10~30 에 있음)
    m = match_sighting(sighting(1, "cam01", 25, [300, 100, 340, 200]), small_ds)
    assert m["pid"] == "P02" and m["gt_frame"] in (24, 26)


def test_frame_beyond_tolerance(small_ds):
    m = match_sighting(sighting(1, "cam01", 500, [300, 100, 340, 200]), small_ds)
    assert m["pid"] is None and m["reason"] == "no_gt_frame"


def test_exact_frame_present_but_empty_does_not_search_neighbors(small_ds):
    # 프레임 21: P01 없음(0~20). 정확한 줄이 있으면 이웃은 기본적으로 안 본다
    s = sighting(1, "cam01", 21, [100, 100, 140, 200])
    assert match_sighting(s, small_ds)["pid"] is None
    assert match_sighting(s, small_ds, neighbors_on_miss=True)["pid"] == "P01"


def test_frame_from_t_best_when_frame_idx_missing(small_ds):
    s = sighting(1, "cam02", None, [50, 50, 90, 150], t_best=_t(45))
    m = match_sighting(s, small_ds)
    assert m["frame_src"] == "t_best" and m["frame"] == 45 and m["pid"] == "P01"


def test_unknown_camera(small_ds):
    assert match_sighting(sighting(1, "cam99", 5, [0, 0, 1, 1]), small_ds)["reason"] == "unknown_camera"


def test_select_sightings_time_and_camera_filter(small_ds):
    ss = [sighting(1, "cam01", 5, [0, 0, 1, 1]), sighting(2, "cam99", 5, [0, 0, 1, 1]),
          sighting(3, "cam01", 5, [0, 0, 1, 1], t_best="2026-12-06T10:00:00+09:00")]
    keep, n_out = select_sightings(ss, small_ds)
    assert [s["id"] for s in keep] == [1] and n_out == 2
    keep, _ = select_sightings(ss, small_ds, time_filter=False)
    assert [s["id"] for s in keep] == [1, 3]


def test_fake_generator_truth_agrees_with_matcher(fake_ds):
    from eval.fake_sightings import make_fake_sightings
    ss, truth = make_fake_sightings(fake_ds, seed=3, p_fp=0.2)
    ms = match_all(ss, fake_ds)
    assert len(ss) > 5 and any(v is None for v in truth.values())
    for m in ms:
        assert m["pid"] == truth[m["id"]], (m, truth[m["id"]])


def test_incomplete_dataset_rejected(small_ds):
    import pytest
    from eval.dataset import Dataset
    (small_ds.root / "INCOMPLETE.txt").write_text("stopped")
    with pytest.raises(ValueError):
        Dataset(small_ds.root)
