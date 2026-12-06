# 에지 시스템 (`Edge_System/yolov5/edge/`)

CCTV 영상(파일 또는 RTSP) → YOLOv5 사람·소지품 검출 → 카메라별 추적 → 트랙 시작/종료(Change Detection)
→ 트랙마다 베스트샷 1장 → VLM 속성(Ollama) + CLIP 이미지 임베딩 → 서버 업로드 (`POST /api/sightings/`).
검색어 임베딩 작업(`/api/search-jobs/`)도 여기서 처리한다. 형식은 `common/contracts.md` 기준.

```
FrameSource ×N (스레드) → 검출 루프(카메라 배치 YOLOv5, MPS) → 카메라별 Tracker → 이벤트·베스트샷
  → 크롭 큐(품질 높은 것부터 꺼냄, RTSP는 넘치면 가장 낮은 것 버림) → AI 워커(VLM + CLIP → 업로드, 짧게 재시도)
SearchJobWorker (2초 폴링, CLIP 텍스트 인코더 공유) / Metrics (10초마다 edge_metrics.jsonl)
```

| 파일 | 역할 |
|---|---|
| `run.py` | 진입점, 워커 구성·종료 처리 |
| `sources.py` | `FileSource`(정확한 frame_idx, 최대 속도·역압) / `RtspSource`(최신 프레임만 유지, 자동 재연결) |
| `detector.py` | 로컬 레포 `DetectMultiBackend`로 yolov5s 배치 추론 (person, backpack, umbrella, handbag, suitcase) |
| `tracker.py` | IoU + 등속 예측, ByteTrack식 2단계 매칭. 3프레임 연속 → 시작, 1.5초 안 보임 → 종료 |
| `events.py` | 트랙 시작/종료 이벤트, 업로드 조건(≥1초, 최대 높이 ≥80px), 20초 넘는 트랙 중간 전송 |
| `bestshot.py` | 품질 점수(크기×conf×완전성×(1−겹침)), 트랙별 최고 1장(F3, `events.shot_policy: first`면 첫 프레임 = 적용 전 비교용), 크롭(10% 여유, 세로 256)·프레임(가로 640, bbox) |
| `attributes.py` | `OllamaVLM`(JSON 스키마 enum 강제, temperature 0) / `NullVLM`(VLM 없이) — 같은 메서드 `extract`·`check` |
| `embedder.py` | open_clip ViT-B-32 임베딩(이미지 = 크롭 외형, 텍스트 = search-job 검색어), base64 float32 LE |
| `ai_worker.py` | 크롭 큐(`CropQueue`, 품질 높은 것부터) + AI 워커 스레드(VLM·CLIP·multipart 필드·업로드) |
| `uploader.py` | 토큰 인증 클라이언트(`ApiClient`) + `post_sighting`(`POST /api/sightings/`, 1·2·4초 재시도) |
| `search_jobs.py` | 검색어 → CLIP 텍스트 임베딩 → `POST /api/search-jobs/{id}/embedding/` |
| `metrics.py` | contracts §6 지표 |
| `vocab.py` | `common/attributes.json` + `common/sentence.py` 직접 사용 |
| `bench_vlm.py` | VLM 모델 비교 (필드별 정확도·지연시간) |
| `tests/` | 단위 테스트, 서버 스텁, 합성 테스트 영상 생성기 |

## 설치

```bash
cd Edge_System/yolov5
uv venv --python 3.12 .venv
VIRTUAL_ENV=.venv uv pip install -r requirements.txt -r requirements-edge.txt

brew install ollama
ollama serve &                        # 또는 brew services start ollama
ollama pull qwen3-vl:4b-instruct      # 기본 VLM (3.3GB)
```
CLIP 가중치(약 600MB)는 첫 실행 때 Hugging Face에서 자동으로 받는다.

## 실행

```bash
cd Edge_System/yolov5
cp edge/config.example.yaml edge/config.yaml     # config.yaml은 gitignore
EDGE_PASSWORD=<device 계정 비밀번호> .venv/bin/python -m edge.run --config edge/config.yaml
```
- 시작할 때 서버 로그인과 Ollama 모델을 먼저 확인한다. 서버 꺼짐·비밀번호 오류·권한 없음(401/403)·Ollama 꺼짐·
  모델 없음은 바로 종료하며 이유를 출력한다 (`server.enabled: false`면 서버 확인 없이 로그만).
