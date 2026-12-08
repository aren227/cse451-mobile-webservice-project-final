# tools/

데이터셋 확인·영상 공급용 스크립트. 파이썬 스크립트는 `eval/.venv`(opencv, numpy)로 실행한다.

```bash
uv venv --python 3.12 eval/.venv && uv pip install --python eval/.venv/bin/python -r eval/requirements.txt
```

| 파일 | 용도 |
|---|---|
| `make_fake_dataset.py` | contracts §4 형식의 가짜 데이터셋 생성 (Unity 출력 전 테스트용) |
| `overlay_gt.py` | GT bbox 오버레이 영상 + 컨택트 시트 + GT 형식 검사 |
| `stream_feeds.sh` | MediaMTX(Docker) + 카메라별 ffmpeg 반복 재생 → RTSP |
| `stop_feeds.sh` | `stream_feeds.sh stop` 단축 |
| `seed_demo_data.py` | 앱 시연용 가짜 에지 (GT 등장마다 목격 1개 업로드, 반복 재생 알림) |
| `videoio.py` | 공용: ffmpeg 파이프 H.264 쓰기, 시각 포맷 |

## make_fake_dataset.py

```bash
eval/.venv/bin/python tools/make_fake_dataset.py                    # dataset/FAKE: 3대, 60초, 15fps, 1280x720, 7명
eval/.venv/bin/python tools/make_fake_dataset.py --out dataset/FAKE8 --cameras 8 --duration 120 --width 640 --height 360
eval/.venv/bin/python tools/make_fake_dataset.py --no-video         # GT만 (빠름)
```

- 동서 도로 + 양쪽 인도 + 골목. 카메라는 도로 남/북에 번갈아 (높이 3.5m, 아래로 25°, 세로 화각 62°), 카메라 사이 사각지대 있음.
- 인물은 `asset-gen/persons.json` 속성으로 그린 단순 사람 모양 (상·하의 색/종류, 모자, 가방, 지팡이·우산). 기본 P01(타깃) + P02/P03/P06(헷갈리는 인물) + 일반 3명.
  persons.json 의 navy·brown 은 black, jeans 는 pants 로 (`common/attributes.json` `merged_colors`·`merged_values`) 바꿔 그리고 manifest 에도 그렇게 적는다.
- 고정 가림막(키오스크·광고판·화단) + 인물끼리 가림 → `vis`. 화면 밖으로 잘리면 `trunc`.
- `gt/*.jsonl`(빈 프레임 포함), `tracks.json`(1Hz 궤적, §4.3 규칙의 등장 구간), `manifest.json`, `map.png` 모두 생성. 마지막에 인물별 카메라 순서를 출력.
- 영상: H.264 yuv420p, 고정 fps, GOP 2초, B-frame 없음.

## overlay_gt.py

```bash
eval/.venv/bin/python tools/overlay_gt.py --dataset dataset/S1 --all --sheet --scale 0.5   # → dataset/S1/overlay/
eval/.venv/bin/python tools/overlay_gt.py --dataset dataset/S1 --cam cam03 --sightings eval/out/S1/sightings.json
eval/.venv/bin/python tools/overlay_gt.py --dataset dataset/S1 --all --check-only           # 형식 검사만
```

- 굵은 선 = `tracks.json` 등장 구간 안, 얇은 선 = 기록됐지만 구간 밖. 라벨 `P01 0.92` (+`T` = trunc).
- `--sightings`: 목격 bbox(노란 점선)를 frame_idx ± `--hold`초 동안 함께 표시.
- 검사 항목: 영상 프레임 수 = GT 줄 수 = duration×fps, `f` 연속, `t = start + f/fps`, bbox 정수·화면 안, 높이 ≥ 40, pid 가 manifest 에 있음, vis ∈ (0,1]. 문제가 있으면 종료 코드 1.

## stream_feeds.sh

```bash
tools/stream_feeds.sh start dataset/S1                 # 또는 tools/stream_feeds.sh S1
tools/stream_feeds.sh start dataset/S1 --cams cam01,cam02,cam03,cam04   # 일부만 (최대 피드 수 측정)
tools/stream_feeds.sh check                            # ffprobe + 15프레임 디코딩 확인
tools/stream_feeds.sh status
tools/stream_feeds.sh stop                             # = tools/stop_feeds.sh
```

- `docker run -d --rm --name cse451-mediamtx -p 8554:8554 bluenviron/mediamtx:latest` + 카메라마다
  `ffmpeg -re -stream_loop -1 -i <video> -c copy -f rtsp -rtsp_transport tcp rtsp://localhost:8554/<camera_id>`.
- 로그·PID: `${TMPDIR}/cse451-stream-feeds/` (`STREAM_STATE_DIR`로 변경). `RTSP_PORT`, `MEDIAMTX_IMAGE` 환경변수 지원.
- 에지 설정에서 `source: rtsp://localhost:8554/cam01` ↔ `dataset/S1/cam01.mp4` 로 모드 전환.

## seed_demo_data.py (시연 전용 — 평가 수치에 쓰지 않음)

```bash
eval/.venv/bin/python tools/seed_demo_data.py --server http://127.0.0.1:8010 --reset   # dataset/FAKE → 로컬 서버(이 Mac은 8010)
eval/.venv/bin/python tools/seed_demo_data.py --skip-manifest --no-base --replay 1   # 타깃 재등장 → 알림
eval/.venv/bin/python tools/seed_demo_data.py --server http://127.0.0.1:8010 --dataset dataset/S1 --no-base   # 카메라·지도만 등록
```

- edge_id 기본 `demo-5578` — 실제 에지(`edge-5578`)와 **일부러 다름**. track_id = `demo-5578:<cam>:p<회차>-<n>` (계약 §5.4 형식, 데이터셋으로 정해져 다시 실행하면 서버가 같은 기록을 갱신 → 중복 없음)
- `--no-base`만 주면 manifest의 카메라·지도만 관리자 API로 등록하고 목격은 안 올림 (서버 `import_manifest` 명령 대신)
- `--reset`: `manage.py clear_sightings --edge-id demo-5578` → **데모 기록만** 삭제 (수색은 안 지움). 로컬 실행이라 `DJANGO_DEBUG=1`을 자동으로 넣음
- 서버 카메라 좌표가 manifest 와 다르면 경고 후 확인 (`--yes` 로 덮어쓰기, 평가 서버에서는 `--skip-manifest`)
- 비밀번호: `--password` 또는 환경변수 `DEMO_PASSWORD`. Django 폴더는 `Service_System/`
- 수색은 서버가 만들 때 바로 속성으로 순위를 매기므로, 목격을 올린 뒤에는 이 도구·에지가 꺼져 있어도 후보가 나온다. 계속 켜 둘 일은 `--replay-every` 알림 시연뿐
- 임베딩은 보내지 않는다. 같은 사람 묶기는 서버가 인상착의 9개가 모두 같음 + 이동 가능으로 한다 → 속성에 오류·unknown을 섞은 기록은 따로 후보가 된다
- GT 의 navy·brown 은 black, jeans 는 pants 로 바꿔 올린다 (`merged_colors`·`merged_values`). 속성 오류는 같은 필드의 다른 값 중 무작위
