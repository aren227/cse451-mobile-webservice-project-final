# 컴포넌트 간 계약 (Contracts)

> 에지·서버·앱·Unity·평가 도구가 주고받는 데이터 형식. 형식을 바꿀 때는 이 문서와 `common/`부터 고치고 각 컴포넌트를 맞춘다.

## 0. 구성 요소

| 영역 | 경로 |
|---|---|
| 공통 (어휘·문장·이 문서) | `common/` |
| 서버 | `Service_System/` |
| 에지 | `Edge_System/yolov5/edge/`, `Edge_System/yolov5/requirements-edge.txt` |
| Unity | `unity-virtual-world/` |
| 도구·평가 | `tools/`, `eval/` |
| Android | `Client_System/` |

자기 영역 밖의 파일은 읽기만 한다.

## 1. 공통 상수

| 항목 | 값 |
|---|---|
| Django (로컬) | `http://127.0.0.1:8000` (에뮬레이터에서는 `http://10.0.2.2:8000`). 로컬 실행은 `export DJANGO_DEBUG=1` 필요(아니면 `DJANGO_SECRET_KEY` 필수). 이 Mac은 8000을 다른 컨테이너가 쓰므로 8010 사용 |
| Django (배포) | `https://<pa-username>.pythonanywhere.com` |
| MediaMTX RTSP | `rtsp://localhost:8554/<camera_id>` |
| Ollama | `http://127.0.0.1:11434` |
| 타임존 | `Asia/Seoul` (+09:00). 모든 시각은 ISO 8601 + 오프셋 (`2026-12-05T14:03:12.400+09:00`) |
| 좌표 | 월드 `x` = Unity x, `y` = Unity z (단위 m). 지도 위쪽 = +y(북). `yaw_deg` = Unity `eulerAngles.y` (0 = +y 방향, 90 = +x 방향) |
| 픽셀 | 원점 좌상단, x 오른쪽, y 아래. bbox = `[x1, y1, x2, y2]` (정수, 원본 영상 해상도 기준) |
| 카메라 기울기 | `pitch_deg` 양수 = 아래를 내려다봄 |
| 궤적 점 | 사람의 발 위치(지면) |

## 2. 인상착의 어휘 — `common/attributes.json`

- 필드: `gender, age_group, top_type, top_color, bottom_type, bottom_color, hat, bag, carry`
- 색 필드(`top_color`, `bottom_color`)는 `colors` 팔레트 13색 사용
- `hat`, `bag`, `carry`는 `"none"`이 정상 값(없음)
- VLM 출력에서는 각 필드에 `"unknown"`(안 보임/판단 불가) 허용. 정답·검색어에는 `"unknown"` 대신 `null`(미지정)
- 비슷한 값 부분 점수: `similarity` (대칭). 목격 값이 `unknown`이면 `similarity.unknown_score`(0.3)
- 속성 점수 가중치: `score_weights`
- 값마다 한글 표시 이름 `ko` (앱 스피너·칩, 에지 한국어 설명)

### 2.1 영어 정규 문장 — `common/sentence.py`
- 서버(검색어 → `query_text_en`)와 에지(VLM 속성 → `sentence_en`)는 **같은 함수 결과**여야 한다 (검색어 문장과 목격 문장이 같은 형식. 목격 문장은 표시용, 검색어 문장은 에지가 CLIP 텍스트 임베딩으로 바꿔 크롭 이미지와 비교).
- 두 쪽 모두 `common/sentence.py`를 자기 영역에 복사해 쓰고, `attributes.json`의 `sentence.test_vectors`로 테스트한다.
  - 서버: `Service_System/search/vocab/attributes.json` + `sentence.py` (배포 시 서버 폴더만 올라가므로 복사본 필요. 테스트에서 `common/`과 같은지 확인)
  - 에지: `Edge_System/yolov5/edge/`에서 `common/`을 직접 읽어도 됨 (로컬 실행)

## 3. 임베딩

| 항목 | 값 |
|---|---|
| 인코딩 | L2 정규화된 float32 벡터 → little-endian 바이트 → base64 문자열 |
| 차원 | `emb_dim` 필드로 같이 보냄 (기본 512) |
| 모델 식별자 | `emb_model` 문자열, 예: `open_clip:ViT-B-32:laion2b_s34b_b79k` |
| 규칙 | 서버는 같은 `emb_model`끼리만 비교. 다르면 그 기록은 외형 점수 0으로 처리 |