- `track_id = {edge_id}:{camera_id}:{run_id}-{n}` (예: `edge-1:cam03:a3f2-57`). `run_id`는 실행마다 새로 정하는 4자리 hex로
  시작 로그에 찍힌다 → 에지를 재시작해도 이전 실행의 트랙과 겹치지 않음 (contracts §5.4).
  서버는 `(edge_id, track_id)`로 중복을 판단한다 → 재전송·20초 중간 전송은 같은 기록 갱신(200). 따로 보내는 중복 방지 키는 없음.
- 목격 기록마다 임베딩은 크롭 이미지 임베딩(`emb_image`) 하나. 속성 문장(`sentence_en`)은 표시용으로만 보내고 텍스트 임베딩은 만들지 않는다
  (검색어 문장과 같은 어휘의 템플릿이라 텍스트끼리 비교하면 서버 속성 점수와 같은 정보).
- 로그 줄은 모두 `날짜 시각 레벨 모듈: 내용` 형식. 업로드 로그에 `track_id`와 서버 `sighting_id`가 함께 나온다.

| 옵션 | 설명 |
|---|---|
| `--edge-id edge-eval-S1` | 설정의 `edge_id` 덮어쓰기. **평가 실행은 시연(`edge-1`)과 다른 id**를 쓴다 (contracts §5.3) |
| `--cameras cam01,cam02` | 이 에지가 맡을 카메라만 (에지 여러 대로 나눌 때) |
| `--max-sec 120` | 일정 시간 후 종료 (처리량 측정) |
| `--linger 10` | 파일 처리 후 search-job 워커를 더 유지 |
| `--show` | 미리보기 창: 검출 박스(클래스·conf), 확정 트랙(`track_id`), 카메라 id·시각·프레임 번호. 창에서 `q`로 종료 |
| `--all-classes` | COCO 80클래스 전부 검출·표시하고, 카메라별 검출 클래스 구성이 바뀔 때 로그 (요구조건 1-2 증빙). 추적·업로드는 그대로 사람만 |

### 파일 모드 (평가)
- `mode: file`, `manifest: ../../dataset/S1/manifest.json`. `cameras`를 비우면 manifest의 모든 카메라.
- 목격 시각 = `start_time + frame_idx / fps`, 업로드에 `frame_idx` 포함 (contracts §7).
- 최대 속도로 모든 샘플 프레임 처리(검출이 밀리면 읽기를 멈춤), 크롭도 버리지 않음 → 평가용. 실시간 시험은 RTSP 모드로.
- 영상이 끝나면 크롭 큐(VLM·업로드)가 빌 때까지 시간 제한 없이 기다린다 (10초마다 남은 개수 로그). 중간에 Ctrl+C로
  끊으면 버린 크롭 개수를 경고한다.

### RTSP 모드 (시연)
```bash
tools/stream_feeds.sh S1          # MediaMTX + ffmpeg 반복 재생
```
```yaml
mode: rtsp
cameras:
  - {id: cam01, source: rtsp://localhost:8554/cam01}
```
- 목격 시각 = 프레임을 받은 실제 시각, `frame_idx` 없음. 읽기 스레드가 최신 프레임만 유지하고 `detect_fps`(기본 5)로 샘플링.
- 크롭 큐는 `ai.queue_size`(기본 32)까지. 넘치면 품질이 가장 낮은 크롭을 버리고 `crops_dropped`로 센다.
  종료 때는 크롭 큐를 `drain_timeout`(기본 300초)까지만 기다린다.

### 환경 변수
| 이름 | 기본값 | 설명 |
|---|---|---|
| `EDGE_PASSWORD` | (없음, **필수**) | 서버 device 계정 비밀번호 (`POST /api-token-auth/`). 공개 레포라 기본값을 두지 않음 |
| `EDGE_USERNAME` | `edge1` | 서버 device 계정 이름 |
| `OPENCV_FFMPEG_CAPTURE_OPTIONS` | `rtsp_transport;tcp` | RTSP 수신 옵션 |

### 출력
- 업로드 실패: 연결 오류·5xx·408·429는 1·2·4초 쉬고 다시 보냄(최대 3번). 그래도 안 되거나 그 밖의 4xx(거부)면
  에러 로그를 남기고 포기 → `upload_failed`로 센다. 401·403(계정·권한)은 에지를 멈춤.
