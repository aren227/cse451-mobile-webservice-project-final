# eval/ — 정량 평가

서버 목격 기록·검색 결과 + 에지 지표를 Unity 정답(GT)과 비교해 `report.md` + 차트 + `metrics.json`을 만든다.

## 설치

```bash
uv venv --python 3.12 eval/.venv
uv pip install --python eval/.venv/bin/python -r eval/requirements.txt
```

모든 명령은 **레포 루트에서** 실행한다 (`python -m eval.…`).

## 실행

`--edge-id <평가용 에지 실행 id>` 또는 `--all-edges` 중 하나는 **필수** (데모 기록 `demo-5578`·시연 기록이 섞이지 않게).
평가 전 서버 초기화: `DJANGO_DEBUG=1 python manage.py clear_sightings --edge-id <id>` (로컬; 검색은 서버 전체 목격을 대상으로 하므로 다른 기록은 지우는 게 안전).
수색(Case)은 만든 사람만 조회·종료할 수 있으므로 평가는 자기 searcher 계정으로 만든 수색만 읽고 닫는다 (같은 `ApiClient` 토큰 사용).

```bash
# 서버 기준 전체 평가 (파일 모드로 처리한 데이터셋, 에지 edge_id=edge-eval-S1)
#   edge_metrics 경로: Edge_System/yolov5/runs/edge/…
eval/.venv/bin/python -m eval.run --dataset dataset/S1 --edge-id edge-eval-S1 --server http://127.0.0.1:8010 \
    --edge-metrics Edge_System/yolov5/runs/edge/edge_metrics.jsonl

# 검색 없이 (검출·속성만), 카메라 1대만 (다른 카메라 등장은 놓침으로 안 셈)
eval/.venv/bin/python -m eval.run --dataset dataset/S1 --edge-id edge-eval-S1 --cams cam01 --skip-search

# 처리 가능 피드 수: 카메라 수를 바꿔 돌린 RTSP 실행들의 edge_metrics 를 여러 개 넘김 (에지 detect_fps 와 맞출 것)
eval/.venv/bin/python -m eval.run --dataset dataset/S1 --edge-id edge-eval-S1 --skip-search --detect-fps 5 \
    --edge-metrics runs/em_1cam.jsonl runs/em_2cam.jsonl runs/em_4cam.jsonl runs/em_8cam.jsonl

# 오프라인 (서버 없이): 가짜 목격 + 가짜 에지 지표
eval/.venv/bin/python -m eval.fake_sightings --dataset dataset/FAKE --out eval/out/FAKE/fake_sightings.json --edge-runs eval/out/FAKE/edge
eval/.venv/bin/python -m eval.run --dataset dataset/FAKE --edge-id edge-1 --sightings-file eval/out/FAKE/fake_sightings.json --skip-search \
    --edge-metrics eval/out/FAKE/edge/edge_metrics_{1,2,4,8}cam.jsonl
# 검색 지표 경로까지 (가짜 API, 리포트에 MOCK 표시 — 실제 성능 아님)
eval/.venv/bin/python -m eval.run --dataset dataset/FAKE --edge-id edge-1 --sightings-file eval/out/FAKE/fake_sightings.json --mock-search --out eval/out/FAKE_mock
```

### 기본 시스템(중간 코드) 게시물 측정

중간 코드 `detect.py` + `changedetection.py`를 수정 없이 돌리고 `ChangeDetection.add/send`를 감싸 게시물마다 프레임 번호를 기록한다.
**중간 코드 venv(torch)** 로 실행 (`Edge_System/yolov5/.venv`):

```bash
Edge_System/yolov5/.venv/bin/python -m eval.baseline --dataset dataset/S1 --cam cam01 [--device mps]   # GT 비교
Edge_System/yolov5/.venv/bin/python -m eval.baseline --video my_walk.mp4                               # 실제 영상: 개수만
BLOG_USERNAME=… BLOG_PASSWORD=… Edge_System/yolov5/.venv/bin/python -m eval.baseline --dataset dataset/S1 --cam cam01 \
    --post http://127.0.0.1:8010       # 로컬 서버 /api_root/Post/ 에도 실제 게시 (기본은 요청 안 보내고 기록만)
```