- `emb_image`: 베스트샷 크롭의 CLIP 이미지 임베딩 (외형). 목격 기록마다 임베딩은 이것 하나
- 검색어 임베딩: `query_text_en`의 CLIP 텍스트 임베딩 (에지가 search-job으로 계산). 서버는 cos(검색어, `emb_image`)로 외형 점수를 냄
- 목격 문장(`sentence_en`)의 텍스트 임베딩은 보내지 않음: 검색어 문장과 같은 속성 어휘로 만든 템플릿이라, 텍스트끼리 비교하면 속성 점수를 한 번 더 세는 것뿐 (`sentence_en` 자체는 표시용으로 계속 보냄)

## 4. 데이터셋 형식 (Unity → 에지·평가)

```
dataset/<scenario_id>/
├── manifest.json
├── cam01.mp4 … camNN.mp4      # H.264, yuv420p, 고정 fps
├── gt/cam01.jsonl …           # 프레임별 정답
├── tracks.json                # 인물별 궤적 + 카메라 등장 구간
└── map.png                    # 위에서 본 정사영 지도
```

### 4.1 `manifest.json`
```json
{
  "scenario_id": "S1",
  "seed": 42,
  "start_time": "2026-12-05T14:00:00+09:00",
  "duration_sec": 600,
  "fps": 15,
  "resolution": [1280, 720],
  "cameras": [
    {"id": "cam01", "name": "중앙공원 입구", "x": 12.5, "y": -40.0, "height_m": 3.5,
     "yaw_deg": 90.0, "pitch_deg": 30.0, "fov_deg": 65.0, "video": "cam01.mp4"}
  ],
  "places": [
    {"name": "중앙공원", "x": 0.0, "y": -50.0}
  ],
  "persons": [
    {"pid": "P01", "role": "target", "attributes": {"gender": "male", "age_group": "senior", "...": "..."}}
  ],
  "target": "P01",
  "map": {"image": "map.png", "origin_x": -80.0, "origin_y": 80.0, "px_per_m": 8.0,
          "width_px": 1280, "height_px": 1280}
}
```
- 지도 변환: `px = (x - origin_x) * px_per_m`, `py = (origin_y - y) * px_per_m` (origin = 지도 좌상단의 월드 좌표)
- `places`: Unity가 적는 지명 목록(`aliases` 포함). **서버·앱·평가는 읽지 않음** (수색의 마지막 위치 입력과 장소 API 삭제). 목격 장소는 카메라 `name`·좌표
- `fov_deg`는 세로 화각(Unity Camera.fieldOfView)

### 4.2 `gt/<cam>.jsonl` — 프레임마다 한 줄 (빈 프레임도 포함)
```json
{"f": 120, "t": "2026-12-05T14:00:08.000+09:00", "objs": [{"pid": "P07", "bbox": [412, 120, 498, 356], "vis": 0.92, "trunc": false}]}
```
- `f`: 0부터 시작하는 프레임 번호 = mp4의 프레임 번호와 1:1
- `t = start_time + f / fps`
- 기록 대상: 화면에 투영된 bbox 높이 ≥ 40px, `vis > 0`
- `vis`: 가시율 0~1 = (화면 안에 있고 가려지지 않은 샘플 점 수) / (전체 샘플 점 수). **화면 밖으로 나간 부분은 안 보이는 것으로 셈**
- `trunc`: bbox가 화면 경계에서 잘림 (bbox는 화면 안으로 clip한 값)
- bbox는 가려진 부분까지 포함한 **전신(amodal) 박스**를 화면 안으로 clip한 값. 얼마나 보이는지는 `vis`로 판단 (MOT17 GT와 같은 관례 — 검출과 맞출 때는 vis로 거름)
- 영상 인코딩: `-g {2*fps} -bf 0` (2초 키프레임, B-프레임 없음 — RTSP 중간 접속 시 디코딩 안정)

