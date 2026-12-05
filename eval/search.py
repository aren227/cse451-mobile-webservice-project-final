"""검색 지표: 인물별 GT 속성으로 수색 생성 → Top-1/Top-5, 동선 정밀도/재현율, 카메라 순서 편집거리, 응답 시간.

후보는 에지가 검색어 임베딩을 보낸 뒤(emb_status=ready)에만 나온다 → 평가 중 에지가 켜져 있어야 한다.

후보의 pid = 동선(route) 목격들 중 과반(> 50%)이 같은 pid 일 때 그 pid.
동선 지표는 Top-5 안의 정답 후보(가장 높은 순위)로 계산한다.
최종 집계에서 검색 중 오류 난 인물은 놓침으로 셈 (분모에서 빼지 않음). 후보 없음(유사 후보 없음)도 놓침.
"""
import time
from collections import Counter

from .api import ApiError
from .common import ATTR_FIELDS, collapse, norm_edit_distance, sighting_cam


def build_case_payload(ds, pid, radius_m=1000.0):
    """GT 속성 → query_attrs (없는 값·unknown 은 null), 실종 시각 = 시나리오 시작, 위치 = 첫 등장 카메라."""
    attrs = ds.attrs(pid)
    q = {f: (attrs.get(f) if attrs.get(f) not in ("", "unknown") else None) for f in ATTR_FIELDS}
    first = ds.first_appearance(pid)
    if first is None:
        return None
    cam = ds.cameras[first["cam"]]
    return {
        "title": f"[eval] {ds.scenario_id} {pid}",
        "query_attrs": q,
        "missing_time": ds.manifest["start_time"],
        "last_x": cam["x"], "last_y": cam["y"],
        "radius_m": radius_m,
    }


def fetch_routes(client, case, k=5):
    """상위 k 후보의 동선 목격 목록. 동선 API 실패 시 rep/last 목격으로 대체."""
    out = []
    cands = sorted(case.get("candidates") or [], key=lambda c: c.get("rank", 1e9))[:k]
    for c in cands:
        try:
            route = client.get_route(c["id"])
            pts = sorted(route.get("points", []), key=lambda p: p.get("t") or "")
            sights = [p["sighting"] for p in pts if p.get("sighting")]
            src = "route"
        except (ApiError, KeyError, TypeError):
            sights = [s for s in (c.get("rep_sighting"), c.get("last_sighting")) if s]
            uniq = {s["id"]: s for s in sights}
            sights = sorted(uniq.values(), key=lambda s: s.get("t_best") or "")
            src = "fallback"
        out.append({"candidate": c, "sightings": sights, "route_source": src})
    return out


def run_case(client, payload, timeout=20.0, poll=0.5, k=5, clock=time.monotonic, sleep=time.sleep):
    """수색 생성 → emb_status ready(에지가 임베딩을 보내 랭킹 끝남) 또는 timeout까지 폴링 → 마지막 상태 스냅샷."""
    t0 = clock()
    case = client.create_case(payload)
    cid = case["id"]
    lat = {"create_sec": round(clock() - t0, 3), "ready_sec": None, "timed_out": False}
    while case.get("emb_status") != "ready":
        if clock() - t0 >= timeout:
            lat["timed_out"] = True
            break
        sleep(poll)
        case = client.get_case(cid)
    if not lat["timed_out"]:
        lat["ready_sec"] = round(clock() - t0, 3)
    snap = {"case": case, "routes": fetch_routes(client, case, k), "t": round(clock() - t0, 3)}
    return cid, snap, lat


def evaluate_snapshot(snap, pid, pid_of, pid_sids, gt_route, k=5, cams=None):
    """스냅샷 하나 평가. pid_of(sighting) → pid|None, pid_sids = 그 인물로 매칭된 목격 id 집합.
    cams 가 있으면 동선에서 그 카메라 목격만 본다 (--cams)."""
    routes = [[s for s in r["sightings"] if cams is None or sighting_cam(s) in cams] for r in snap["routes"]]
    rows = []
    for pos, r in enumerate(snap["routes"], 1):
        sights = routes[pos - 1]
        pids = [pid_of(s) for s in sights]
        cnt = Counter(p for p in pids if p)
        top = cnt.most_common(1)
        cand_pid = top[0][0] if top and top[0][1] > len(sights) / 2 else None
        c = r["candidate"]
        rows.append({"pos": pos, "id": c.get("id"), "rank": c.get("rank"), "score": c.get("score"),
                     "attr_score": c.get("attr_score"), "emb_score": c.get("emb_score"),
                     "num_route": len(sights), "pid": cand_pid,
                     "pid_frac": round(top[0][1] / len(sights), 3) if top and sights else 0.0,
                     "route_source": r["route_source"]})
    hit = next((row for row in rows if row["pid"] == pid and row["pos"] <= k), None)
    emb = snap["case"].get("emb_status")
    n_cand = len(snap["case"].get("candidates") or [])
    res = {"emb_status": emb, "num_candidates": n_cand, "no_match": emb == "ready" and n_cand == 0,  # §5.3 유사 후보 없음
           "candidates": rows,
           "hit_rank": hit["pos"] if hit else None,
           "top1": bool(hit and hit["pos"] == 1), "top5": bool(hit and hit["pos"] <= 5),
           "gt_cams": collapse(gt_route), "route_precision": None, "route_recall": None,
           "route_cams": None, "edit_dist": None, "norm_edit_dist": None}
    if hit:
        sights = routes[hit["pos"] - 1]
        good = [s for s in sights if pid_of(s) == pid]
        res["route_precision"] = round(len(good) / len(sights), 4) if sights else None
        good_ids = {s.get("id") for s in good}
        res["route_recall"] = round(len(good_ids & pid_sids) / len(pid_sids), 4) if pid_sids else None
        cams = collapse([sighting_cam(s) for s in sights])  # route points 는 이미 t 오름차순
        res["route_cams"] = cams
        res["norm_edit_dist"] = round(norm_edit_distance(cams, res["gt_cams"]), 4)
    return res


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


