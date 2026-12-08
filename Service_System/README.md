# Service_System (Django) — 인상착의 기반 다중 CCTV 실종자 수색 서버

Django 6.1 + DRF. 중간 프로젝트의 `blog` 앱(Post API, 블로그 화면)에 `search` 앱(카메라·목격 기록·수색·후보·알림)을 더했다.
API 형식은 `../common/contracts.md` §5를 따른다.
서버에는 ML 모델이 없다 (PythonAnywhere에 torch 설치 불가). 검색·묶기는 에지 VLM이 보낸 인상착의만으로 계산한다.

## 설치

```bash
cd Service_System
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
source .venv/bin/activate
export DJANGO_DEBUG=1        # 로컬 개발 (DEBUG 기본값은 꺼짐)
python manage.py migrate
```

uv가 없으면 `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.

## 환경변수

| 이름 | 기본값 | 설명 |
|---|---|---|
| `DJANGO_DEBUG` | 꺼짐 | 로컬 개발은 `1`. 배포는 지정하지 않음 |
| `DJANGO_SECRET_KEY` | (DEBUG·테스트일 때만 개발용 값) | DEBUG가 꺼져 있으면 **필수** (없으면 `ImproperlyConfigured`로 시작 안 됨) |
| `DJANGO_ALLOWED_HOSTS` | (없음) | 쉼표 구분, 기본 목록(`127.0.0.1, localhost, 10.0.2.2, .pythonanywhere.com`)에 추가 |
| `DEMO_PASSWORD` | (없음) | `seed_demo` 계정 비밀번호. **항상 필수** (레포에 비밀번호를 두지 않음) |

`python manage.py test`는 환경변수 없이 돌아간다 (테스트 실행일 때만 개발용 SECRET_KEY 허용).

## 실행

```bash
python manage.py seed_demo                 # admin / edge1(device) / searcher1(searcher) + 토큰 출력
python manage.py runserver                 # 에뮬레이터에서 쓰려면 runserver 0.0.0.0:8000
# 카메라·지도 등록 (관리자 API, 목격 업로드 없음). 서버가 켜진 상태에서 레포 루트에서:
#   eval/.venv/bin/python tools/seed_demo_data.py --dataset dataset/S1 --no-base [--server http://127.0.0.1:8010]
```

- 관리자: http://127.0.0.1:8000/admin/
- 블로그(중간 프로젝트): http://127.0.0.1:8000/ , Post API: http://127.0.0.1:8000/api_root/Post/
- 목격 기록 Image blog: http://127.0.0.1:8000/sightings/ (searcher·관리자 로그인, 카메라·시간 필터, 크롭·전체 프레임·속성)
- REST API: http://127.0.0.1:8000/api/... (`Authorization: Token <key>`)
- CCTV 이미지: `GET /api/sightings/{id}/image/`, `/frame/` (searcher·관리자, Token 헤더 또는 로그인 세션).
  `image_url`/`frame_image_url`이 이 주소이고, `media/sightings/`는 공개 URL로 서빙하지 않는다

```bash
TOKEN=$(curl -s -X POST localhost:8000/api-token-auth/ -d username=searcher1 -d password="$DEMO_PASSWORD" | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
curl -H "Authorization: Token $TOKEN" localhost:8000/api/me/
curl -H "Authorization: Token $TOKEN" -H 'Content-Type: application/json' \
     -d '{"title":"중앙공원 어르신 실종","query_attrs":{"gender":"male","age_group":"senior","top_type":"padding","top_color":"gray","bottom_color":"black","carry":"cane"},"missing_time":"2026-12-05T14:00:00+09:00"}' \
     localhost:8000/api/cases/          # → 201, 그때까지 쌓인 목격으로 랭킹한 candidates 포함
```

수색 흐름: 앱 폼 → `POST /api/cases/` → 서버가 그 자리에서 인상착의 점수로 랭킹해 후보 목록을 응답에 담음(에지가 꺼져 있어도 됨).
그 뒤 올라오는 목격은 후보에 이어 붙는다(= 알림, "다시 검색"은 없음). "이 사람 맞음" `POST /api/candidates/{id}/confirm/` = 그 후보 `confirmed` + 수색 `found`로 종료,
`POST /api/cases/{id}/close/` = 찾지 못하고 `closed`. 끝난 수색은 읽기만(close·confirm 400).

## 테스트

```bash
python manage.py test            # blog + search 전체
python manage.py test search     # search 앱만
```

- `search/tests/test_vocab.py`: `search/vocab/` 복사본이 `../common/`과 같은지 (common/이 없으면 skip) + 문장 테스트 벡터
- `test_ranking.py`: 점수·묶기·타깃 1위·후보 범위(시간 조건), `test_api.py`: 권한·업로드·수색(만들면 바로 랭킹)·새 목격의 후보 배정(= 알림)·이 사람 맞음·끝난 수색 읽기만,
  `test_commands.py`: seed_demo / purge_sightings / clear_sightings, `test_web.py`: Image blog 화면

`common/attributes.json`이나 `common/sentence.py`가 바뀌면 다시 복사한다.

```bash
cp ../common/attributes.json ../common/sentence.py search/vocab/
```

## 구성

| 경로 | 내용 |
|---|---|
| `search/models.py` | Camera, MapInfo, Sighting, SearchCase, Candidate(+CandidateSighting: 후보 ↔ 목격, 실시간으로 붙은 연결 `live` = 알림) |
| `search/views.py`, `api_urls.py` | `/api/` 엔드포인트 (contracts §5.3) |
| `search/services.py` | 후보 범위(시간 조건), 기록별 점수(`score_one`), 랭킹(같은 점수면 최근 목격 먼저), 수색 끝내기(`end_case`·"이 사람 맞음"), 새 목격의 후보 배정·알림(`on_new_sighting`), 트랙 upsert |
| `search/scoring.py` | 검색 점수 S(지정한 인상착의 중 맞은 비율), 같은 사람 규칙(인상착의 9개 모두 같음 + 이동 가능)과 탐욕 묶기 |
| `search/vocab/` | `common/attributes.json`, `common/sentence.py` 복사본 |
| `search/management/commands/` | `seed_demo`, `purge_sightings`, `clear_sightings` |
| `search/templates/` | 목격 기록 목록·상세, 로그인 화면 (blog 템플릿 상속) |

역할: Django Group `device`(에지 업로드), `searcher`(수색), `is_staff`(관리자, 모든 권한).
수색·후보·알림은 만든 사람과 관리자만 보고 바꿀 수 있다 (다른 searcher에게는 404).
중간 과제 블로그: 글쓰기·수정은 로그인 필수, 남의 글 수정·삭제(웹·`/api_root/Post/`)는 작성자 또는 관리자만.

목격 기록 업로드 규칙: 중복 판단은 `(edge_id, track_id)`만. 이미 있으면(긴 트랙 중간 전송·네트워크 재전송) 새로 만들지 않고
기존 기록을 갱신(200, id 유지) — 구간은 넓히고, `quality`가 더 높을 때만 베스트샷(속성·이미지)을 바꾸고 옛 이미지는 삭제.
동시에 같은 트랙이 두 번 들어와 DB 제약(`IntegrityError`)에 걸리면 먼저 저장된 기록을 갱신한다. 옛 에지의 `client_uid`·`emb_text`·`emb_*`(CLIP 임베딩) 필드는 무시.

## 검색 조정값

목격 기록 점수 S = 검색어에 지정한 항목 중 목격 값이 똑같은 항목의 비율. 항목별 가중치·부분 점수 없음, 남색·갈색은 검정으로(D10), 청바지는 긴바지로(D12) 합침.
`mysite/settings.py`의 `SEARCH_CONFIG` 한 곳에 모여 있고 `scoring.conf()`로 읽는다. 사진 임베딩(CLIP)은 쓰지 않는다
(인상착의가 같은 쌍에서 같은 사람과 다른 사람을 가르지 못함, `docs/report/decisions.md` D9).

| 키 | 기본 | 의미 |
|---|---|---|
| `MIN_SCORE` | 0.7 | 후보·알림 기준 하나: S가 이보다 낮은 기록은 후보에 안 들어감(다 빠지면 빈 목록 = "유사 후보 없음"), 새 목격의 S가 이 이상이면 후보에 붙음 = 알림. 후보 수 상한은 없음 |
| `TIME_MARGIN_MIN` | 30 | 후보 범위: t_best ≥ 실종 시각 − 30분 (실종 시각이 없으면 모든 기록) |
| `V_MAX` | 1.5 | 걷는 속도(m/s). 같은 사람 묶기 = 인상착의 9개가 모두 같음(기준값 없음) + 이동 가능: 다른 카메라면 거리 ≤ V_MAX × 두 트랙 사이 빈 시간, 같은 카메라에서 시간이 겹치는 두 트랙은 다른 사람 |

수색을 만들 때는 S ≥ `MIN_SCORE`인 기록만 S 순서(같으면 최근 먼저)로 묶는다. 한 묶음은 인상착의가 모두 같아 S도 같으므로
기준 미만 기록은 후보 묶음에 들어갈 수 없다 (D11: 이동 조건 여유값·`GROUP_POOL` 삭제).

후보 범위는 시간 조건만 쓴다. 마지막 위치·수색 반경은 없다 (Unity 가상 도시는 카메라끼리 약 106m 안이라 위치 조건이
평가 S1~S3에서 아무 기록도 거르지 못했다). 옛 앱이 `last_x`·`last_y`·`radius_m`을 보내도 무시한다.

새 목격 기록이 올라오면(`on_new_sighting`) 진행 중인 수색마다 S ≥ `MIN_SCORE`인 기록을 후보에 이어 붙인다: 점수 높은 후보부터
같은 사람 규칙으로 붙여 보고, 붙을 후보가 없으면 새 후보(새 사람). 후보 목록은 수색을 만들 때 멈춰 있지 않고 계속 자란다.
새로 붙은 연결(`CandidateSighting.live`)이 곧 알림이라 알림이 온 기록은 항상 후보 목록에 있다. "다시 검색"은 없다
(새 목격이 실시간으로 붙으므로 필요 없고, 다시 묶으면 후보 id·알림 이력이 바뀐다).

S는 그 기록의 인상착의만으로 정해지는 절대값이다 (수색 안 다른 기록과 상관없음) → 기준 하나(`MIN_SCORE`)로 후보와 알림을 판단.
`MIN_SCORE` 0.7 = 지정한 항목의 70% 이상이 맞아야 함 (9개를 다 지정하면 7개 이상). S1~S3 평가 수색 60건 중 놓침 1건
(S3 P18: VLM이 성별·연령·상의 종류를 모두 틀려 9개 중 6개), 목록은 평균 9명 안팎. 0.6(9개 중 6개)이면 놓침 0, 목록 약 20명.

## 보존기간 (예약 작업)

```bash
python manage.py purge_sightings --days 7          # --case-days 30, --dry-run
```

7일 지난 목격 기록 삭제(이미지 파일 포함). 진행 중인 수색의 후보·알림에 연결된 기록은 남김. 종료된 지 30일 지난 수색 삭제.
PythonAnywhere에서는 Tasks 탭에 매일 1회 등록.

## 평가 실행 사이 초기화

```bash
python manage.py clear_sightings --edge-id edge-eval-S1      # 그 에지의 기록·이미지만 삭제
python manage.py clear_sightings --with-cases                # 전체 기록 + 수색 사건·후보·알림 삭제
```

평가용 에지는 `edge_id`를 시연용과 다르게 준다 (`edge-eval-S1` / `edge-1`). `GET /api/sightings/?edge_id=edge-eval-S1`로 거른다.
검색 평가는 에지가 꺼져 있어도 된다 (수색을 만들면 서버가 바로 랭킹).

## PythonAnywhere 배포 메모

- WSGI 파일에서 `os.environ['DJANGO_SECRET_KEY'] = '...'` 지정 (settings는 `.env`를 읽지 않음, 비밀값은 레포에 넣지 않음). `DJANGO_DEBUG`는 지정하지 않음
- 배포 서버에서 `seed_demo`를 쓰려면 `DEMO_PASSWORD`를 같이 지정 (없으면 거부)
- Web 탭 Static files: `/static/` → `.../Service_System/staticfiles`, `/media/maps/` → `.../Service_System/media/maps`
  (중간 과제 이미지가 필요하면 `/media/blog_image/`도)
- **`/media/` 전체나 `/media/sightings/`는 매핑하지 말 것** — CCTV 크롭·프레임이 로그인 없이 공개됨. 이 이미지는 Django 뷰(`/api/sightings/{id}/image/`)가 권한을 확인하고 보낸다
- `python manage.py migrate && python manage.py collectstatic`
