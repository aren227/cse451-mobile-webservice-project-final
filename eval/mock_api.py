"""서버 없이 검색 지표 로직을 돌리기 위한 가짜 API (테스트·--mock-search 전용, 실제 성능 아님).

- 랭킹: attributes.json 가중치·유사도로 속성 점수 (서버 §8.7 의 attr 부분만)
- 묶기: truth pid 로 완벽하게 묶음 (오검출은 track 별). p_mix 확률로 다른 사람 목격 1개를 섞음
- 상태: 생성 직후 pending(후보 없음) → ready_after 번째 GET 에 ready + 후보 (에지가 임베딩을 보낸 것처럼)
"""
import random

from .api import ApiError
from .common import load_vocab, similarity


def attr_score(query, attrs, vocab):
    w = vocab["score_weights"]
    num = den = 0.0
    for f, q in query.items():
        if q is None or f not in w:
            continue
        num += w[f] * similarity(vocab, f, q, attrs.get(f))
        den += w[f]
    return num / den if den else 0.0


class MockSearchServer:
    def __init__(self, sightings, truth, ready_after=4, p_mix=0.0, seed=0, never_ready=False):
        self.sightings = {s["id"]: s for s in sightings}
        self.groups = {}
        for s in sightings:
            key = truth.get(s["id"]) or f"track:{s['track_id']}"
            self.groups.setdefault(key, []).append(s)
        self.vocab = load_vocab()
        self.ready_after, self.never_ready = ready_after, never_ready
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
                        "attr_score": round(sc, 4), "emb_score": 0.5,
                        "matched_attrs": {}, "num_sightings": len(route), "rep_sighting": best,
                        "last_sighting": route[-1], "confirmed": False})
        return out

    # ---- ApiClient 와 같은 메서드
    def create_case(self, payload):
        self.calls.append(("create_case", payload))
        cid = self._next_case
        self._next_case += 1
        case = {"id": cid, "status": "active", "emb_status": "pending", "candidates": [], "polls": 0, **payload}
        self.cases[cid] = case
        return {k: v for k, v in case.items() if k != "polls"}

    def get_case(self, cid):
        self.calls.append(("get_case", cid))
        case = self.cases[cid]
        case["polls"] += 1
        if not self.never_ready and case["polls"] >= self.ready_after and case["emb_status"] != "ready":
            case.update(emb_status="ready", candidates=self._rank(case))
        return {k: v for k, v in case.items() if k != "polls"}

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
