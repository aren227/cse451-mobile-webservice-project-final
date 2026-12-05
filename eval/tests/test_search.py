from eval.api import ApiError
from eval.common import ATTR_FIELDS
from eval.fake_sightings import make_fake_sightings
from eval.match_gt import match_all
from eval.mock_api import MockSearchServer
from eval.search import build_case_payload, evaluate_snapshot, fetch_routes, run_case, search_metrics
from eval.tests.conftest import ATTRS, sighting


class FakeClock:
    """sleep 하면 시간이 흐르는 가짜 시계."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _snap(routes):
    return {"case": {"emb_status": "ready", "candidates": [r["candidate"] for r in routes]}, "routes": routes}


def _route(cid, rank, sights):
    return {"candidate": {"id": cid, "rank": rank, "score": 1.0 - rank / 10}, "sightings": sights, "route_source": "route"}


def test_evaluate_snapshot_majority_precision_recall_editdist():
    s = {i: sighting(i, cam, i, [0, 0, 1, 1]) for i, cam in
         [(1, "cam01"), (2, "cam02"), (3, "cam03"), (4, "cam01"), (5, "cam02"), (6, "cam04"), (7, "cam01")]}
    truth = {1: "P01", 2: "P01", 3: "P09", 4: "P02", 5: "P02", 6: "P01", 7: "P02"}
    pid_of = lambda x: truth.get(x["id"])  # noqa: E731
    routes = [
        _route(10, 1, [s[4], s[5], s[1], s[7]]),  # P02 과반 (3/4)
        _route(11, 2, [s[1], s[2], s[3]]),        # P01 2/3 과반 → 정답 (순위 2)
        _route(12, 3, [s[6]]),
    ]
    r = evaluate_snapshot(_snap(routes), "P01", pid_of, {1, 2, 6}, ["cam01", "cam01", "cam02", "cam04"])
    assert [c["pid"] for c in r["candidates"]] == ["P02", "P01", "P01"]
    assert r["hit_rank"] == 2 and not r["top1"] and r["top5"]
    assert r["route_precision"] == round(2 / 3, 4)
    assert r["route_recall"] == round(2 / 3, 4)            # {1,2} / {1,2,6}
    assert r["route_cams"] == ["cam01", "cam02", "cam03"]
    assert r["gt_cams"] == ["cam01", "cam02", "cam04"]
    assert r["norm_edit_dist"] == round(1 / 3, 4)


def test_tie_is_not_majority_and_miss():
    a, b = sighting(1, "cam01", 1, [0, 0, 1, 1]), sighting(2, "cam02", 2, [0, 0, 1, 1])
    truth = {1: "P01", 2: "P02"}
    r = evaluate_snapshot(_snap([_route(1, 1, [a, b])]), "P01", lambda x: truth[x["id"]], {1}, ["cam01"])
    assert r["candidates"][0]["pid"] is None
    assert r["hit_rank"] is None and not r["top5"] and r["route_precision"] is None and r["norm_edit_dist"] is None


def test_hit_beyond_k_not_counted():
    ss = [sighting(i, "cam01", i, [0, 0, 1, 1]) for i in range(1, 7)]
    truth = {i: f"P0{i}" for i in range(1, 7)}
    routes = [_route(i, i, [ss[i - 1]]) for i in range(1, 7)]
    r = evaluate_snapshot(_snap(routes), "P06", lambda x: truth[x["id"]], {6}, ["cam01"], k=5)
    assert r["hit_rank"] is None


def test_build_case_payload(small_ds):
    p = build_case_payload(small_ds, "P01", radius_m=500)
    assert p["last_x"] == -10.0 and p["last_y"] == 0.0           # 첫 등장 cam01
    assert p["missing_time"] == small_ds.manifest["start_time"]
    assert set(p["query_attrs"]) == set(ATTR_FIELDS) and p["query_attrs"]["carry"] == "cane"
    assert build_case_payload(small_ds, "P03") is None             # 등장 없음


def test_run_case_polls_until_ready():
    ss = [sighting(1, "cam01", 1, [0, 0, 1, 1], ATTRS["P01"])]
    api = MockSearchServer(ss, {1: "P01"}, ready_after=4)
    clk = FakeClock()
    cid, snap, lat = run_case(api, {"query_attrs": ATTRS["P01"]}, timeout=10, poll=0.5, clock=clk, sleep=clk.sleep)
    assert lat["ready_sec"] == 2.0 and not lat["timed_out"]
    assert snap["case"]["emb_status"] == "ready"
    assert snap["routes"][0]["sightings"][0]["id"] == 1


def test_run_case_timeout_without_edge_has_no_candidates():
    # 에지가 꺼져 있으면 임베딩이 안 와서 후보도 없음 → 놓침
    ss = [sighting(1, "cam01", 1, [0, 0, 1, 1], ATTRS["P01"])]
    api = MockSearchServer(ss, {1: "P01"}, never_ready=True)
    clk = FakeClock()
    _, snap, lat = run_case(api, {"query_attrs": ATTRS["P01"]}, timeout=3, poll=0.5, clock=clk, sleep=clk.sleep)
    assert lat["timed_out"] and lat["ready_sec"] is None
    assert snap["case"]["emb_status"] == "pending" and snap["routes"] == []
    r = evaluate_snapshot(snap, "P01", lambda s: None, {1}, ["cam01"])
    assert not r["top5"] and not r["no_match"]


def test_route_api_failure_falls_back_to_rep_and_last():
    class Broken:
        def get_route(self, cid):
            raise ApiError(500, "boom", "x")
    a, b = sighting(1, "cam01", 1, [0, 0, 1, 1]), sighting(2, "cam02", 9, [0, 0, 1, 1])
    case = {"candidates": [{"id": 5, "rank": 1, "rep_sighting": b, "last_sighting": a}]}
    r = fetch_routes(Broken(), case)
    assert r[0]["route_source"] == "fallback" and [s["id"] for s in r[0]["sightings"]] == [1, 2]


def test_search_metrics_end_to_end_with_mock(fake_ds):
    ss, truth = make_fake_sightings(fake_ds, seed=5, p_miss=0.0, p_attr_err=0.0, p_unknown=0.0, p_fp=0.1)
    ms = match_all(ss, fake_ds)
    api = MockSearchServer(ss, truth, ready_after=3)
    clk = FakeClock()
    pid_of = lambda s: truth.get(s["id"])  # noqa: E731
    res = search_metrics(api, fake_ds, pid_of, ms, clock=clk, sleep=clk.sleep, log=lambda *_: None)
    rows = [p for p in res["per_person"] if p.get("final")]
    assert rows and all(p["final"]["top5"] for p in rows)
    # 속성이 정확하고 묶기가 완벽하면 정답 후보 동선 = 그 인물 목격 전부
    assert res["summary"]["final"]["route_precision_hits"] == 1.0
    assert res["summary"]["final"]["route_recall_hits"] == 1.0
    # 수색은 모두 닫힘
    n_created = sum(1 for c in api.calls if c[0] == "create_case")
    assert n_created == len(rows) and sorted(api.closed) == sorted(api.cases)
    # P01(지팡이) 검색에서 P03(지팡이 없음, 나머지 같음) 보다 P01 이 앞
    p01 = next(p for p in rows if p["pid"] == "P01")
    assert p01["final"]["hit_rank"] == 1


def test_search_metrics_with_mixed_routes_lowers_precision(fake_ds):
    ss, truth = make_fake_sightings(fake_ds, seed=5, p_miss=0.0, p_attr_err=0.0, p_unknown=0.0, p_fp=0.0)
    ms = match_all(ss, fake_ds)
    api = MockSearchServer(ss, truth, ready_after=2, p_mix=1.0, seed=1)
    clk = FakeClock()
    res = search_metrics(api, fake_ds, lambda s: truth.get(s["id"]), ms, clock=clk, sleep=clk.sleep,
                         log=lambda *_: None)
    s = res["summary"]["final"]
    assert s["n"] > 0 and s["route_precision_hits"] < 1.0


def test_errors_count_as_misses(fake_ds):
    ss, truth = make_fake_sightings(fake_ds, seed=5, p_miss=0.0, p_attr_err=0.0, p_unknown=0.0, p_fp=0.0)
    ms = match_all(ss, fake_ds)
    api = MockSearchServer(ss, truth, ready_after=2)
    real_create = api.create_case

    def flaky_create(payload):   # P01 수색만 서버 오류
        if payload["title"].endswith("P01"):
            raise ApiError(500, "boom", "/api/cases/")
        return real_create(payload)
    api.create_case = flaky_create
    clk = FakeClock()
    res = search_metrics(api, fake_ds, lambda s: truth.get(s["id"]), ms, clock=clk, sleep=clk.sleep, log=lambda *_: None)
    f = res["summary"]["final"]
    n_ok = sum(1 for p in res["per_person"] if p.get("final"))
    assert f["n_error"] == 1 and f["n"] == n_ok + 1           # 오류 인물도 분모에
    assert f["top5"] == round(n_ok / (n_ok + 1), 4)           # 나머지는 전부 적중 → 오류 1명만큼 낮아짐


def test_no_match_when_ranking_returns_empty():
    snap = {"case": {"emb_status": "ready", "candidates": []}, "routes": []}
    r = evaluate_snapshot(snap, "P01", lambda s: None, {1}, ["cam01"])
    assert r["no_match"] and not r["top5"] and r["hit_rank"] is None


def test_cams_filter_ignores_route_sightings_from_other_cameras():
    a, b, c = (sighting(1, "cam01", 1, [0, 0, 1, 1]), sighting(2, "cam02", 2, [0, 0, 1, 1]),
               sighting(3, "cam02", 3, [0, 0, 1, 1]))
    truth = {1: "P01", 2: "P09", 3: "P09"}
    snap = _snap([_route(1, 1, [a, b, c])])
    r_all = evaluate_snapshot(snap, "P01", lambda x: truth[x["id"]], {1}, ["cam01"])
    r_cam1 = evaluate_snapshot(snap, "P01", lambda x: truth[x["id"]], {1}, ["cam01"], cams={"cam01"})
    assert not r_all["top1"]                                   # 전체로 보면 P09 과반
    assert r_cam1["top1"] and r_cam1["route_precision"] == 1.0 and r_cam1["route_cams"] == ["cam01"]
