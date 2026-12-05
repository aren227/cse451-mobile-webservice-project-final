"""에지 지표 (contracts §6 edge_metrics.jsonl) 요약 + 최대 실시간 피드 수.

    python -m eval.edge summary edge_metrics.jsonl [--detect-fps 5]
    python -m eval.edge maxfeeds run_1cam.jsonl run_2cam.jsonl run_4cam.jsonl run_8cam.jsonl [--out eval/out/feeds]

실시간 판정 (카메라별, contracts §6):
  - RTSP: 최신 프레임만 남겨서 과부하여도 lag 가 안 늘어남 → 평균 proc_fps ≥ fps_ratio × 설정 detect_fps
          그리고 크롭 큐(AI)가 안 밀림: crops_dropped == 0, queue_crops 시간 기울기(선형회귀) ≤ queue_slope_thr
          (VLM 은 크롭당 약 10초, 모든 카메라가 하나를 같이 써서 검출보다 AI 큐가 먼저 찬다)
  - 파일 모드: lag_sec 시간 기울기(선형회귀) ≤ slope_thr 그리고 마지막 lag ≤ lag_thr (lag 가 계속 늘지 않음)
  - 행이 min_rows(3) 미만이면 판정 불가(None) — 실시간으로 치지 않음
실행 = 모든 카메라 통과면 실시간. 최대 피드 수 = 판정된 실행 중, 처음 실패한 카메라 수 미만에서 통과한 최대 카메라 수.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from .common import parse_iso

SUM_KEYS = ["frames_read", "frames_detected", "crops_dropped", "tracks_started", "sightings_sent", "vlm_calls"]
# 판정 기준 기본값 (detect_fps 는 에지 설정 detector.detect_fps 와 맞출 것)
DEFAULT_RULE = {"detect_fps": 5.0, "fps_ratio": 0.9, "queue_slope_thr": 0.02, "slope_thr": 0.02, "lag_thr": 5.0,
                "min_rows": 3, "warmup_sec": 0.0}


def load_metrics(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows


def _slope(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx


def _r(x, nd=4):
    return round(x, nd) if x is not None else None


def judge_camera(c, rule):
    """카메라 하나 실시간 판정 → (True / False / None=판정 불가, 이유)."""
    if c["rows"] < rule["min_rows"]:
        return None, f"행 {c['rows']}개 < {rule['min_rows']} (판정 불가)"
    if c["mode"] == "rtsp":
        need = rule["fps_ratio"] * rule["detect_fps"]
        if (c["proc_fps_mean"] or 0) < need:
            return False, f"proc_fps {c['proc_fps_mean']} < {need:g}"
        if c["crops_dropped"] > 0:
            return False, f"버린 크롭 {c['crops_dropped']}개 (크롭 큐 가득)"
        if c["queue_slope"] is not None and c["queue_slope"] > rule["queue_slope_thr"]:
            return False, f"크롭 큐 기울기 {c['queue_slope']} > {rule['queue_slope_thr']} (VLM 이 못 따라감)"
        return True, "ok"
    if c["lag_slope"] is not None and c["lag_slope"] > rule["slope_thr"]:
        return False, f"lag 기울기 {c['lag_slope']} > {rule['slope_thr']}"
    if c["lag_last"] is not None and c["lag_last"] > rule["lag_thr"]:
        return False, f"마지막 lag {c['lag_last']} > {rule['lag_thr']}"
    return True, "ok"


def _combine(vals):
    """실행 판정: 하나라도 실패면 False, 판정 불가가 섞이면 None, 전부 통과면 True."""
    if not vals:
        return None
    if False in vals:
        return False
    return None if None in vals else True


def summarize_run(rows, ds=None, rule=None):
    rule = {**DEFAULT_RULE, **(rule or {})}
    by_cam = defaultdict(list)
    for r in rows:
        by_cam[r.get("cam", "?")].append(r)
    cams = {}
    tot = defaultdict(float)
    for cam, rs in sorted(by_cam.items()):
        rs.sort(key=lambda r: r.get("ts", ""))
        t0 = parse_iso(rs[0]["ts"]) if rs and rs[0].get("ts") else None
        xs, lags, queues, fps_ = [], [], [], []
        for r in rs:
            if r.get("ts") and t0 is not None:
                el = (parse_iso(r["ts"]) - t0).total_seconds()
                if el < rule["warmup_sec"]:
                    continue
                if r.get("lag_sec") is not None:
                    xs.append(el)
                    lags.append(float(r["lag_sec"]))
                    queues.append(float(r.get("queue_crops") or 0))
            if r.get("proc_fps") is not None:
                fps_.append(float(r["proc_fps"]))
        c = {k: int(sum(r.get(k, 0) or 0 for r in rs)) for k in SUM_KEYS}
        for k in SUM_KEYS:
            tot[k] += c[k]
        vlm_secs = [r["vlm_avg_sec"] for r in rs if r.get("vlm_avg_sec")]
        c.update({
            "rows": len(rs), "mode": rs[0].get("mode"), "edge_id": rs[0].get("edge_id"),
            "duration_sec": _r(xs[-1] - xs[0], 1) if len(xs) > 1 else None,
            "proc_fps_mean": _r(sum(fps_) / len(fps_), 2) if fps_ else None,
            "lag_mean": _r(sum(lags) / len(lags), 3) if lags else None,
            "lag_max": _r(max(lags), 3) if lags else None,
            "lag_last": _r(lags[-1], 3) if lags else None,
            "lag_slope": _r(_slope(xs, lags), 5),
            "queue_slope": _r(_slope(xs, queues), 5),  # 크롭 큐 길이 기울기 (개/초)
            "vlm_avg_sec": _r(sum(vlm_secs) / len(vlm_secs), 3) if vlm_secs else None,
            "queue_crops_max": max((r.get("queue_crops", 0) or 0 for r in rs), default=0),
            "vlm_per_processed": _r(c["vlm_calls"] / c["frames_detected"], 5) if c["frames_detected"] else None,
            "vlm_per_read": _r(c["vlm_calls"] / c["frames_read"], 5) if c["frames_read"] else None,
            "series": {"t": [round(x, 1) for x in xs], "lag": lags},
        })
        c["realtime"], c["reason"] = judge_camera(c, rule)
        cams[cam] = c
    out = {
        "num_cameras": len(cams),
        "cameras": cams,
        "totals": {k: int(v) for k, v in tot.items()},
        "vlm_per_processed": _r(tot["vlm_calls"] / tot["frames_detected"], 5) if tot["frames_detected"] else None,
        "vlm_per_read": _r(tot["vlm_calls"] / tot["frames_read"], 5) if tot["frames_read"] else None,
        "realtime": _combine([c["realtime"] for c in cams.values()]),
        "reason": next((f"{k}: {c['reason']}" for k, c in cams.items() if c["realtime"] is not True), "ok"),
        "max_lag_slope": max((c["lag_slope"] for c in cams.values() if c["lag_slope"] is not None), default=None),
        "min_proc_fps": min((c["proc_fps_mean"] for c in cams.values() if c["proc_fps_mean"] is not None), default=None),
        "params": rule,
    }
    if ds is not None and cams:
        # 파일 모드에서 영상 전체 프레임 대비 (카메라 수 × duration × fps)
        n_total = sum(ds.total_frames() for cam in cams if cam in ds.cameras)
        out["video_total_frames"] = n_total
        out["vlm_per_video_frames"] = _r(tot["vlm_calls"] / n_total, 5) if n_total else None
    return out


def max_realtime_feeds(runs, rule=None):
    """runs: [(label, rows)] → 실행별 요약 + 실시간 최대 카메라 수."""
    rule = {**DEFAULT_RULE, **(rule or {})}
    table = []
    for label, rows in runs:
        s = summarize_run(rows, None, rule)
        table.append({"run": label, "num_cameras": s["num_cameras"], "realtime": s["realtime"], "reason": s["reason"],
                      "max_lag_slope": s["max_lag_slope"], "min_proc_fps": s["min_proc_fps"],
                      "max_lag_last": max((c["lag_last"] for c in s["cameras"].values() if c["lag_last"] is not None), default=None),
                      "summary": s})
    table.sort(key=lambda r: r["num_cameras"])
    judged = [r for r in table if r["realtime"] is not None]  # 판정 불가 실행은 계산에서 뺌
    ok = [r["num_cameras"] for r in judged if r["realtime"]]
    # 단조성 가정: 처음 실패한 카메라 수 미만에서 통과한 최대값
    first_fail = min((r["num_cameras"] for r in judged if not r["realtime"]), default=None)
    safe = [n for n in ok if first_fail is None or n < first_fail]
    return {"runs": table, "max_realtime_feeds": max(safe) if safe else 0,
            "num_undetermined": len(table) - len(judged), "params": rule}


def add_rule_args(ap):
    """판정 기준 옵션 (run.py 에서도 사용)."""
    d = DEFAULT_RULE
    ap.add_argument("--detect-fps", type=float, default=d["detect_fps"], help="에지 설정 detect_fps (RTSP 판정 기준)")
    ap.add_argument("--fps-ratio", type=float, default=d["fps_ratio"], help="proc_fps ≥ 이 비율 × detect_fps 면 통과")
    ap.add_argument("--queue-slope-thr", type=float, default=d["queue_slope_thr"],
                    help="RTSP 크롭 큐 길이 기울기 상한 (개/s, 넘으면 VLM 이 못 따라감)")
    ap.add_argument("--slope-thr", type=float, default=d["slope_thr"], help="파일 모드 lag 기울기 상한 (s/s)")
    ap.add_argument("--lag-thr", type=float, default=d["lag_thr"], help="파일 모드 마지막 lag 상한 (초)")
    ap.add_argument("--min-rows", type=int, default=d["min_rows"], help="카메라별 최소 행 수 (미만이면 판정 불가)")
    ap.add_argument("--warmup", type=float, default=d["warmup_sec"], help="앞부분 제외 (초)")


def rule_from_args(a):
    return {"detect_fps": a.detect_fps, "fps_ratio": a.fps_ratio, "queue_slope_thr": a.queue_slope_thr,
            "slope_thr": a.slope_thr, "lag_thr": a.lag_thr, "min_rows": a.min_rows, "warmup_sec": a.warmup}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("summary")
    a1.add_argument("path")
    a2 = sub.add_parser("maxfeeds")
    a2.add_argument("paths", nargs="+")
    a2.add_argument("--out", default=None, help="차트·JSON 저장 폴더")
    for a in (a1, a2):
        add_rule_args(a)
    args = ap.parse_args()
    if args.cmd == "summary":
        s = summarize_run(load_metrics(args.path), None, rule_from_args(args))
        for cam, c in s["cameras"].items():
            print(f"{cam}: mode={c['mode']} proc_fps={c['proc_fps_mean']} crops_dropped={c['crops_dropped']} "
                  f"queue_slope={c['queue_slope']} lag_mean={c['lag_mean']} "
                  f"slope={c['lag_slope']} vlm/proc={c['vlm_per_processed']} realtime={c['realtime']} ({c['reason']})")
        print(f"total vlm/processed={s['vlm_per_processed']} vlm/read={s['vlm_per_read']} realtime={s['realtime']}")
    else:
        res = max_realtime_feeds([(Path(p).name, load_metrics(p)) for p in args.paths], rule_from_args(args))
        for r in res["runs"]:
            print(f"{r['run']}: cams={r['num_cameras']} realtime={r['realtime']} ({r['reason']}) "
                  f"min_proc_fps={r['min_proc_fps']} max_slope={r['max_lag_slope']}")
        print(f"max realtime feeds = {res['max_realtime_feeds']}")
        if args.out:
            from .report import chart_maxfeeds
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            chart_maxfeeds(res, out / "edge_maxfeeds.png")
            (out / "maxfeeds.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str))
            print(f"-> {out}")


if __name__ == "__main__":
    main()
