#!/usr/bin/env python3
"""GT bbox 오버레이 영상 + 컨택트 시트 + 형식 검사 (Unity GT 눈 검증용).

    python tools/overlay_gt.py --dataset dataset/S1 --cam cam01
    python tools/overlay_gt.py --dataset dataset/S1 --all --sheet --scale 0.5
    python tools/overlay_gt.py --dataset dataset/S1 --cam cam03 --sightings eval/out/S1/sightings.json
    python tools/overlay_gt.py --dataset dataset/S1 --all --check-only

- 굵은 실선: tracks.json 등장 구간 안 (vis ≥ 0.3), 얇은 선: 기록은 됐지만 등장 구간 밖
- 라벨: "P01 0.92" (+ " T" = trunc)
- --sightings: 목격 기록 bbox(노란 점선)를 frame_idx 전후 --hold 초 동안 표시
"""
import argparse
import colorsys
import hashlib
import json
import sys
from datetime import timedelta
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from videoio import FFmpegWriter, parse_iso  # noqa: E402


def pid_color(pid):
    h = int(hashlib.md5(pid.encode()).hexdigest()[:4], 16) / 0xFFFF
    r, g, b = colorsys.hsv_to_rgb(h, 0.85, 1.0)
    return int(b * 255), int(g * 255), int(r * 255)


