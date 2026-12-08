# 인상착의 기반 다중 CCTV 실종자 수색 서비스

여러 CCTV 영상에서 사람을 검출·추적해 트랙마다 가장 잘 찍힌 사진 1장과 인상착의(VLM)를 서버에 올리고,
보호자·수색자가 앱에서 인상착의를 고르면 비슷한 사람을 후보로 묶어 순위·동선·새 목격 알림으로 보여 준다.

```
Unity 가상 도시(CCTV 8대) ─mp4/RTSP─▶ Edge_System ─HTTPS REST─▶ Service_System ◀─HTTPS REST─ Client_System
                                     YOLOv5 + 추적 + 베스트샷      Django + DRF                  Android (Java)
                                     + VLM 인상착의(Ollama)       (PythonAnywhere)
```

서비스 URL·git 주소·조회용 계정은 [url.txt](url.txt).

## 폴더

| 폴더 | 내용 | 자세한 설명 |
|---|---|---|
| `Edge_System/` | YOLOv5 원본 + 중간 과제 기본 시스템(`detect.py`, `changedetection.py`) + 이번 에지(`yolov5/edge/`) | [Edge_System/yolov5/edge/README.md](Edge_System/yolov5/edge/README.md) |
| `Service_System/` | Django 서버: 중간 과제 `blog` 앱 + 수색 `search` 앱 | [Service_System/README.md](Service_System/README.md) |
| `Client_System/` | Android 앱 (Java, Native) | 아래 "Android 앱" |
| `common/` | 세 시스템이 같이 쓰는 API 계약(`contracts.md`), 인상착의 어휘(`attributes.json`) | [common/contracts.md](common/contracts.md) |
| `unity-virtual-world/` | 가상 도시·CCTV 렌더와 정답(GT) 기록 | [unity-virtual-world/PIPELINE.md](unity-virtual-world/PIPELINE.md) |
| `eval/` | 정답과 비교한 정량 평가 | [eval/README.md](eval/README.md) |
| `tools/` | RTSP 재생, 데이터셋 확인, 시연용 데이터 넣기 | [tools/README.md](tools/README.md) |
| `asset-gen/` | 인물 3D 모델 카탈로그·QC | |

영상 데이터셋(`dataset/`)은 용량 때문에 저장소에 넣지 않는다 (Unity로 렌더해서 만듦).

## 실행 (로컬)

Python 3.12, macOS(Apple Silicon) 기준. 자세한 옵션은 각 README.

```bash
# 1) 서버
cd Service_System
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export DJANGO_DEBUG=1 DEMO_PASSWORD=...          # 로컬 개발용
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo             # admin / edge1(device) / searcher1(searcher)
.venv/bin/python manage.py runserver 0.0.0.0:8000
# 카메라·지도 등록 (레포 루트에서, 서버가 켜진 상태)
eval/.venv/bin/python tools/seed_demo_data.py --dataset dataset/S1 --no-base

# 2) 에지 (Ollama 필요: ollama serve, ollama pull qwen3-vl:4b-instruct)
cd Edge_System/yolov5
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-edge.txt
cp edge/config.example.yaml edge/config.yaml     # 서버 주소·카메라 설정
EDGE_PASSWORD=... .venv/bin/python -m edge.run --config edge/config.yaml [--edge-id edge-5578] [--show]

# RTSP로 실시간 실행할 때: 데이터셋 영상을 MediaMTX로 반복 재생 (Docker 필요)
tools/stream_feeds.sh start S1 [--cams cam01,cam03]

# 3) Android 앱
cd Client_System
./gradlew assembleDebug                          # app/build/outputs/apk/debug/app-debug.apk
```

Android 앱은 로그인 화면에서 서버 주소를 입력한다 (에뮬레이터 → 로컬 서버는 `http://10.0.2.2:8000`).
에뮬레이터에서 배포 서버 주소가 "Unable to resolve host"로 실패하면(IP는 되는데 이름 조회만 실패) DNS를 지정해 다시 실행한다:
`emulator -avd <AVD 이름> -dns-server 8.8.8.8,1.1.1.1`

## 환경변수 (이름만, 값은 저장소에 두지 않음)

| 이름 | 쓰는 곳 | 설명 |
|---|---|---|
| `DJANGO_SECRET_KEY` | Service_System | 배포 필수 (DEBUG가 꺼져 있으면 없을 때 시작 안 됨) |
| `DJANGO_DEBUG` | Service_System | 로컬 개발만 `1` |
| `DJANGO_ALLOWED_HOSTS` | Service_System | 쉼표 구분, 기본 목록에 추가 |
| `DEMO_PASSWORD` | Service_System `seed_demo`, `tools/seed_demo_data.py` | 시연 계정 비밀번호 |
| `EDGE_PASSWORD` | Edge_System | 서버 device 계정 비밀번호 (필수) |
| `EDGE_USERNAME` | Edge_System | 서버 device 계정 이름 (기본 `edge1`) |
| `OPENCV_FFMPEG_CAPTURE_OPTIONS` | Edge_System | RTSP 수신 옵션 (기본 `rtsp_transport;tcp`) |
| `RTSP_PORT`, `MEDIAMTX_IMAGE`, `STREAM_STATE_DIR` | `tools/stream_feeds.sh` | RTSP 포트(기본 8554) 등 |

## 테스트

```bash
cd Service_System && DJANGO_DEBUG=1 .venv/bin/python manage.py test
cd Edge_System/yolov5 && .venv/bin/python -m pytest edge/tests -q
eval/.venv/bin/python -m pytest eval/tests -q        # 레포 루트에서
```