### 4.3 `tracks.json`
```json
{
  "fps": 15,
  "persons": {
    "P01": {
      "trajectory": [{"t_sec": 0.0, "x": 1.2, "y": -48.0}],
      "appearances": [{"cam": "cam03", "f_in": 120, "f_out": 410,
                       "t_in": "2026-12-05T14:00:08.000+09:00", "t_out": "2026-12-05T14:00:27.333+09:00"}]
    }
  }
}
```
- `trajectory`: 1Hz 샘플
- `appearances` 규칙: `vis ≥ 0.3` 그리고 bbox 높이 ≥ 40px인 프레임이 연속된 구간 → **먼저** 1초 미만 끊김을 이어 붙이고 → **그 다음** 0.5초 미만 구간을 버림
  - 끊김 이어 붙이기: 빠진 프레임 수 / fps < 1.0
  - 구간 버리기: (f_out − f_in + 1) / fps < 0.5
  - `t`는 밀리초까지 자름(Python `isoformat(timespec="milliseconds")`과 같음)
- 추가 항목 허용(소비자는 무시해도 됨): manifest의 `target_route`, `lighting` / 데이터셋 폴더의 `scenario.json`(사용한 시나리오 사본), `logs/`(렌더 로그), `INCOMPLETE.txt`(렌더가 중간에 멈춘 경우에만 존재 → 평가·에지는 이 파일이 있으면 거부)
- 정답 동선 = `appearances`를 `t_in` 순으로 정렬한 카메라 순서

## 5. REST API (서버)

### 5.1 공통
- 인증: `Authorization: Token <key>` (토큰 발급: `POST /api-token-auth/` `{"username","password"}` → `{"token"}`)
- 역할: Django Group `device`(에지) / `searcher`(수색자) / 관리자(`is_staff`). 관리자는 모든 권한
- 로컬 개발용 계정 생성: `python manage.py seed_demo` → `admin`, `edge1`(device), `searcher1`(searcher). 비밀번호는 환경변수 `DEMO_PASSWORD` (필수, 기본값 없음)
- 목록 응답: DRF 페이지네이션 `{"count", "next", "previous", "results"}` (`page`, `page_size` ≤ 100). 카메라처럼 작은 목록은 배열 그대로
- 이미지 URL은 절대 URL
- 에러: DRF 기본 형식 (`{"detail": "..."}` 또는 필드별 에러)
- JSON 필드를 multipart로 보낼 때는 JSON 문자열로 보냄 (`attributes`, `bbox`, `yolo_items`)

### 5.2 공통 객체

**Camera**
```json
{"id": "cam03", "name": "버스정류장 앞", "x": 40.0, "y": 10.0, "yaw_deg": 180.0, "fov_deg": 65.0, "active": true}
```

**Sighting**
```json
{
  "id": 123,
  "camera": {"id": "cam03", "name": "버스정류장 앞", "x": 40.0, "y": 10.0},
  "edge_id": "edge-1",
  "track_id": "edge-1:cam03:a3f2-57",
  "t_start": "2026-12-05T14:03:10.000+09:00",
  "t_end": "2026-12-05T14:03:18.400+09:00",
  "t_best": "2026-12-05T14:03:12.400+09:00",
  "frame_idx": 2886,
  "bbox": [412, 120, 498, 356],
  "attributes": {"gender": "male", "age_group": "senior", "top_type": "padding", "top_color": "gray",
                 "bottom_type": "pants", "bottom_color": "black", "hat": "none", "bag": "none", "carry": "cane"},
  "description_ko": "회색 패딩과 검정 바지를 입고 지팡이를 든 노년 남성",
  "sentence_en": "a photo of an elderly man wearing a gray padded jacket and black pants, carrying a cane.",
  "yolo_items": ["umbrella"],
  "quality": 0.81,
  "image_url": "http://127.0.0.1:8000/api/sightings/123/image/",
  "frame_image_url": "http://127.0.0.1:8000/api/sightings/123/frame/",
  "created_at": "2026-12-05T14:03:20.120+09:00"
}
```
(임베딩은 응답에 포함하지 않음)

- `image_url`/`frame_image_url`은 **인증이 필요한 서버 뷰** (Token 헤더 또는 로그인 세션, searcher·admin). CCTV 이미지는 공개 URL(`/media/...`)로 노출하지 않음 — 앱은 이미지 요청에도 `Authorization: Token` 헤더를 붙인다