출력 `eval/out/<데이터셋>/baseline_<cam>/baseline.md|json`: 게시물 수, 분당 게시물, 클래스별 게시, 포착 인물 수, 놓친 인물,
중복 게시(이미 찍힌 인물만), 인물 없는 게시물, 등장 시작 때 이미 person 검출 중이라 게시될 수 없던 등장 수, 타깃이 처음 찍힌 게시물 번호.
포착 판정 = 게시 프레임의 YOLO person 박스(`--save-txt` 라벨)와 GT 박스 IoU ≥ 0.5. 같은 입력으로 우리 시스템은 `eval.run --cams cam01`.

서버 기본값은 계약의 `http://127.0.0.1:8000`이지만 이 Mac은 8000을 다른 컨테이너가 쓰므로 `--server http://127.0.0.1:8010`을 준다.

인증: `SEARCHER_TOKEN`이 있으면 그대로, 없으면 `SEARCHER_USERNAME`/`SEARCHER_PASSWORD`(아이디 기본 `searcher1`, 비밀번호는 없으면 `DEMO_PASSWORD`, 기본값 없음)로 `POST /api-token-auth/`.

주요 옵션: `--edge-id`/`--all-edges`(필수), `--cams cam01,cam02`, `--iou 0.5`, `--frame-tol 2`, `--appear-tol 1.0`(초),
`--no-time-filter`, `--persons P01,P02`, `--keep-cases`,
에지 판정 `--detect-fps 5`, `--fps-ratio 0.9`, `--queue-slope-thr 0.02`, `--slope-thr 0.02`, `--lag-thr 5`, `--min-rows 3`, `--warmup 0`.

출력: `eval/out/<dataset 이름>/` — `report.md`, `metrics.json`, `matches.json`(목격별 pid·IoU·등장 구간), `sightings.json`(서버에서 받은 경우), `charts/*.png`.

## 모듈

| 모듈 | 내용 |
|---|---|
| `api.py` | REST 클라이언트 (토큰, DRF 페이지네이션, cases/route/close) |
| `export.py` | `GET /api/sightings/` 전체 → JSON (`python -m eval.export --out …`) |
| `dataset.py` | manifest / gt jsonl / tracks.json 로더 (`INCOMPLETE.txt` 있으면 거부, `--cams` 카메라 제한). GT 속성의 navy·brown 은 black, jeans 는 pants 로 읽음 (`attributes.json` `merged_colors`·`merged_values`) |
| `match_gt.py` | 목격 ↔ GT: 같은 카메라·`frame_idx`에서 IoU 최대 인물, IoU ≥ 0.5 → pid. 그 프레임 줄이 없으면 ±2 안 가장 가까운 프레임. `frame_idx`가 없으면 `t_best`로 계산. 데이터셋 카메라·시나리오 시간(±5초)·edge_id 필터 |
| `detection.py` | 등장 검출률, 등장당 목격 수(중복률), 비매칭 비율 |
| `attributes.py` | 필드별 정확도·unknown 비율, 혼동 행렬 |
| `search.py` | 인물별 수색 생성(응답의 후보) → Top-1/Top-5, 동선 정밀도/재현율, 카메라 순서 정규화 편집거리, 응답 시간 |
| `edge.py` | edge_metrics 요약, 최대 실시간 피드 수 (`python -m eval.edge summary|maxfeeds …`) |
| `report.py` | report.md + matplotlib 차트 |
| `fake_sightings.py` | 테스트·오프라인용 가짜 목격(누락·중복·bbox 잡음·속성 오류·오검출) / 가짜 edge_metrics |
| `mock_api.py` | 서버 없이 검색 지표 로직을 돌리는 가짜 API (속성 점수 = 지정한 필드 중 값이 같은 필드 비율) |
| `baseline.py` | §17.4 기본 시스템(중간 코드) 게시물 측정 (중간 코드 venv 로 실행) |

## 지표 정의

