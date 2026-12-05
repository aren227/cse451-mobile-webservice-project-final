"""평가 진입점.

    python -m eval.run --dataset dataset/S1 --edge-id edge-eval-S1 [--cams cam01] [--edge-metrics path ...] [--skip-search]
    python -m eval.run --dataset dataset/FAKE --all-edges --sightings-file eval/out/FAKE/fake_sightings.json --skip-search   # 오프라인

--edge-id(평가용 에지 실행) 또는 --all-edges 중 하나는 꼭 줘야 함 (데모 기록 demo-5578 등이 섞이지 않게).

토큰: SEARCHER_TOKEN, 또는 SEARCHER_USERNAME / SEARCHER_PASSWORD (기본 아이디 searcher1, 비밀번호는 없으면 DEMO_PASSWORD) 로 POST /api-token-auth/.
출력: eval/out/<dataset 이름>/report.md, metrics.json, matches.json, charts/*.png
"""
import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

from .api import ApiClient, ApiError
from .attributes import attribute_metrics
from .common import REPO, iso_ms, save_json
from .dataset import Dataset
from .detection import detection_metrics
from .edge import add_rule_args, load_metrics, max_realtime_feeds, rule_from_args, summarize_run
from .export import export_sightings
from .match_gt import match_all, match_sighting, select_sightings
from .report import now_str, write_report
from .search import search_metrics


def load_sightings_file(path):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("results") or data.get("sightings") or []
    return data


