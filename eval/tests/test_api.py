from eval.api import ApiClient, ApiError
from eval.export import export_sightings


class Resp:
    def __init__(self, status, data, url=""):
        self.status_code, self._data, self.url = status, data, url
        self.content = b"x"
        self.text = str(data)

    def json(self):
        return self._data


class FakeSession:
    """POST /api-token-auth/ + 2페이지짜리 GET /api/sightings/."""

    def __init__(self):
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append(("POST", url, json))
        if json == {"username": "searcher1", "password": "pw-test"}:
            return Resp(200, {"token": "abc"}, url)
        return Resp(400, {"non_field_errors": ["bad"]}, url)

    def request(self, method, url, headers=None, timeout=None, params=None, json=None):
        self.calls.append((method, url, params, headers))
        assert headers["Authorization"] == "Token abc"
        if url.endswith("/api/sightings/"):
            assert params["page_size"] == 100
            return Resp(200, {"count": 3, "next": "http://h/api/sightings/?page=2", "previous": None,
                              "results": [{"id": 1, "t_best": "a"}, {"id": 2, "t_best": "b"}]}, url)
        if "page=2" in url:
            return Resp(200, {"count": 3, "next": None, "previous": "x", "results": [{"id": 3, "t_best": "c"}]}, url)
        if url.endswith("/api/cameras/"):
            return Resp(200, [{"id": "cam01"}], url)
        return Resp(404, {"detail": "Not found."}, url)


def test_login_and_pagination(monkeypatch):
    monkeypatch.delenv("SEARCHER_TOKEN", raising=False)
    monkeypatch.delenv("SEARCHER_USERNAME", raising=False)
    monkeypatch.delenv("SEARCHER_PASSWORD", raising=False)
    monkeypatch.setenv("DEMO_PASSWORD", "pw-test")
    sess = FakeSession()
    c = ApiClient("http://h:8000", session=sess)
    rows = export_sightings(c)
    assert [r["id"] for r in rows] == [1, 2, 3]
    assert sess.calls[0][0] == "POST" and sess.calls[0][1] == "http://h:8000/api-token-auth/"
    assert list(c.paginate("/api/cameras/")) == [{"id": "cam01"}]   # 배열 응답


def test_api_error_detail(monkeypatch):
    monkeypatch.setenv("SEARCHER_TOKEN", "abc")
    c = ApiClient("http://h:8000", session=FakeSession())
    try:
        c.get_case(99)
    except ApiError as e:
        assert e.status == 404 and e.detail == "Not found."
    else:
        raise AssertionError("expected ApiError")


def test_login_without_password_is_clear_error(monkeypatch):
    for k in ("SEARCHER_TOKEN", "SEARCHER_PASSWORD", "DEMO_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    c = ApiClient("http://h:8000", session=FakeSession())
    try:
        c.login()
    except ApiError as e:
        assert "DEMO_PASSWORD" in str(e)
    else:
        raise AssertionError("비밀번호 없이 로그인하면 오류여야 함")
