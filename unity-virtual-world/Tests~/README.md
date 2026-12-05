# Unity 밖에서 도는 테스트

폴더 이름이 `~`로 끝나서 Unity는 이 폴더를 임포트하지 않는다(에디터 컴파일에 안 들어감).

## 1. Core 테스트 (93개)

`Assets/Scripts/Core/*.cs`(UnityEngine을 쓰지 않는 순수 C#)를 그대로 컴파일해서 돌린다.

```bash
# 레포 루트에서
dotnet run --project unity-virtual-world/Tests~/CoreTests
# 마지막 줄: RESULT: 93 passed, 0 failed  (실패가 있으면 종료 코드 1)
```

필요한 것
- .NET SDK 10 (`dotnet --list-sdks`)
- Unity 6000.4.2f1 설치본: Newtonsoft.Json.dll을 거기서 가져온다. 다른 위치면 `dotnet run ... -p:UnityEditorApp=/경로/Unity.app`
- ffmpeg·ffprobe 7 이상 (기본 `/opt/homebrew/bin`, 바꾸려면 환경 변수 `FFMPEG_DIR`)
- 에지 venv의 파이썬(`Edge_System/yolov5/.venv/bin/python`, 바꾸려면 `CSE451_PYTHON`): 합성 데이터셋을 `tools/overlay_gt.py --check-only`로 검사
- 임시 출력: `$TMPDIR/cse451-coretests/` (바꾸려면 `CSE451_TEST_OUT`)

| 파일 | 내용 |
|---|---|
| `CoreTests/Tests.cs` | 시각 형식(Python isoformat과 비교), 등장 구간 병합 규칙, 지도 변환, 각도, bbox·GT 줄, 점 샘플링(+극값 B18), 가림 캡슐 반지름(B19), hard negative 도착 시각(B20), persons.json·시나리오 파싱, 도시 배치, 실제 ffmpeg(프레임 수·방향·B-프레임·키프레임) |
| `CoreTests/CoverageSim.cs` | 핀홀 투영 + 건물 가림으로 S1/S2 타깃 경로가 지나는 카메라 순서·사각 시간 계산 |
| `CoreTests/SyntheticDataset.cs` | Core 코드로 작은 데이터셋(mp4 2개 + GT + tracks + manifest)을 만들어 `overlay_gt.py --check-only` 통과 확인 |
| `CoreTests/Paths.cs` | 경로 찾기 (레포 루트 = `asset-gen/persons.json`이 있는 상위 폴더) |

## 2. 컴파일 확인 (Unity를 열지 않고)

```bash
python3 unity-virtual-world/Tests~/compile_check.py
# RuntimeEditor.csproj: OK / RuntimePlayer.csproj: OK / EditorScripts.csproj: OK
```
Unity가 만든 `Assembly-CSharp*.csproj`(프로젝트를 한 번 열면 생김)의 참조 dll·define을 읽어 `CompileCheck/`에 프로젝트를 만들고 빌드한다.
플레이어 빌드 조건(UNITY_EDITOR 없음)도 따로 확인한다.

## 3. Unity 안에서만 확인되는 것

Run All 큐(B17), 캡슐 크기(B19), hard negative 실제 도착 시각(B20)은 배치 SMOKE의 `logs/run.log`로 확인한다 (`PIPELINE.md` §8·§9).