def make_pid_of(ds, matches, iou_thr, frame_tol):
    """목격 → pid (평가 세트에 없던 목격은 그 자리에서 GT 매칭)."""
    cache = {m["id"]: m.get("pid") for m in matches}

    def pid_of(s):
        sid = s.get("id")
        if sid not in cache:
            cache[sid] = match_sighting(s, ds, iou_thr, frame_tol).get("pid")
        return cache[sid]
    return pid_of


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="python -m eval.run", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True)
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--edge-id", help="이 edge_id 목격만 평가 (예: edge-eval-S1)")
    who.add_argument("--all-edges", action="store_true", help="edge_id 상관없이 전부 (데모 기록이 없다고 확신할 때만)")
    ap.add_argument("--cams", default=None, help="이 카메라만 평가 (쉼표 구분, 예: cam01). 다른 카메라 등장은 놓침으로 안 셈")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--sightings-file", default=None, help="서버 대신 이 JSON 사용 (오프라인)")
    ap.add_argument("--edge-metrics", nargs="+", default=None,
                    help="edge_metrics.jsonl (여러 개 = 카메라 수가 다른 실행 → 최대 피드 수 분석)")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--mock-search", action="store_true", help="가짜 API 로 검색 지표 경로만 검증 (실제 성능 아님)")
    ap.add_argument("--out", default=None, help="기본 eval/out/<dataset 이름>")
    ap.add_argument("--iou", type=float, default=0.5)
    ap.add_argument("--frame-tol", type=int, default=2)
    ap.add_argument("--appear-tol", type=float, default=1.0, help="등장 구간 밖 허용 (초)")
    ap.add_argument("--no-time-filter", action="store_true", help="시나리오 시간 범위 필터 끄기")
    ap.add_argument("--persons", default=None, help="검색할 인물 (쉼표 구분, 기본 전체)")
    ap.add_argument("--radius", type=float, default=1000.0)
    ap.add_argument("--search-timeout", type=float, default=20.0, help="에지가 검색어 임베딩을 보낼 때까지 기다릴 시간(초)")
    ap.add_argument("--poll", type=float, default=0.5)
    ap.add_argument("--keep-cases", action="store_true", help="평가용 수색을 닫지 않음")
    add_rule_args(ap)  # 에지 실시간 판정 기준 (--detect-fps 등, eval/edge.py)
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        ds = Dataset(args.dataset)
        if args.cams:
            ds.restrict_cameras(args.cams.split(","))
    except ValueError as e:
        sys.exit(f"[eval] {e}")
    out = Path(args.out) if args.out else REPO / "eval" / "out" / ds.name
    out.mkdir(parents=True, exist_ok=True)
    warnings = []
    client = None
    print(f"[eval] dataset={ds.root} cams={len(ds.cameras)} persons={len(ds.persons)} -> {out}")

    # 1) 목격 기록
    time_filter = not args.no_time_filter
    if args.sightings_file:
        raw = load_sightings_file(args.sightings_file)
        source = f"파일 `{args.sightings_file}`"
    else:
        client = ApiClient(args.server)
        t_from = iso_ms(ds.start - timedelta(seconds=5)) if time_filter else None
        t_to = iso_ms(ds.start + timedelta(seconds=ds.duration + 5)) if time_filter else None
        try:
            raw = export_sightings(client, None, t_from, t_to, edge_id=args.edge_id)
        except ApiError as e:
            sys.exit(f"[eval] export failed: {e}")
        save_json(raw, out / "sightings.json")
        source = f"서버 `{args.server}` GET /api/sightings/"
    sightings, n_out = select_sightings(raw, ds, time_filter, edge_id=args.edge_id)
    print(f"[eval] sightings raw={len(raw)} used={len(sightings)} filtered_out={n_out}")
    if raw and not sightings:
        warnings.append("모든 목격이 카메라/시간 범위 밖 — RTSP 모드 기록이면 --no-time-filter 를 고려 (단, GT 정렬은 파일 모드 기준)")

    # 2) GT 매칭 + 검출 + 속성
    matches = match_all(sightings, ds, args.iou, args.frame_tol)
    det = detection_metrics(ds, matches, args.appear_tol)
    attr = attribute_metrics(ds, sightings, matches)
    print(f"[eval] appearance recall={det['appearance_recall']} dup={det['dup_per_detected_appearance']} "
          f"unmatched={det['unmatched_rate']} attr macro acc={attr['macro_accuracy']}")
    metrics = {"detection": det, "attributes": attr}

    # 3) 검색
    if not args.skip_search:
        pids = args.persons.split(",") if args.persons else None
        pid_of = make_pid_of(ds, matches, args.iou, args.frame_tol)
        if args.mock_search:
            from .mock_api import MockSearchServer
            api = MockSearchServer(sightings, {m["id"]: m.get("pid") for m in matches}, seed=0)
            se = search_metrics(api, ds, pid_of, matches, pids, args.radius, args.search_timeout, 0.0,
                                keep_cases=args.keep_cases, sleep=lambda s: None)
            se["mock"] = True
        else:
            client = client or ApiClient(args.server)
            se = search_metrics(client, ds, pid_of, matches, pids, args.radius, args.search_timeout, args.poll,
                                keep_cases=args.keep_cases)
        metrics["search"] = se
        s = se["summary"]["final"]
        print(f"[eval] search n={s.get('n')} top1={s.get('top1')} top5={s.get('top5')}")

    # 4) 에지 지표
    if args.edge_metrics:
        runs, all_fake = [], True
        for p in args.edge_metrics:
            rows = load_metrics(p)
            all_fake &= bool(rows) and all(r.get("edge_id") == "edge-fake" for r in rows)
            label = Path(p).name
            runs.append({"label": label, "slug": Path(p).stem.replace(".", "_"),
                         "summary": summarize_run(rows, ds, rule_from_args(args)), "rows": rows})
        ed = {"runs": [{k: v for k, v in r.items() if k != "rows"} for r in runs], "mock": all_fake}
        if len(runs) >= 2:
            ed["maxfeeds"] = max_realtime_feeds([(r["label"], r["rows"]) for r in runs], rule_from_args(args))
            print(f"[eval] max realtime feeds={ed['maxfeeds']['max_realtime_feeds']}")
        metrics["edge"] = ed

    metrics["meta"] = {
        "generated_at": now_str(), "dataset": str(ds.root), "dataset_name": ds.name, "scenario_id": ds.scenario_id,
        "num_cameras": len(ds.cameras), "duration_sec": ds.duration, "fps": ds.fps, "num_persons": len(ds.persons),
        "target": ds.target, "sightings_source": source, "num_sightings_raw": len(raw),
        "num_sightings": len(sightings), "num_filtered_out": n_out, "iou_thr": args.iou, "frame_tol": args.frame_tol,
        "appear_tol_sec": args.appear_tol, "warnings": warnings,
        "edge_id": args.edge_id or "(전체)", "cams": list(ds.cameras),
        "command": "python -m eval.run " + " ".join(sys.argv[1:] if argv is None else argv),
    }
    save_json(matches, out / "matches.json")
    rp = write_report(out, metrics)
    print(f"[eval] report -> {rp}")
    return metrics


if __name__ == "__main__":
    main()
