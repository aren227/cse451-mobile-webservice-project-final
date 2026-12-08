"""서버 없이 검색 지표 로직을 돌리기 위한 가짜 API (테스트·--mock-search 전용, 실제 성능 아님).

- 랭킹: 속성 점수(지정한 필드 중 값이 같은 필드 비율, unknown 은 틀림) + 묶음 크기 가산·작은 잡음 (서버 점수와 똑같지는 않음)
- 묶기: truth pid 로 완벽하게 묶음 (오검출은 track 별). p_mix 확률로 다른 사람 목격 1개를 섞음
- 상태: 서버처럼 생성 응답에 바로 순위 매긴 후보를 담음 (기다림 없음)
"""
import random

from .api import ApiError
from .common import ATTR_FIELDS, load_vocab


def attr_score(query, attrs, vocab):
    """지정한 필드 중 값이 똑같은 필드 수 / 지정한 필드 수 (unknown·빈 값은 틀림, 지정 없으면 0)."""
    unknown = vocab.get("unknown_value", "unknown")
    spec = [f for f in ATTR_FIELDS if query.get(f) not in (None, "", unknown)]
    if not spec:
        return 0.0
    return sum(attrs.get(f) == query[f] for f in spec) / len(spec)


class MockSearchServer:
    def __init__(self, sightings, truth, p_mix=0.0, seed=0):
        self.sightings = {s["id"]: s for s in sightings}
        self.groups = {}
        for s in sightings:
            key = truth.get(s["id"]) or f"track:{s['track_id']}"
            self.groups.setdefault(key, []).append(s)
        self.vocab = load_vocab()
        self.rng = random.Random(seed)
        self.p_mix = p_mix
        self.cases, self.cands, self.closed = {}, {}, []
        self._next_case, self._next_cand = 1, 1
        self.calls = []

    def _rank(self, case):
        q = case["query_attrs"]
        scored = []
        for key, ss in self.groups.items():
            best = max(ss, key=lambda s: attr_score(q, s["attributes"], self.vocab))
            sc = attr_score(q, best["attributes"], self.vocab) + 0.02 * min(len(ss), 5) + self.rng.uniform(-0.01, 0.01)
            scored.append((sc, key, best))
        scored.sort(key=lambda x: -x[0])
        out = []
        keys = list(self.groups)
        for rank, (sc, key, best) in enumerate(scored[:5], 1):
            route = sorted(self.groups[key], key=lambda s: s["t_best"])
            if self.p_mix and self.rng.random() < self.p_mix:
                other = self.groups[self.rng.choice([k for k in keys if k != key])]
                route = sorted(route + [self.rng.choice(other)], key=lambda s: s["t_best"])
            cid = self._next_cand
            self._next_cand += 1
            self.cands[cid] = route
            out.append({"id": cid, "case_id": case["id"], "rank": rank, "score": round(sc, 4),
                        "matched_attrs": {}, "num_sightings": len(route), "rep_sighting": best,
                        "last_sighting": route[-1], "confirmed": False})
        return out

    # ---- ApiClient 와 같은 메서드
    def create_case(self, payload):
        self.calls.append(("create_case", payload))
        cid = self._next_case
        self._next_case += 1
        case = {"id": cid, "status": "active", **payload}
        case["candidates"] = self._rank(case)
        self.cases[cid] = case
        return dict(case)

    def get_case(self, cid):
        self.calls.append(("get_case", cid))
        return dict(self.cases[cid])

    def get_route(self, cand_id):
        self.calls.append(("get_route", cand_id))
        if cand_id not in self.cands:
            raise ApiError(404, "not found", f"/api/candidates/{cand_id}/route/")
        pts = [{"t": s["t_best"], "camera_id": s["camera"]["id"], "x": s["camera"]["x"], "y": s["camera"]["y"],
                "sighting": s} for s in self.cands[cand_id]]
        return {"candidate_id": cand_id, "points": pts}

    def close_case(self, cid):
        self.calls.append(("close_case", cid))
        self.cases[cid]["status"] = "closed"
        self.closed.append(cid)
        return self.cases[cid]