**Candidate**
```json
{
  "id": 31, "case_id": 7, "rank": 1,
  "score": 0.81, "attr_score": 0.90, "emb_score": 0.71,
  "matched_attrs": {"gender": "match", "age_group": "match", "top_color": "match", "top_type": "partial",
                    "bottom_color": "match", "carry": "mismatch"},
  "num_sightings": 4,
  "rep_sighting": { "...Sighting..." },
  "last_sighting": { "...Sighting..." },
  "confirmed": false
}
```
- `matched_attrs` 값: `match`(1.0) / `partial`(0 < 점수 < 1) / `mismatch`(0) / `unknown`(목격 값이 unknown). 검색어에 지정된 필드만 포함

**Case**
```json
{
  "id": 7, "title": "중앙공원 어르신 실종", "status": "active", "emb_status": "ready",
  "query_attrs": {"gender": "male", "age_group": "senior", "top_type": "padding", "top_color": "gray",
                  "bottom_type": "pants", "bottom_color": "black", "hat": null, "bag": null, "carry": "cane"},
  "query_text_en": "a photo of an elderly man wearing a gray padded jacket and black pants, carrying a cane.",
  "missing_time": "2026-12-05T14:00:00+09:00",
  "created_at": "...", "closed_at": null,
  "candidates": [ { "...Candidate..." } ]
}
```
- `status`: `active`(진행 중) / `found`(이 사람 맞음으로 끝냄) / `closed`(찾지 못하고 끝냄). **끝난 수색(found·closed)은 읽기만** — rerank·close·confirm·임베딩 제출은 400
- `emb_status`: `pending`(에지가 검색어 임베딩을 아직 안 보냄 = 후보 없음, "임베딩 대기") / `ready`(임베딩을 받아 랭킹까지 끝남)
- 검색은 에지가 있어야 한다: 에지가 꺼져 있으면 수색은 시간이 지나도 `pending`이고 후보·알림이 없다. 에지가 다시 켜지면 `GET /api/search-jobs/`로 기다리던 수색을 가져가 임베딩을 보내고, 서버는 그때 랭킹한다
- **Candidate** `confirmed`: "이 사람 맞음"으로 고른 후보(수색당 최대 1명). 끝난 수색에서 누가 실종자였는지 보여 줌

### 5.3 엔드포인트

| 메서드 | 경로 | 권한 | 요청 | 응답 |
|---|---|---|---|---|
| POST | `/api-token-auth/` | 모두 | `{"username","password"}` | `{"token"}` |
| GET | `/api/me/` | 로그인 | — | `{"username": "searcher1", "role": "searcher"}` (`device`/`searcher`/`admin`) |
| GET | `/api/vocab/` | 모두 | — | `attributes.json` 내용 그대로 |
| GET | `/api/cameras/` | 로그인 | — | `[Camera]` |
| POST | `/api/cameras/bulk/` | 관리자 | `{"cameras": [Camera]}` (id 기준 upsert) | `{"created": n, "updated": m}` |
| GET | `/api/map/` | 로그인 | — | `{"image_url","origin_x","origin_y","px_per_m","width_px","height_px","cameras":[Camera]}` |
| POST | `/api/map/` | 관리자 | multipart `image`, `origin_x`, `origin_y`, `px_per_m` | 위와 같음 |
| POST | `/api/sightings/` | device | 5.4 참고 | 201 `Sighting` (같은 `edge_id`+`track_id`가 이미 있으면 200 + 갱신된 기록 — 재전송·긴 트랙 모두, 5.4 아래 참고) |
| GET | `/api/sightings/` | searcher | `?camera=cam03&edge_id=edge-eval&from=<iso>&to=<iso>&page=&page_size=` | 페이지네이션 `[Sighting]` (t_best 오름차순) |
| GET | `/api/sightings/{id}/` | searcher | — | `Sighting` |
| GET | `/api/cases/` | searcher | `?status=active` (쉼표로 여러 개: `?status=found,closed`) | 페이지네이션 `[Case]` (candidates 제외) |
| POST | `/api/cases/` | searcher | `{"title","query_attrs","missing_time"}` (앱 수색 폼) | 201 `Case` (`emb_status: pending`, 후보 없음) |
| GET | `/api/cases/{id}/` | searcher | — | `Case` (candidates 포함) |
| POST | `/api/cases/{id}/rerank/` | searcher | — | `Case` (그 사이 새로 들어온 목격까지 반영해 다시 랭킹. 검색어 임베딩이 없으면 400) |
| POST | `/api/cases/{id}/close/` | searcher | — (본문은 보지 않음) | `Case` (`status: closed` = 찾지 못하고 끝냄) |
| GET | `/api/search-jobs/` | device | `?status=pending` | `[{"id": 7, "query_text_en": "...", "created_at": "..."}]` (id = case id) |
| POST | `/api/search-jobs/{id}/embedding/` | device | `{"emb": "<base64>", "emb_model": "...", "emb_dim": 512}` | `{"emb_status": "ready", "num_candidates": 5}` (받자마자 랭킹) |
| GET | `/api/candidates/{id}/route/` | searcher | — | 5.5 참고 |
| POST | `/api/candidates/{id}/confirm/` | searcher | — | `Case` ("이 사람 맞음": 이 후보 `confirmed=true`·나머지 false, `status: found`, `closed_at`) |
| GET | `/api/alerts/` | searcher | `?since_id=<int>` (진행 중인 내 수색 전체) | `[Alert]` (id 오름차순) |
| POST | `/api/alerts/{id}/seen/` | searcher | — | `Alert` |
| (기존) | `/api_root/Post/` | — | 중간 프로젝트 API | 호환 유지 |

