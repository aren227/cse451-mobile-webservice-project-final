import json

from eval.fake_sightings import make_fake_edge_metrics, make_fake_sightings, write_jsonl
from eval.run import main


def test_offline_run_writes_report(fake_ds, tmp_path):
    ss, _ = make_fake_sightings(fake_ds, seed=1)
    sp = tmp_path / "s.json"
    sp.write_text(json.dumps(ss))
    e1, e8 = tmp_path / "e1.jsonl", tmp_path / "e8.jsonl"
    write_jsonl(make_fake_edge_metrics(1), e1)
    write_jsonl(make_fake_edge_metrics(8), e8)
    out = tmp_path / "out"
    m = main(["--dataset", str(fake_ds.root), "--edge-id", "edge-1", "--sightings-file", str(sp), "--skip-search",
              "--out", str(out), "--edge-metrics", str(e1), str(e8)])
    assert (out / "report.md").exists() and (out / "metrics.json").exists() and (out / "matches.json").exists()
    assert m["detection"]["num_sightings"] == len(ss)
    assert m["edge"]["maxfeeds"]["max_realtime_feeds"] == 1
    assert "search" not in m
    for png in ("detection.png", "attr_accuracy.png", "confusion_colors.png", "edge_maxfeeds.png"):
        assert (out / "charts" / png).stat().st_size > 1000
    md = (out / "report.md").read_text()
    assert "등장 검출률" in md and "속성 정확도" in md and "최대 실시간 피드 수 = 1" in md


def test_offline_run_with_mock_search(fake_ds, tmp_path):
    ss, _ = make_fake_sightings(fake_ds, seed=2)
    sp = tmp_path / "s.json"
    sp.write_text(json.dumps({"results": ss}))   # 페이지 응답 형태도 허용
    out = tmp_path / "out"
    m = main(["--dataset", str(fake_ds.root), "--all-edges", "--sightings-file", str(sp), "--mock-search",
              "--out", str(out)])
    assert m["search"]["mock"] and m["search"]["summary"]["final"]["n"] > 0
    md = (out / "report.md").read_text()
    assert "MOCK" in md and "상한값" in md and "놓침으로 셈" in md
    assert (out / "charts" / "search.png").exists()


def test_edge_id_or_all_edges_required(fake_ds, tmp_path):
    import pytest
    sp = tmp_path / "s.json"
    sp.write_text("[]")
    with pytest.raises(SystemExit):
        main(["--dataset", str(fake_ds.root), "--sightings-file", str(sp), "--skip-search"])


def test_edge_id_filter_and_cams(fake_ds, tmp_path):
    ss, _ = make_fake_sightings(fake_ds, seed=1, p_fp=0.0, p_miss=0.0)
    demo = [dict(s, id=10000 + s["id"], edge_id="demo-5578") for s in ss]   # 데모 기록이 섞인 서버 흉내
    sp = tmp_path / "s.json"
    sp.write_text(json.dumps(ss + demo))
    out = tmp_path / "out"
    m = main(["--dataset", str(fake_ds.root), "--edge-id", "edge-1", "--cams", "cam01", "--sightings-file", str(sp),
              "--skip-search", "--out", str(out)])
    n_cam01 = sum(1 for s in ss if s["camera"]["id"] == "cam01")
    assert m["detection"]["num_sightings"] == n_cam01            # 데모·다른 카메라 제외
    assert list(m["detection"]["per_camera"]) == ["cam01"]
    assert m["detection"]["appearance_recall"] == 1.0          # 다른 카메라 등장은 놓침으로 안 셈
    assert m["meta"]["cams"] == ["cam01"]


def test_old_sightings_merged_colors(fake_ds, tmp_path):
    # 옛 기록(어휘 변경 전)의 navy·brown 은 읽을 때 black 으로 → 어휘 밖(invalid)이 아니라 정답
    ss, _ = make_fake_sightings(fake_ds, seed=1, p_attr_err=0.0, p_unknown=0.0, p_fp=0.0)
    old = [dict(s, attributes=dict(s["attributes"], top_color="navy", bottom_color="brown"))
           if s["attributes"]["top_color"] == "black" and s["attributes"]["bottom_color"] == "black" else s for s in ss]
    assert old != ss
    sp = tmp_path / "s.json"
    sp.write_text(json.dumps(old))
    m = main(["--dataset", str(fake_ds.root), "--all-edges", "--sightings-file", str(sp), "--skip-search",
              "--out", str(tmp_path / "out")])
    for f in ("top_color", "bottom_color"):
        v = m["attributes"]["fields"][f]
        assert v["invalid"] == 0 and v["accuracy"] == 1.0