- 지표: `runs/edge/edge_metrics.jsonl` (contracts §6 + `in_fps`, 추가 `crops_dropped`, `upload_failed`).
  `lag_sec`는 양수 = 실시간보다 늦음 (파일: 경과 시간 − 영상 시각, RTSP: 처리 완료 − 수신).

## 테스트

```bash
cd Edge_System/yolov5
.venv/bin/python -m pytest edge/tests -q                         # 단위 테스트 (모델 불필요)

# E2E: 합성 영상 + 서버 스텁 (실제 Django 없이)
.venv/bin/python -m edge.tests.make_test_clip --out /tmp/edge_test
export EDGE_PASSWORD=stub-pass                                    # 스텁도 같은 값을 씀
.venv/bin/python -m edge.tests.stub_server --port 8765 --cameras cam01,cam02 --save /tmp/edge_test/recv \
    --job "a photo of a young man wearing a beige jacket and blue jeans." --job-after-sightings 8 &
# config: manifest=/tmp/edge_test/manifest.json, server.host=http://127.0.0.1:8765
.venv/bin/python -m edge.run --config <위 설정> --linger 5
```
스텁은 contracts §5.4 필드를 모두 검사하고 같은 `(edge_id, track_id)`는 200으로 돌려준다 (track_id 형식, ISO+09:00, t_start≤t_best≤t_end, bbox 범위,
9개 속성·어휘, `sentence_en == build_sentence(attributes)`, 임베딩 차원·L2 정규화, 크롭 세로 256 / 프레임 가로 640).
`--fail-first N`으로 처음 N번을 503으로 돌려 재시도를 확인할 수 있다 (N이 4 이상이면 그 기록은 포기).

## VLM 비교 (`bench_vlm.py`)

```bash
.venv/bin/python -m edge.bench_vlm --crops <크롭 폴더> --labels labels.json \
    --models qwen3-vl:4b-instruct,qwen3-vl:2b-instruct,gemma3:4b --out bench.json -v
```
`labels.json`: `{"파일명.jpg": {"gender": "male", "top_color": "gray", ...}}` (모르는 필드는 null/생략).
모델은 하나씩 올리고 끝나면 내린다(keep_alive=0). Unity 데이터가 나오면 서버에 올라간 크롭(또는 스텁 `--save` 폴더의 `*_crop.jpg`) + GT 속성(manifest `persons`)으로 다시 측정할 것.

### 2026-12-05 측정 (M4 16GB, Unity·다른 작업 실행 중)
| 항목 | 값 |
|---|---|
| YOLOv5s MPS fp32 (1280×720 입력) | 배치1 52 fps · 배치2 96 · 배치8 109 fps (fp16: 배치8 144 fps), CPU 17 fps |
| CLIP ViT-B-32 MPS | 크롭당 이미지+텍스트 약 0.1~0.4초 |
| qwen3-vl:4b-instruct (**기본**) | bench 크롭당 8.6~9.0초 / 파이프라인 안 9.4~10.4초, 샘플 정확도 0.97 (아래 주의) |
| qwen3-vl:2b-instruct | 5.4~5.7초, 0.73 (짧은 프롬프트에서 carry=cane 환각) |
| gemma3:4b | 7.7~7.9초, 0.89 |

- 정확도는 bus.jpg·zidane.jpg 실사 크롭 5장(손 레이블 34개 필드)뿐이라 참고용. **Unity 크롭으로 다시 측정 후 확정.**
- 지연 대부분은 이미지 프롬프트 처리 (Ollama가 작은 크롭도 약 1000토큰으로 늘림 + 비전 인코더). 목표 3초는 못 맞춤.
  VLM은 트랙당 1번만 호출되고 AI 워커가 분리돼 있어 검출은 안 막히지만, RTSP 8대에서는 크롭 큐가 쌓일 수 있음
  → 그때는 `qwen3-vl:2b-instruct`나 `ai.queue_size`로 조절.
- 같은 크롭을 다시 보내면 Ollama 캐시로 2~3초가 나온다 (생성만). 측정할 때는 모델을 내렸다가(keep_alive=0) 할 것.
- 메모리: 에지 프로세스 약 1.6GB(최대 2.2GB, YOLO+CLIP MPS) + Ollama 4B 모델 3.4GB.
- 모델이 한국어 설명까지 만드는 방식(옛 `description: vlm`)은 +1초에 예시 문구 복사·외국어 섞임이 있어 **삭제**.
  한국어 설명은 항상 속성으로 만든 템플릿(`describe_ko`).