`Alert`: `{"id": 5, "case_id": 7, "candidate_id": 31, "case_title": "...", "score": 0.80, "sighting": Sighting, "created_at": "...", "seen": false}` (`candidate_id` = 그 기록이 들어간 후보, "다시 검색"으로 빠졌으면 `null`)

- 응답 세부 규칙
  - 수색(Case)·후보·알림은 **만든 사람과 관리자만** 조회·수정(rerank, close, confirm) 가능. 다른 searcher의 수색은 목록에 안 보이고 접근 시 404
  - 점수: 목격 기록마다 `S = W_ATTR·속성 + W_IMG·외형` (0~1 절대값, 값은 서버 `settings.SEARCH_CONFIG`). 외형 = cos(검색어, 크롭 이미지)를 고정 구간 `[COS_LO, COS_HI]`로 0~1로 바꾼 값(밖은 자름). 검색어에 지정한 속성이 하나도 없으면 S = 외형
  - Candidate: `score` = 묶음 최고 S, `attr_score`·`emb_score` = 그 기록의 속성·외형 점수
  - 후보 최소 점수: 묶음 최고 S가 `MIN_SCORE` 미만이면 후보에서 뺀다. `emb_status`가 `ready`인데 `candidates`가 빈 배열이면 = **"유사 후보 없음"** (앱은 그렇게 표시). `pending`이면 아직 랭킹 전("임베딩 대기")
  - 후보 수 상한은 없다: 최고 S ≥ `MIN_SCORE`인 묶음을 전부 점수순(`rank`)으로 준다
  - 새 목격 → 후보 배정: 진행 중이고 검색어 임베딩이 있는(`ready`) 수색마다, 후보 범위 안이고 S ≥ `MIN_SCORE`면 점수 높은 후보부터 같은 사람 규칙(랭킹과 같음)으로 붙여 보고, 붙을 후보가 없으면 새 후보를 만든다. 순위는 점수순으로 다시 매긴다. "다시 검색"(rerank)은 처음부터 다시 묶는다
  - 새 목격 알림: 위 배정과 함께, 그 기록의 S ≥ `ALERT_SCORE`면 알림. Alert `score` = S. `ALERT_SCORE` ≥ `MIN_SCORE`라 알림이 온 기록은 항상 후보 목록에 있다. 끝난 수색에는 새 알림이 생기지 않고 목록에도 안 나옴
  - 같은 사람 규칙(묶기·배정 공통): 묶음 평균 사진과 코사인 ≥ `SAME_PERSON_COS`, 묶음의 모든 기록과 VLM 속성 일치도 ≥ `SAME_PERSON_ATTR`, 모든 기록과 이동 가능(같은 카메라에서 시간이 겹치는 두 트랙은 다른 사람, 다른 카메라는 거리 ≤ `V_MAX`·`V_SLACK`·두 트랙 사이 빈 시간 + `D_SLACK_M`)
  - `GET /api/me/`: 그룹이 없는 로그인 사용자는 `role: null`
  - `GET /api/map/`: 지도가 아직 없으면 404
  - `POST /api/cases/`: `query_attrs`만 필수(`title`은 선택). 정의 안 된 필드(옛 앱의 `last_x`·`last_y`·`radius_m` 등)는 무시
  - 후보 범위(랭킹·알림 공통) = **시간 조건만**: `t_best ≥ missing_time − TIME_MARGIN_MIN`(30분). `missing_time`이 없으면 모든 기록. 마지막 위치·수색 반경은 없음
  - `POST /api/candidates/{id}/confirm/`("이 사람 맞음") = 그 후보를 실종자로 표시하고 수색을 발견으로 끝냄. 동선은 검색 때 그대로(기록을 더하지 않음)
  - `POST /api/cases/{id}/close/` = 찾지 못하고 끝냄(`closed`). `found`는 confirm으로만
  - 끝난 수색에 rerank·close·confirm·임베딩 제출 → 400 `{"detail": "이미 끝난 수색입니다 …"}`. 검색어 임베딩이 없는 수색에 rerank → 400 `{"detail": "검색어 임베딩이 아직 없습니다 …"}`
  - 어휘에 없는 속성 값, 등록 안 된 `camera_id`는 400
