"""테스트 공용 픽스처: 손으로 만든 작은 데이터셋 + make_fake_dataset(--no-video) 데이터셋."""
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
START = "2026-12-05T14:00:00+09:00"
FPS = 10

ATTRS = {
    "P01": {"gender": "male", "age_group": "senior", "top_type": "padding", "top_color": "gray", "bottom_type": "pants",
            "bottom_color": "black", "hat": "none", "bag": "none", "carry": "cane"},
    "P02": {"gender": "female", "age_group": "young", "top_type": "hoodie", "top_color": "pink", "bottom_type": "jeans",
            "bottom_color": "blue", "hat": "none", "bag": "backpack", "carry": "none"},
    "P03": {"gender": "male", "age_group": "senior", "top_type": "padding", "top_color": "gray", "bottom_type": "pants",
            "bottom_color": "black", "hat": "none", "bag": "none", "carry": None},
}


def _t(f):
    return (datetime.fromisoformat(START) + timedelta(seconds=f / FPS)).isoformat(timespec="milliseconds")


def write_dataset(root, gt, appearances, n_frames=120, skip_frames=()):
    """gt: {cam: {f: [obj]}} / appearances: {pid: [(cam, f_in, f_out)]}"""
    root = Path(root)
    (root / "gt").mkdir(parents=True, exist_ok=True)
    cams = [{"id": "cam01", "name": "A", "x": -10.0, "y": 0.0, "height_m": 3.5, "yaw_deg": 0, "pitch_deg": 25,
             "fov_deg": 60, "video": "cam01.mp4"},
            {"id": "cam02", "name": "B", "x": 20.0, "y": 5.0, "height_m": 3.5, "yaw_deg": 180, "pitch_deg": 25,
             "fov_deg": 60, "video": "cam02.mp4"}]
    manifest = {"scenario_id": "T", "seed": 1, "start_time": START, "duration_sec": n_frames / FPS, "fps": FPS,
                "resolution": [640, 360], "cameras": cams, "places": [],
                "persons": [{"pid": p, "role": "target" if p == "P01" else "normal", "attributes": a} for p, a in ATTRS.items()],
                "target": "P01", "map": {"image": "map.png", "origin_x": 0, "origin_y": 0, "px_per_m": 1,
                                         "width_px": 10, "height_px": 10}}
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
    for c in cams:
        with open(root / "gt" / f"{c['id']}.jsonl", "w") as f:
            for fr in range(n_frames):
                if fr in skip_frames:
                    continue
                f.write(json.dumps({"f": fr, "t": _t(fr), "objs": gt.get(c["id"], {}).get(fr, [])}) + "\n")
    tracks = {"fps": FPS, "persons": {p: {"trajectory": [], "appearances": [
        {"cam": cam, "f_in": a, "f_out": b, "t_in": _t(a), "t_out": _t(b)} for cam, a, b in appearances.get(p, [])]}
        for p in ATTRS}}
    (root / "tracks.json").write_text(json.dumps(tracks))
    return root


def obj(pid, bbox, vis=1.0):
    return {"pid": pid, "bbox": bbox, "vis": vis, "trunc": False}


@pytest.fixture
def small_ds(tmp_path):
    """cam01: P01 프레임 0~20 (100,100,140,200), P02 10~30 (300,100,340,200) / cam02: P01 40~60 (50,50,90,150).
    프레임 25 줄은 GT 파일에서 빠져 있음 (±2 대체 테스트용)."""
    from eval.dataset import Dataset
    gt = {"cam01": {}, "cam02": {}}
    for f in range(0, 21):
        gt["cam01"].setdefault(f, []).append(obj("P01", [100, 100, 140, 200]))
    for f in range(10, 31):
        gt["cam01"].setdefault(f, []).append(obj("P02", [300, 100, 340, 200]))
    for f in range(40, 61):
        gt["cam02"].setdefault(f, []).append(obj("P01", [50, 50, 90, 150]))
    apps = {"P01": [("cam01", 0, 20), ("cam02", 40, 60)], "P02": [("cam01", 10, 30)]}
    root = write_dataset(tmp_path / "T", gt, apps, skip_frames={25})
    return Dataset(root)


def sighting(sid, cam, frame, bbox, attrs=None, t_best=None, track=None):
    return {"id": sid, "camera": {"id": cam, "name": cam, "x": 0.0, "y": 0.0}, "edge_id": "edge-1",
            "track_id": track or f"edge-1:{cam}:{sid}", "t_start": _t(frame or 0), "t_end": _t(frame or 0),
            "t_best": t_best or _t(frame or 0), "frame_idx": frame, "bbox": bbox, "attributes": attrs or {}}


@pytest.fixture(scope="session")
def fake_ds(tmp_path_factory):
    """tools/make_fake_dataset.py --no-video 로 만든 데이터셋 (영상 없이 GT만)."""
    from eval.dataset import Dataset
    out = tmp_path_factory.mktemp("fake") / "FAKE"
    subprocess.run([sys.executable, str(REPO / "tools" / "make_fake_dataset.py"), "--out", str(out), "--no-video",
                    "--duration", "40"], check=True, capture_output=True)
    return Dataset(out)