MISS = {"top1": False, "top5": False, "route_precision": None, "route_recall": None, "norm_edit_dist": None}


def summarize(per_person):
    """인물별 최종 결과 집계. 오류 난 인물은 놓침(MISS)으로 분모에 넣음."""
    rows = [p["final"] for p in per_person if p.get("final")]
    n_error = sum(1 for p in per_person if p.get("error"))
    rows += [MISS] * n_error
    n = len(rows)
    if not n:
        return {"n": 0, "n_error": n_error}
    return {
        "n": n, "n_error": n_error, "n_no_match": sum(1 for r in rows if r.get("no_match")),
        "top1": round(sum(r["top1"] for r in rows) / n, 4),
        "top5": round(sum(r["top5"] for r in rows) / n, 4),
        "route_precision_hits": _mean([r["route_precision"] for r in rows]),
        "route_recall_hits": _mean([r["route_recall"] for r in rows]),
        "route_recall_all": _mean([r["route_recall"] or 0.0 for r in rows]),
        "norm_edit_dist_hits": _mean([r["norm_edit_dist"] for r in rows]),
        "norm_edit_dist_all": _mean([r["norm_edit_dist"] if r["norm_edit_dist"] is not None else 1.0 for r in rows]),
    }


def search_metrics(client, ds, pid_of, matches, pids=None, radius_m=1000.0, timeout=20.0, poll=0.5, k=5,
                   keep_cases=False, log=print, clock=time.monotonic, sleep=time.sleep):
    pid_sids = {}
    for m in matches:
        if m.get("pid"):
            pid_sids.setdefault(m["pid"], set()).add(m["id"])
    per_person = []
    for pid in pids or list(ds.persons):
        role = (ds.persons.get(pid) or {}).get("role")
        payload = build_case_payload(ds, pid, radius_m)
        if payload is None:
            per_person.append({"pid": pid, "role": role, "skipped": "no_appearance"})
            log(f"  [search] {pid}: skip (no GT appearance)")
            continue
        cid = None
        try:
            cid, snap, lat = run_case(client, payload, timeout, poll, k, clock, sleep)
            gt_route = ds.gt_route(pid)
            row = {"pid": pid, "role": role, "case_id": cid, "latency": lat, "gt_route": gt_route,
                   "num_gt_sightings": len(pid_sids.get(pid, ())),
                   "final": evaluate_snapshot(snap, pid, pid_of, pid_sids.get(pid, set()), gt_route, k,
                                              cams=set(ds.cameras))}
            per_person.append(row)
            f = row["final"]
            log(f"  [search] {pid} case={cid} emb={f['emb_status']} hit_rank={f['hit_rank']} t_ready={lat['ready_sec']}")
        except ApiError as e:
            per_person.append({"pid": pid, "role": role, "error": str(e)})
            log(f"  [search] {pid}: ERROR {e}")
        finally:
            if cid is not None and not keep_cases:
                try:
                    client.close_case(cid)
                except ApiError as e:
                    log(f"  [search] close {cid} failed: {e}")
    lats = [p["latency"] for p in per_person if p.get("latency")]
    out = {
        "per_person": per_person,
        "summary": {"final": summarize(per_person)},
        "num_skipped": sum(1 for p in per_person if p.get("skipped")),
        "latency": {
            "ready_sec_mean": _mean([x["ready_sec"] for x in lats]),
            "ready_sec_max": max([x["ready_sec"] for x in lats if x["ready_sec"] is not None], default=None),
            "num_timed_out": sum(1 for x in lats if x["timed_out"]),
        },
        "params": {"radius_m": radius_m, "timeout": timeout, "poll": poll, "k": k},
    }
    if ds.target:
        out["target"] = next((p for p in per_person if p["pid"] == ds.target), None)
    return out
