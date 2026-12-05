"""테스트·오프라인용 가짜 목격 기록 / 에지 지표 생성기.

GT 등장 구간마다 목격 1개(가끔 누락·중복), bbox 잡음, 속성 오류·unknown, 오검출(GT 없는 bbox)을 섞는다.
정답 pid 는 sightings 와 따로 truth 파일에 저장 (서버에는 pid 가 없으므로).

    python -m eval.fake_sightings --dataset dataset/FAKE --out eval/out/FAKE/fake_sightings.json
    python -m eval.fake_sightings --dataset dataset/FAKE --edge-runs eval/out/FAKE/edge   # 1/2/4/8대 가짜 edge_metrics
"""
import argparse
import importlib.util
import json
import random
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from .common import ATTR_FIELDS, COLOR_FIELDS, REPO, field_values, iou, iso_ms, load_vocab, save_json
from .dataset import Dataset


def _load_sentence():
    spec = importlib.util.spec_from_file_location("cse451_common_sentence", REPO / "common" / "sentence.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.build_sentence


def corrupt_attrs(attrs, rng, vocab, p_err, p_unknown):
    out = {}
    for f in ATTR_FIELDS:
        g = attrs.get(f)
        r = rng.random()
        if r < p_unknown:
            out[f] = "unknown"
        elif r < p_unknown + p_err and g is not None:
            key = "colors" if f in COLOR_FIELDS else f
            similar = [y if x == g else x for x, y, _ in vocab["similarity"].get(key, []) if g in (x, y)]
            if similar and rng.random() < 0.6:
                out[f] = rng.choice(similar)
            else:
                out[f] = rng.choice([v for v in field_values(vocab, f) if v != g])
        else:
            out[f] = g if g is not None else "unknown"
    return out


def describe_ko(attrs, vocab):
    parts = []
    for f in ("top_color", "top_type", "bottom_color", "bottom_type"):
        v = attrs.get(f)
        if v in (None, "unknown"):
            continue
        spec = vocab["fields"][f]
        parts.append(vocab["colors"][v]["ko"] if spec.get("palette") else spec["values"][v]["ko"])
    g = attrs.get("gender")
    return " ".join(parts) + (" " + vocab["fields"]["gender"]["values"][g]["ko"] if g not in (None, "unknown") else "")


def make_fake_sightings(ds, seed=0, p_miss=0.1, p_dup=0.2, p_attr_err=0.1, p_unknown=0.05, p_fp=0.08,
                        jitter=0.04, edge_id="edge-1", base_url="http://127.0.0.1:8000"):
    """→ (sightings, truth {id: pid|None})."""
    rng = random.Random(seed)
    vocab = load_vocab()
    build_sentence = _load_sentence()
    track_no = defaultdict(int)
    raw = []  # (sighting dict without id, truth pid)

    def mk(cam, f_best, f0, f1, bbox, attrs, truth):
        track_no[cam] += 1
        c = ds.cameras[cam]
        t_best = ds.time_of(f_best)
        items = [v for v in (attrs.get("bag"), attrs.get("carry")) if v in ("backpack", "handbag", "suitcase", "umbrella")]
        s = {
            "camera": {"id": cam, "name": c.get("name", cam), "x": c["x"], "y": c["y"]},
            "edge_id": edge_id, "track_id": f"{edge_id}:{cam}:{track_no[cam]}",
            "t_start": iso_ms(ds.time_of(f0)), "t_end": iso_ms(ds.time_of(f1)), "t_best": iso_ms(t_best),
            "frame_idx": f_best, "bbox": bbox, "attributes": attrs,
            "description_ko": describe_ko(attrs, vocab), "sentence_en": build_sentence(attrs, vocab),
            "yolo_items": items, "quality": round(rng.uniform(0.5, 0.95), 3),
            "created_at": iso_ms(t_best + timedelta(seconds=rng.uniform(2, 6))),
        }
        raw.append((s, truth))

    W, H = ds.resolution
    for a in ds.appearances():
        if rng.random() < p_miss:
            continue
        n = 1 + (rng.random() < p_dup) + (rng.random() < p_dup * 0.25)
        bounds = [round(a["f_in"] + (a["f_out"] - a["f_in"]) * k / n) for k in range(n + 1)]
        for k in range(n):
            f0, f1 = bounds[k], max(bounds[k], bounds[k + 1] - (1 if k < n - 1 else 0))
            best = None
            for f in range(f0, f1 + 1):
                for o in ds.gt[a["cam"]].get(f, []):
                    if o["pid"] == a["pid"]:
                        h = o["bbox"][3] - o["bbox"][1]
                        sc = o.get("vis", 1) * h
                        if best is None or sc > best[0]:
                            best = (sc, f, o["bbox"])
            if best is None:
                continue
            _, fb, (x1, y1, x2, y2) = best
            w, h = x2 - x1, y2 - y1
            jb = lambda v, s, hi: int(min(hi - 1, max(0, round(v + rng.uniform(-jitter, jitter) * s))))  # noqa: E731
            bbox = [jb(x1, w, W), jb(y1, h, H), jb(x2, w, W), jb(y2, h, H)]
            attrs = corrupt_attrs(ds.attrs(a["pid"]), rng, vocab, p_attr_err, p_unknown)
            mk(a["cam"], fb, f0, f1, bbox, attrs, a["pid"])

    # 오검출: GT 와 겹치지 않는 bbox
    n_fp = int(round(p_fp * len(raw)))
    cams = list(ds.cameras)
    tries = 0
    while n_fp > 0 and tries < 1000:
        tries += 1
        cam = rng.choice(cams)
        f = rng.randrange(ds.total_frames())
        h = rng.randint(60, max(61, H // 3))
        w = int(h * 0.4)
        x1, y1 = rng.randint(0, W - w - 1), rng.randint(0, H - h - 1)
        bbox = [x1, y1, x1 + w, y1 + h]
        if any(iou(bbox, o["bbox"]) > 0.05 for o in ds.gt[cam].get(f, [])):
            continue
        rnd = {fl: rng.choice(field_values(vocab, fl)) for fl in ATTR_FIELDS}
        mk(cam, f, max(0, f - 10), min(ds.total_frames() - 1, f + 10), bbox, rnd, None)
        n_fp -= 1

    raw.sort(key=lambda x: (x[0]["t_best"], x[0]["camera"]["id"]))
    sightings, truth = [], {}
    for i, (s, pid) in enumerate(raw, 1):
        s = {"id": i, **s,
             "image_url": f"{base_url}/api/sightings/{i}/image/",  # §5.2 인증 필요한 뷰
             "frame_image_url": f"{base_url}/api/sightings/{i}/frame/"}
        sightings.append(s)
        truth[i] = pid
    return sightings, truth


def make_fake_edge_metrics(n_cams, duration_sec=180, interval=10, capacity_fps=25.0, fps=15, detect_fps=5.0,
                           start="2026-12-05T15:00:00+09:00", seed=0, mode="rtsp", edge_id="edge-fake"):
    """검출기가 초당 capacity_fps 장을 n 대가 나눠 처리하는 단순 모델 (카메라당 최대 detect_fps).
    RTSP: 밀리면 최신 프레임만 남기므로 lag 는 그대로이고 proc_fps 가 detect_fps 아래로 떨어짐.
    file(역압): 읽기가 같이 느려져 lag 가 계속 늘어남. 크롭 큐는 늘 비어 있음(queue_crops 0)."""
    from .common import parse_iso
    rng = random.Random(seed + n_cams)
    t0 = parse_iso(start)
    per_cam = min(detect_fps, capacity_fps / n_cams)
    short = 1 - per_cam / detect_fps  # 모자란 비율 (0 = 여유 있음)
    rows = []
    for k in range(1, int(duration_sec // interval) + 1):
        el = k * interval
        for i in range(n_cams):
            proc = per_cam * rng.uniform(0.97, 1.0)
            lag = 0.2 + rng.uniform(-0.05, 0.1) + (short * el if mode == "file" else 0.0)
            read = fps * interval if mode == "rtsp" else int(fps * interval * (1 - short))
            vlm = rng.choice([0, 1, 1, 2, 2, 3])
            rows.append({"ts": iso_ms(t0 + timedelta(seconds=el)), "edge_id": edge_id, "cam": f"cam{i + 1:02d}",
                         "mode": mode, "frames_read": read, "frames_detected": int(proc * interval),
                         "in_fps": round(read / interval, 2), "proc_fps": round(proc, 2), "lag_sec": round(lag, 3),
                         "tracks_started": vlm + rng.randint(0, 1), "sightings_sent": vlm, "vlm_calls": vlm,
                         "vlm_avg_sec": round(rng.uniform(1.5, 2.5), 2), "queue_crops": 0, "crops_dropped": 0})
    return rows


def write_jsonl(rows, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--out", default=None, help="sightings JSON 경로 (truth 는 <out>.truth.json)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--p-miss", type=float, default=0.1)
    ap.add_argument("--p-dup", type=float, default=0.2)
    ap.add_argument("--p-attr-err", type=float, default=0.1)
    ap.add_argument("--p-unknown", type=float, default=0.05)
    ap.add_argument("--p-fp", type=float, default=0.08)
    ap.add_argument("--edge-runs", default=None, help="가짜 edge_metrics 1/2/4/8대 실행 파일을 쓸 폴더")
    a = ap.parse_args()
    ds = Dataset(a.dataset)
    if a.out:
        s, truth = make_fake_sightings(ds, a.seed, a.p_miss, a.p_dup, a.p_attr_err, a.p_unknown, a.p_fp)
        save_json(s, a.out)
        save_json({str(k): v for k, v in truth.items()}, str(a.out).replace(".json", "") + ".truth.json")
        print(f"{len(s)} fake sightings ({sum(v is None for v in truth.values())} false positives) -> {a.out}")
    if a.edge_runs:
        for n in (1, 2, 4, 8):
            p = Path(a.edge_runs) / f"edge_metrics_{n}cam.jsonl"
            write_jsonl(make_fake_edge_metrics(n, seed=a.seed), p)
            print(f"fake edge metrics ({n} cams) -> {p}")


if __name__ == "__main__":
    main()
