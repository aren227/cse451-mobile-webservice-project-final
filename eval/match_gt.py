"""목격 기록 ↔ GT 연결.

같은 카메라·frame_idx 의 GT 객체 중 IoU 최대 인물, IoU ≥ 0.5 면 그 pid.
frame_idx 줄이 GT에 없으면 ±frame_tol 안에서 가장 가까운 프레임을 쓴다.
frame_idx 가 없으면 t_best 로 프레임을 계산한다 (파일 모드: start_time + f/fps).
"""
from datetime import timedelta

from .common import iou, parse_iso, sighting_cam


def sighting_frame(s, ds):
    f = s.get("frame_idx")
    if f is not None:
        return int(f), "frame_idx"
    t = parse_iso(s.get("t_best"))
    if t is not None:
        return ds.frame_of(t), "t_best"
    return None, None


def _best_in_frame(objs, bbox):
    best_pid, best_iou = None, 0.0
    for o in objs:
        v = iou(bbox, o["bbox"])
        if v > best_iou:
            best_pid, best_iou = o["pid"], v
    return best_pid, best_iou


def match_sighting(s, ds, iou_thr=0.5, frame_tol=2, neighbors_on_miss=False):
    cam = sighting_cam(s)
    frame, src = sighting_frame(s, ds)
    res = {"id": s.get("id"), "cam": cam, "frame": frame, "frame_src": src, "pid": None, "iou": 0.0,
           "gt_frame": None, "reason": None}
    if cam not in ds.gt:
        res["reason"] = "unknown_camera"
        return res
    if frame is None or not s.get("bbox"):
        res["reason"] = "no_frame_or_bbox"
        return res
    rows = ds.gt[cam]
    bbox = [float(v) for v in s["bbox"]]
    # 후보 프레임 그룹: 정확한 프레임 → 거리 1 → 거리 2 …
    groups = []
    if frame in rows:
        groups.append([frame])
    if frame not in rows or neighbors_on_miss:
        for d in range(1, frame_tol + 1):
            g = [f for f in (frame - d, frame + d) if f in rows]
            if g:
                groups.append(g)
    if not groups:
        res["reason"] = "no_gt_frame"
        return res
    best = (None, 0.0, None)
    for g in groups:
        for f in g:
            pid, v = _best_in_frame(rows[f], bbox)
            if v > best[1]:
                best = (pid, v, f)
        if best[1] >= iou_thr:
            break
        if not neighbors_on_miss:
            break  # 가장 가까운 프레임 그룹 하나만 본다
    res["iou"] = round(best[1], 4)
    res["gt_frame"] = best[2] if best[2] is not None else groups[0][0]
    if best[1] >= iou_thr:
        res["pid"] = best[0]
    else:
        res["reason"] = "low_iou"
    return res


def match_all(sightings, ds, iou_thr=0.5, frame_tol=2, neighbors_on_miss=False):
    return [match_sighting(s, ds, iou_thr, frame_tol, neighbors_on_miss) for s in sightings]


def select_sightings(sightings, ds, time_filter=True, margin_sec=5.0, edge_id=None):
    """데이터셋 카메라·시나리오 시간 범위·edge_id 로 거른다. (남은 것, 버린 수)."""
    t0 = ds.start - timedelta(seconds=margin_sec)
    t1 = ds.start + timedelta(seconds=ds.duration + margin_sec)
    keep = []
    for s in sightings:
        if sighting_cam(s) not in ds.cameras:
            continue
        if edge_id and s.get("edge_id") != edge_id:
            continue
        if time_filter:
            t = parse_iso(s.get("t_best"))
            if t is None or not (t0 <= t <= t1):
                continue
        keep.append(s)
    return keep, len(sightings) - len(keep)