def put_label(img, text, org, color, scale=0.5):
    (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x, y = org
    y = max(th + 4, y)
    cv2.rectangle(img, (x, y - th - 4), (x + tw + 4, y + 2), (0, 0, 0), -1)
    cv2.putText(img, text, (x + 2, y - 2), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def dashed_rect(img, p1, p2, color, thick=2, dash=8):
    x1, y1 = p1
    x2, y2 = p2
    for (ax, ay, bx, by) in [(x1, y1, x2, y1), (x2, y1, x2, y2), (x2, y2, x1, y2), (x1, y2, x1, y1)]:
        n = max(1, int(np.hypot(bx - ax, by - ay) // dash))
        for i in range(0, n, 2):
            s, e = i / n, min(1.0, (i + 1) / n)
            cv2.line(img, (int(ax + (bx - ax) * s), int(ay + (by - ay) * s)),
                     (int(ax + (bx - ax) * e), int(ay + (by - ay) * e)), color, thick)


def load_gt(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def check_gt(rows, manifest, cam, n_video_frames):
    """형식 검사 → 문제 목록 (문자열)."""
    issues = []
    fps = manifest["fps"]
    W, H = manifest["resolution"]
    start = parse_iso(manifest["start_time"])
    pids = {p["pid"] for p in manifest.get("persons", [])}
    if n_video_frames is not None and n_video_frames != len(rows):
        issues.append(f"{cam}: video frames {n_video_frames} != gt lines {len(rows)}")
    exp_frames = int(round(manifest["duration_sec"] * fps))
    if len(rows) != exp_frames:
        issues.append(f"{cam}: gt lines {len(rows)} != duration*fps {exp_frames}")
    bad_t = bad_f = bad_box = small = unknown_pid = bad_vis = 0
    for i, r in enumerate(rows):
        if r.get("f") != i:
            bad_f += 1
        try:
            dt = abs((parse_iso(r["t"]) - (start + timedelta(seconds=r["f"] / fps))).total_seconds())
            if dt > 0.0015:
                bad_t += 1
        except Exception:
            bad_t += 1
        for o in r.get("objs", []):
            x1, y1, x2, y2 = o["bbox"]
            if not (0 <= x1 < x2 <= W and 0 <= y1 < y2 <= H) or any(not isinstance(v, int) for v in o["bbox"]):
                bad_box += 1
            if y2 - y1 < 40:
                small += 1
            if o["pid"] not in pids:
                unknown_pid += 1
            if not (0 < o.get("vis", 0) <= 1):
                bad_vis += 1
    for name, n in [("f not sequential", bad_f), ("t != start+f/fps", bad_t), ("bbox out of frame/non-int", bad_box),
                    ("bbox height < 40", small), ("pid not in manifest", unknown_pid), ("vis not in (0,1]", bad_vis)]:
        if n:
            issues.append(f"{cam}: {name}: {n}")
    return issues


def count_frames(path):
    cap = cv2.VideoCapture(str(path))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    return n


def appearance_lookup(tracks, cam):
    """(pid) → [(f_in, f_out)] for this cam."""
    out = {}
    for pid, p in (tracks or {}).get("persons", {}).items():
        for a in p.get("appearances", []):
            if a["cam"] == cam:
                out.setdefault(pid, []).append((a["f_in"], a["f_out"]))
    return out


def load_sightings(path, cam, start, fps):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("results") or data.get("sightings") or []
    out = []
    for s in data:
        cid = s["camera"]["id"] if isinstance(s.get("camera"), dict) else s.get("camera_id") or s.get("camera")
        if cid != cam:
            continue
        f = s.get("frame_idx")
        if f is None and s.get("t_best"):
            f = int(round((parse_iso(s["t_best"]) - start).total_seconds() * fps))
        if f is not None:
            out.append((f, s))
    return out


def draw_frame(img, row, apps, sightings, hold_frames, fps, start):
    f = row["f"]
    for o in row.get("objs", []):
        x1, y1, x2, y2 = o["bbox"]
        col = pid_color(o["pid"])
        inside = any(a <= f <= b for a, b in apps.get(o["pid"], []))
        cv2.rectangle(img, (x1, y1), (x2, y2), col, 3 if inside else 1)
        lab = f"{o['pid']} {o.get('vis', 0):.2f}" + (" T" if o.get("trunc") else "")
        put_label(img, lab, (x1, y1 - 2), col)
    for sf, s in sightings:
        if abs(sf - f) <= hold_frames:
            x1, y1, x2, y2 = [int(v) for v in s["bbox"]]
            dashed_rect(img, (x1, y1), (x2, y2), (0, 255, 255), 2)
            put_label(img, f"S{s.get('id', '?')} f{sf}", (x1, y2 + 16), (0, 255, 255))
    h = img.shape[0]
    put_label(img, f"f={f}  {row.get('t', '')}", (8, h - 8), (255, 255, 255), 0.6)


def process_camera(ds, manifest, tracks, cam, args):
    cinfo = next(c for c in manifest["cameras"] if c["id"] == cam)
    video = ds / cinfo["video"]
    rows = load_gt(ds / "gt" / f"{cam}.jsonl")
    nvf = count_frames(video) if video.exists() else None
    issues = check_gt(rows, manifest, cam, nvf)
    n_obj = sum(len(r["objs"]) for r in rows)
    n_nonempty = sum(1 for r in rows if r["objs"])
    print(f"[{cam}] gt lines={len(rows)} video frames={nvf} objs={n_obj} non-empty frames={n_nonempty}")
    for i in issues:
        print("  WARN", i)
    if args.check_only or nvf is None:
        return issues

    fps = manifest["fps"]
    start = parse_iso(manifest["start_time"])
    apps = appearance_lookup(tracks, cam)
    sightings = load_sightings(args.sightings, cam, start, fps) if args.sightings else []
    hold = int(round(args.hold * fps))
    outdir = Path(args.out_dir) if args.out_dir else ds / "overlay"
    outdir.mkdir(parents=True, exist_ok=True)
    by_f = {r["f"]: r for r in rows}

    W, H = manifest["resolution"]
    ow, oh = int(W * args.scale) // 2 * 2, int(H * args.scale) // 2 * 2
    writer = None if args.no_video else FFmpegWriter(outdir / f"{cam}_overlay.mp4", ow, oh, fps)
    # 컨택트 시트용 프레임: 인물이 있는 프레임 중 고르게
    sheet_frames = set()
    if args.sheet:
        cand = [r["f"] for r in rows if r["objs"]] or [r["f"] for r in rows]
        idx = np.linspace(0, len(cand) - 1, min(args.sheet_n, len(cand))).round().astype(int)
        sheet_frames = {cand[i] for i in idx}
    thumbs = []
    cap = cv2.VideoCapture(str(video))
    f = 0
    while True:
        ok, img = cap.read()
        if not ok:
            break
        need_video = writer is not None
        if need_video or f in sheet_frames:
            row = by_f.get(f, {"f": f, "objs": []})
            draw_frame(img, row, apps, sightings, hold, fps, start)
            if need_video:
                writer.write(cv2.resize(img, (ow, oh)) if (ow, oh) != (W, H) else img)
            if f in sheet_frames:
                tw = 480
                thumbs.append(cv2.resize(img, (tw, int(H * tw / W))))
        f += 1
    cap.release()
    if writer:
        writer.close()
        print(f"  -> {outdir / f'{cam}_overlay.mp4'}")
    if thumbs:
        cols = 4
        th, tw = thumbs[0].shape[:2]
        rows_n = (len(thumbs) + cols - 1) // cols
        sheet = np.zeros((rows_n * th + 40, cols * tw, 3), np.uint8)
        cv2.putText(sheet, f"{manifest.get('scenario_id', '')} {cam} GT overlay", (10, 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
        for i, t in enumerate(thumbs):
            r, c = divmod(i, cols)
            sheet[40 + r * th:40 + (r + 1) * th, c * tw:(c + 1) * tw] = t
        sp = outdir / f"{cam}_sheet.png"
        cv2.imwrite(str(sp), sheet)
        print(f"  -> {sp}")
    return issues


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--cam", action="append", help="여러 번 지정 가능")
    ap.add_argument("--all", action="store_true", help="매니페스트의 모든 카메라")
    ap.add_argument("--out-dir", default=None, help="기본: <dataset>/overlay/")
    ap.add_argument("--sheet", action="store_true", help="컨택트 시트 PNG도 저장")
    ap.add_argument("--sheet-n", type=int, default=12)
    ap.add_argument("--no-video", action="store_true", help="오버레이 mp4 생략 (시트만)")
    ap.add_argument("--scale", type=float, default=1.0, help="출력 영상 축소 비율")
    ap.add_argument("--sightings", default=None, help="eval export JSON (목격 bbox 함께 표시)")
    ap.add_argument("--hold", type=float, default=0.5, help="목격 bbox 표시 시간 (± 초)")
    ap.add_argument("--check-only", action="store_true", help="형식 검사만")
    args = ap.parse_args()

    ds = Path(args.dataset)
    manifest = json.load(open(ds / "manifest.json", encoding="utf-8"))
    tp = ds / "tracks.json"
    tracks = json.load(open(tp, encoding="utf-8")) if tp.exists() else None
    cams = [c["id"] for c in manifest["cameras"]] if args.all or not args.cam else args.cam
    issues = []
    for cam in cams:
        issues += process_camera(ds, manifest, tracks, cam, args)
    print(f"done: {len(cams)} camera(s), {len(issues)} issue(s)")
    sys.exit(1 if issues else 0)


if __name__ == "__main__":
    main()
