"""서버 REST 클라이언트 (contracts §5). requests 기반, 토큰 인증."""
import os
from urllib.parse import urljoin

import requests

DEFAULT_USER = "searcher1"


class ApiError(RuntimeError):
    def __init__(self, status, detail, url):
        super().__init__(f"HTTP {status} {url}: {detail}")
        self.status, self.detail, self.url = status, detail, url


class ApiClient:
    def __init__(self, base_url, token=None, username=None, password=None, timeout=20, session=None):
        self.base = base_url.rstrip("/") + "/"
        self.timeout = timeout
        self.s = session or requests.Session()
        self.token = token or os.environ.get("SEARCHER_TOKEN")
        self.username = username or os.environ.get("SEARCHER_USERNAME", DEFAULT_USER)
        # 비밀번호 기본값 없음 (레포에 두지 않음): 인자 → SEARCHER_PASSWORD → DEMO_PASSWORD
        self.password = password or os.environ.get("SEARCHER_PASSWORD") or os.environ.get("DEMO_PASSWORD")

    # ---- 기본
    def url(self, path):
        return path if path.startswith("http") else urljoin(self.base, path.lstrip("/"))

    def login(self):
        if not self.password:
            raise ApiError(0, "SEARCHER_TOKEN 또는 SEARCHER_PASSWORD(DEMO_PASSWORD) 환경변수가 필요합니다", self.url("/api-token-auth/"))
        r = self.s.post(self.url("/api-token-auth/"), json={"username": self.username, "password": self.password},
                        timeout=self.timeout)
        if r.status_code != 200:
            raise ApiError(r.status_code, _detail(r), r.url)
        self.token = r.json()["token"]
        return self.token

    def request(self, method, path, **kw):
        if not self.token:
            self.login()
        headers = kw.pop("headers", {}) or {}
        headers["Authorization"] = f"Token {self.token}"
        r = self.s.request(method, self.url(path), headers=headers, timeout=self.timeout, **kw)
        if r.status_code >= 400:
            raise ApiError(r.status_code, _detail(r), r.url)
        return r.json() if r.content else None

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, json=None, **kw):
        return self.request("POST", path, json=json, **kw)

    def paginate(self, path, params=None):
        """DRF 페이지네이션 {"count","next","results"} 를 끝까지 따라감. 배열 응답도 허용."""
        data = self.get(path, params=params)
        while True:
            if isinstance(data, list):
                yield from data
                return
            yield from data.get("results", [])
            nxt = data.get("next")
            if not nxt:
                return
            data = self.get(nxt)

    # ---- 엔드포인트
    def me(self):
        return self.get("/api/me/")

    def list_sightings(self, camera=None, t_from=None, t_to=None, page_size=100, edge_id=None):
        params = {"page_size": page_size}
        if camera:
            params["camera"] = camera
        if edge_id:
            params["edge_id"] = edge_id
        if t_from:
            params["from"] = t_from
        if t_to:
            params["to"] = t_to
        return list(self.paginate("/api/sightings/", params))

    def create_case(self, payload):
        return self.post("/api/cases/", json=payload)

    def get_case(self, case_id):
        return self.get(f"/api/cases/{case_id}/")

    def get_route(self, candidate_id):
        return self.get(f"/api/candidates/{candidate_id}/route/")

    def close_case(self, case_id):
        """찾지 못하고 종료 (closed). 평가용 수색 정리"""
        return self.post(f"/api/cases/{case_id}/close/")


def _detail(r):
    try:
        j = r.json()
        return j.get("detail", j) if isinstance(j, dict) else j
    except ValueError:
        return r.text[:200]