- 평가용 에지 실행은 `edge_id`를 시연용과 다르게 준다 (예: 파일 모드 평가 `edge-eval-S1`, RTSP 시연 `edge-1`). 파일 모드 시각은 시나리오 시각(2026-12-05 14:00~)이라 시연 기록과 섞일 수 있으므로 평가는 `edge_id`로 거른다.
- 평가 실행 사이 초기화: `python manage.py clear_sightings [--edge-id <id>] [--with-cases]` (목격 기록·이미지 삭제, 옵션으로 수색 사건·후보·알림까지)

### 5.4 `POST /api/sightings/` (multipart/form-data)

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `camera_id` | str | ✅ | `cam03` (서버에 등록된 카메라) |
| `edge_id` | str | ✅ | `edge-1` |
| `track_id` | str | ✅ | `{edge_id}:{camera_id}:{run_id}-{n}` 예: `edge-1:cam03:a3f2-57`. `run_id`는 에지 실행마다 새로 정함(재시작해도 이전 실행의 트랙과 겹치지 않게). 서버의 중복 판단 기준 |
| `t_start`, `t_end`, `t_best` | ISO 8601 | ✅ | |
| `frame_idx` | int | | 파일 모드에서 베스트샷 프레임 번호 (평가용) |
| `frame_w`, `frame_h` | int | ✅ | 원본 프레임 크기 |
| `bbox` | JSON str | ✅ | `[x1,y1,x2,y2]` 원본 프레임 기준 |
| `attributes` | JSON str | ✅ | 9개 필드, 값은 어휘 또는 `"unknown"` |
| `description_ko` | str | | 한 줄 한국어 설명 (에지는 속성으로 만든 템플릿 문장) |
| `sentence_en` | str | ✅ | `build_sentence(attributes)` |
| `yolo_items` | JSON str | | `["backpack","handbag","umbrella","suitcase"]` 중 사람과 겹친 것 |
| `quality` | float | | 베스트샷 점수 0~1 |
| `emb_image` | base64 str | ✅ | §3 (크롭 이미지 임베딩) |
| `emb_model` | str | ✅ | |
| `emb_dim` | int | ✅ | |
| `image` | file (jpg) | ✅ | 크롭, 세로 256px |
| `frame_image` | file (jpg) | ✅ | 전체 프레임, 가로 640px, bbox 그려진 것 |

옛 필드 `client_uid`, `emb_text`는 보내도 서버가 무시한다 (모르는 필드).

