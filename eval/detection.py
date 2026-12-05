"""등장 검출 지표: 등장 검출률, 등장당 목격 수(중복률), 비매칭 비율."""
from collections import Counter, defaultdict


def assign_appearances(matches, appearances, fps, tol_sec=1.0):
    """매칭된 목격 → 같은 pid·카메라의 등장 구간 (frame 이 구간 안, 없으면 tol 이내 가장 가까운 구간)."""
    by_key = defaultdict(list)
    for a in appearances:
        by_key[(a["pid"], a["cam"])].append(a)
    tol = tol_sec * fps
    for m in matches:
        m["app_idx"] = None
        if m.get("pid") is None or m.get("frame") is None:
            continue
        best, bd = None, None
        for a in by_key.get((m["pid"], m["cam"]), []):
            f = m["frame"]
            d = 0 if a["f_in"] <= f <= a["f_out"] else min(abs(f - a["f_in"]), abs(f - a["f_out"]))
            if d <= tol and (bd is None or d < bd):
                best, bd = a, d
        if best is not None:
            m["app_idx"] = best["idx"]
    return matches


def _rate(a, b):
    return round(a / b, 4) if b else None


def detection_metrics(ds, matches, tol_sec=1.0):
    apps = ds.appearances()
    assign_appearances(matches, apps, ds.fps, tol_sec)
    per_app = Counter(m["app_idx"] for m in matches if m.get("app_idx") is not None)
    n_s = len(matches)
    n_matched = sum(1 for m in matches if m.get("pid"))
    n_outside = sum(1 for m in matches if m.get("pid") and m.get("app_idx") is None)
    detected = [a for a in apps if per_app.get(a["idx"])]
    n_assigned = sum(per_app.values())

    def group(key_fn, rows_apps, rows_matches):
        out = {}
        keys = sorted({key_fn(a) for a in rows_apps} | {k for k in (key_fn(m) for m in rows_matches) if k})
        for k in keys:
            ka = [a for a in rows_apps if key_fn(a) == k]
            kd = [a for a in ka if per_app.get(a["idx"])]
            km = [m for m in rows_matches if key_fn(m) == k]
            assigned = sum(per_app.get(a["idx"], 0) for a in ka)
            out[k] = {
                "appearances": len(ka), "detected": len(kd), "recall": _rate(len(kd), len(ka)),
                "sightings": len(km), "matched": sum(1 for m in km if m.get("pid")),
                "unmatched": sum(1 for m in km if not m.get("pid")),
                "dup_per_detected": _rate(assigned, len(kd)),
            }
        return out

    hist = Counter(per_app.get(a["idx"], 0) for a in apps)
    res = {
        "num_appearances": len(apps),
        "num_detected": len(detected),
        "appearance_recall": _rate(len(detected), len(apps)),
        "num_sightings": n_s,
        "num_matched": n_matched,
        "num_unmatched": n_s - n_matched,
        "unmatched_rate": _rate(n_s - n_matched, n_s),
        "num_matched_outside_appearance": n_outside,
        "dup_per_detected_appearance": _rate(n_assigned, len(detected)),
        "extra_per_detected_appearance": _rate(n_assigned - len(detected), len(detected)),
        "sightings_per_appearance_hist": {str(k): v for k, v in sorted(hist.items())},
        "unmatched_reasons": dict(Counter(m.get("reason") or "?" for m in matches if not m.get("pid"))),
        "per_camera": group(lambda r: r.get("cam"), apps, matches),
        "per_person": group(lambda r: r.get("pid"), apps, [m for m in matches if m.get("pid")]),
    }
    if ds.target:
        res["target"] = res["per_person"].get(ds.target)
    res["missed_appearances"] = [
        {k: a[k] for k in ("pid", "cam", "f_in", "f_out")} for a in apps if not per_app.get(a["idx"])]
    return res