- **등장 검출률**: `tracks.json` 등장 구간 중, 같은 pid·카메라로 매칭된 목격의 frame 이 구간 안(±`--appear-tol`초)에 1개 이상 있는 비율
- **등장당 목격 수**: 검출된 등장 하나에 붙은 목격 수 평균 (1 = Change Detection 이상적). 히스토그램도 출력
- **비매칭 비율**: IoU ≥ 0.5 인 GT 가 없는 목격 / 전체 (오검출·bbox 불량)
- **속성 정확도**: 매칭된 목격의 `attributes` vs 그 인물 GT. 정확도 = 정답/(정답+오답+어휘 밖), `unknown`은 따로(비율), GT 가 null 인 필드는 제외. 완전 일치만 정답 (부분 점수 없음). 어휘에서 뺀 색(navy·brown)은 GT·목격 모두 읽을 때 black 으로 바꿔 비교 (`dataset.py`, `run.py`). 색 필드 혼동 행렬 차트
- **검색**: 인물마다 GT 속성을 `query_attrs`로 `POST /api/cases/` (missing_time = 시나리오 시작. 서버 후보 범위는 시간 조건만) → 서버가 만들면서 바로 속성 점수로 순위를 매기므로 **응답의 `candidates`로 평가** (기다림·폴링 없음, 응답에 후보가 없으면 `GET /api/cases/{id}/` 한 번). 상위 5 후보마다 `GET /api/candidates/{id}/route/`
  - 후보 pid = 동선 목격의 과반(> 50%)이 매칭된 pid
  - Top-1 / Top-5 = 정답 후보의 순위
  - 동선 정밀도 = 정답 후보 동선 중 그 pid 목격 비율, 재현율 = 그 pid 로 매칭된 전체 목격 중 동선에 포함된 비율
  - 편집거리 = 후보 동선 카메라 순서 vs GT 등장 카메라 순서 (연속 중복 제거) 레벤슈타인 / 긴 쪽 길이
  - 응답 시간 = POST 부터 후보를 받을 때까지 (초, 서버 랭킹 포함)
  - 끝나면 수색을 `close`(찾지 못하고 종료, `--keep-cases`로 유지)
  - 집계: 오류 난 인물은 **놓침으로 분모에 포함**, 후보가 비면(유사 후보 없음) 놓침. GT 등장이 없는 인물만 제외
  - 해석 주의(리포트에도 적힘): 검색어 = GT 속성 전부 → **상한값**. 한 인물이 여러 후보로 쪼개지면 가장 높은 조각 하나만 인정
- **에지**: VLM 호출 / 처리 프레임(`frames_detected`), VLM 호출 / 읽은 프레임(`frames_read`), (데이터셋이 있으면) VLM 호출 / 영상 전체 프레임, 카메라별 proc_fps·lag
- **실시간 판정** (계약 §6, 카메라별):
  - RTSP: 평균 `proc_fps` ≥ `--fps-ratio` × `--detect-fps` (최신 프레임만 남기므로 과부하여도 lag 는 안 늘어남)
    그리고 크롭 큐가 안 밀림: `crops_dropped` = 0, `queue_crops` 시간 기울기(선형회귀) ≤ `--queue-slope-thr`(기본 0.02개/s).
    VLM 은 크롭당 약 10초이고 모든 카메라가 하나를 같이 써서(분당 약 6개) 검출보다 AI 큐가 먼저 찬다
  - 파일 모드: `lag_sec` 시간 기울기(선형회귀) ≤ `--slope-thr`, 마지막 lag ≤ `--lag-thr`
  - 행이 `--min-rows`(3) 미만이면 **판정 불가** (실시간으로 치지 않음)
- **최대 실시간 피드 수**: 실행(파일 1개 = 카메라 N대) 중 판정된 것만, 처음 실패한 N 미만에서 통과한 최대 N

## 테스트

```bash
eval/.venv/bin/python -m pytest eval/tests -q
```

서버 없이 동작: match_gt / 검출 / 속성 / 편집거리 / 검색 로직(가짜 API, 가짜 시계) / API 페이지네이션(가짜 세션) / 에지 지표 / 오프라인 E2E.
`tools/make_fake_dataset.py --no-video`로 만든 데이터셋을 픽스처로 쓴다.