**긴 트랙 = 같은 `track_id` 재전송 (upsert)**
- 에지는 트랙이 `max_track_sec`(20초)을 넘으면 중간에 한 번 보내고, 트랙 종료 때 품질이 10% 이상 좋아졌으면 같은 `track_id`로 다시 보낸다.
- 서버는 `(edge_id, track_id)`가 이미 있으면 새 기록을 만들지 않고 갱신: `t_start`=min, `t_end`=max. 새 `quality`가 더 높으면 베스트샷 관련 필드(`t_best`, `frame_idx`, `bbox`, `attributes`, `description_ko`, `sentence_en`, `yolo_items`, `quality`, 이미지 임베딩, 이미지 2장)를 교체(옛 이미지 파일 삭제). 응답 200 + 갱신된 `Sighting`(id 유지).
- 네트워크 재전송(응답을 못 받고 다시 보냄)도 같은 `track_id`라 같은 규칙으로 처리 → 중복 기록이 생기지 않음.
- 갱신 후 진행 중 수색과 다시 매칭(이미 후보에 있으면 그 후보의 점수만 갱신)하되, 같은 (수색, 목격 기록) 알림은 한 번만.
- 결과: 한 트랙 = 서버 목격 기록 1개 (평가 중복률, 앱 타임라인 모두 깔끔)

**속성 출처**: `bag`, `carry`는 VLM이 `unknown`이라고 하면 에지가 그 사람과 겹친 YOLO 물체(`yolo_items`)로 채울 수 있다 (backpack→backpack, handbag→handbag, suitcase→suitcase, umbrella→carry umbrella).

### 5.5 Route
```json
{
  "candidate_id": 31, "case_id": 7,
  "points": [
    {"t": "2026-12-05T14:01:05.000+09:00", "camera_id": "cam03", "x": 40.0, "y": 10.0,
     "sighting": { "...Sighting..." }}
  ]
}
```
- `points`는 `t`(= sighting.t_best) 오름차순

## 6. 에지 지표 — `edge_metrics.jsonl` (10초마다 카메라별 한 줄)
```json
{"ts": "2026-12-05T14:03:20+09:00", "edge_id": "edge-1", "cam": "cam03", "mode": "rtsp",
 "frames_read": 150, "frames_detected": 50, "proc_fps": 4.9, "lag_sec": 0.2,
 "tracks_started": 3, "sightings_sent": 2, "vlm_calls": 2, "vlm_avg_sec": 2.1,
 "queue_crops": 0, "crops_dropped": 0, "upload_failed": 0}
```
- `frames_read`/`frames_detected`/`vlm_calls`/`sightings_sent`는 해당 10초 구간의 개수
- `in_fps` = frames_read / 구간 초 (입력 프레임 속도), `proc_fps` = frames_detected / 구간 초 (YOLO까지 처리한 프레임 속도, 설정 detect fps가 상한). 실시간 여부: 파일 모드는 `lag_sec`가 계속 늘어나는지(기울기). RTSP 모드는 최신 프레임만 남기므로 `lag_sec`가 늘지 않음 → `proc_fps`가 설정 detect fps보다 낮거나, 크롭 큐가 밀리면(`crops_dropped` > 0 또는 `queue_crops`가 계속 늘어남) 실시간 아님 (VLM은 크롭당 약 10초이고 모든 카메라가 같이 쓰므로 검출보다 AI 큐가 먼저 참)
- `lag_sec`: **양수 = 처리가 영상보다 늦음**. 파일 모드 = (처리 시작 후 경과 시간 − 현재 처리 중인 프레임의 영상 시각), RTSP 모드 = 처리 완료 시각 − 프레임 수신 시각
- `queue_crops`: 크롭 큐(VLM 대기) 길이. 큐는 에지에 하나라서 모든 카메라 줄에 같은 값
- 추가 필드 허용: `crops_dropped`(RTSP에서 크롭 큐가 차서 버린 크롭), `upload_failed`(재시도 후에도 업로드 못 하고 포기한 기록). 소비자는 모르는 필드를 무시할 것

## 7. 시나리오 시연 시각
- 파일 모드(평가): 목격 시각 = `manifest.start_time + frame_idx / fps`
- RTSP 모드(시연): 목격 시각 = 에지가 프레임을 받은 실제 시각
