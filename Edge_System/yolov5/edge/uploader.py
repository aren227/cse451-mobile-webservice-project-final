"""서버 REST 클라이언트: 토큰 인증 + 목격 기록 업로드 (contracts §5.4, 실패하면 짧게 재시도)."""
import logging
import os

import requests

log = logging.getLogger("edge.upload")


class AuthError(Exception):
    """계정·권한 설정 오류 (서버 다운과 구분: 재시도해도 안 되므로 에지를 멈춤)"""


class ApiClient:
    """Token 인증 REST 클라이언트 (중간 changedetection.py 토큰 흐름 재사용). 401이면 다시 로그인."""

    def __init__(self, host, username=None, password=None, timeout=10.0):
        self.host = host.rstrip("/")
        self.username = username or os.environ.get("EDGE_USERNAME", "edge1")
        self.password = password or os.environ.get("EDGE_PASSWORD")  # 기본값 없음 (공개 레포에 비밀번호를 두지 않음)
        self.timeout = timeout
        self.session = requests.Session()
        self.token = None

    def login(self):
        if not self.password:
            raise AuthError("환경변수 EDGE_PASSWORD(서버 device 계정 비밀번호)가 없음. "
                            "예: EDGE_PASSWORD=... python -m edge.run --config edge/config.yaml")
        r = self.session.post(self.host + "/api-token-auth/",
                              json={"username": self.username, "password": self.password}, timeout=self.timeout)
        if r.status_code in (400, 401):  # DRF는 비밀번호가 틀리면 400
            raise AuthError(f"로그인 실패 ({self.username}): EDGE_USERNAME / EDGE_PASSWORD 확인")
        r.raise_for_status()
        self.token = r.json()["token"]
        log.info("서버 로그인 성공: %s (%s)", self.username, self.host)  # 토큰은 로그에 남기지 않음 (터미널 캡처가 보고서에 들어감)

    def request(self, method, path, **kw):
        if self.token is None:
            self.login()
        for attempt in range(2):
            headers = {"Authorization": "Token " + self.token, "Accept": "application/json"}
            r = self.session.request(method, self.host + path, headers=headers, timeout=self.timeout, **kw)
            if r.status_code == 401 and attempt == 0:  # 토큰 만료·서버 DB 초기화 → 재발급
                self.login()
                continue
            if r.status_code in (401, 403):
                raise AuthError(f"권한 없음 {r.status_code} {path}: {self.username} 이 device 그룹 계정인지 확인")
            return r
        return r


def post_sighting(client, fields, files, stop, delays=(1, 2, 4)):
    """목격 기록 1건 POST /api/sightings/ (multipart). 성공하면 True, 포기하면 False.

    연결 오류·5xx·408·429는 delays초(1·2·4초) 쉬고 다시 보냄(최대 3번). 그 밖의 4xx는 거부라 바로 포기.
    401·403은 client.request가 AuthError로 올림 → AI 워커가 에지를 멈춤.
    """
    tid = fields["track_id"]
    for wait in (0, *delays):
        if wait and stop.wait(wait):  # 종료 중이면 더 기다리지 않음
            break
        try:
            r = client.request("POST", "/api/sightings/", data=fields, files=files)
        except requests.RequestException as e:
            log.warning("업로드 실패(연결 %s) %s", e.__class__.__name__, tid)
            continue
        if r.status_code in (200, 201):  # 200 = 같은 track_id 재전송 → 서버가 기존 기록 갱신
            note = " (기존 기록 갱신)" if r.status_code == 200 else ""
            log.info("업로드 완료 track_id=%s sighting_id=%s q=%s%s", tid, r.json().get("id"), fields["quality"], note)
            return True
        if 400 <= r.status_code < 500 and r.status_code not in (408, 429):
            log.error("업로드 거부 %d %s: %.300s", r.status_code, tid, r.text)
            return False
        log.warning("업로드 실패 %d %s", r.status_code, tid)
    log.error("업로드 포기 %s (서버 응답 없음)", tid)
    return False
