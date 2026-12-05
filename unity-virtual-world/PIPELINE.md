# Unity 가상 도시 → CCTV 데이터셋 파이프라인

Unity 가상 도시에서 CCTV 8대 영상(`camXX.mp4`)과 정답(GT)을 오프라인으로 렌더링한다.
출력 형식은 `common/contracts.md` §1, §4를 따른다.

```
dataset/<scenario_id>/
├── manifest.json          # 카메라(x, y, yaw, pitch, fov), 장소, 인물 속성·역할, 타깃, 지도 변환값
├── cam01.mp4 … cam08.mp4  # H.264 yuv420p, 고정 fps, -g 2*fps -bf 0
├── gt/cam01.jsonl …       # 프레임마다 한 줄 (빈 프레임 포함). f번째 줄 = mp4의 f번째 프레임
├── tracks.json            # 1Hz 궤적 + 카메라 등장 구간 (먼저 1초 미만 끊김을 이어 붙이고, 그다음 0.5초 미만 구간을 버림)
├── map.png                # 위에서 본 정사영 지도 (위쪽 = 북 = +y)
├── scenario.json          # (추가) 실행한 시나리오 원본
└── logs/                  # (추가) run.log, 카메라별 ffmpeg 로그
```
manifest에는 계약 필드 외에 `target_route`, `lighting`이 더 들어 있다(참고용).

---

## 1. 처음 실행 (스모크 테스트, 2분)

1. Unity 에디터에서 프로젝트를 연다 (이미 열려 있으면 창만 앞으로 가져온다).
   `Packages/manifest.json`에 `com.unity.nuget.newtonsoft-json`, `com.unity.cloud.gltfast`가 추가돼 있어서
   패키지를 자동으로 받는다 (인터넷 필요). Console에 컴파일 오류가 없는지 확인한다.
2. 메뉴 **CSE451 → Build City Blockout**
   → `Assets/Scenes/City.unity`가 만들어지고 열린다 (도로, 인도, 횡단보도, 공원, 건물 슬롯, 차량, 웨이포인트 28개,
   CCTV 8대, NavMesh, 조명, ScenarioRunner). NavMesh는 `Assets/Scenes/City/NavMesh-Walkable.asset`에 저장된다.
3. Hierarchy에서 **ScenarioRunner**를 선택 → Inspector의 `Scenario`에 기본으로 `Assets/Scenarios/smoke_120s.json`이 들어 있다.
4. **Play**. Game 창 왼쪽 위에 진행 상황이 보인다. 끝나면 플레이 모드가 저절로 꺼진다.
5. 결과: `<repo>/dataset/SMOKE/`. 검증:
   ```bash
   Edge_System/yolov5/.venv/bin/python tools/overlay_gt.py --dataset dataset/SMOKE --all --check-only   # 형식 검사
   Edge_System/yolov5/.venv/bin/python tools/overlay_gt.py --dataset dataset/SMOKE --cam cam01 --sheet  # bbox 눈 검증
   ```
   `logs/run.log` 마지막 줄에 타깃(P01)의 카메라 순서가 찍힌다 (스모크는 cam01 → cam02 → cam03 예상).

평가용 시나리오: `S1.json`(seed 42), `S2.json`(seed 7, 서쪽 경로), `S3.json`(28명 전원). 각각 600초.
- 하나씩: Project 창에서 json 선택 → **CSE451 → Run Selected Scenario**
- 한 번에: **CSE451 → Run All Scenarios (S\*.json)** (정상 종료되면 다음 것을 자동으로 실행. 실패하거나 Stop을 누르면 남은 큐는 취소된다. 큐만 비우려면 **Cancel Scenario Queue**)

렌더 속도는 장비에 따라 다르다. `run.log`에 5%마다 fps와 남은 시간이 찍히므로 스모크 결과로 600초 시나리오 시간을 가늠한다.

## 2. 시나리오 JSON

```json
{
  "id": "S1", "seed": 42, "start_time": "2026-12-05T14:00:00+09:00",
  "duration_sec": 600, "fps": 15,
  "persons": ["P01", "P02", "..."],
  "target": "P01",
  "target_route": ["park_center", "park_gate", "wp_C3", "bus_stop_1", "store_1", "wp_B4", "apt_gate", "wp_A4"],
  "lighting": "day"
}
```
- `persons`: pid 배열, `"all"`, 또는 `"priority<=2"`. 각 pid는 한 번만 나온다. 속성·역할은 `../asset-gen/persons.json`에서 읽는다.
- `target_route`: 웨이포인트 id(또는 한글 이름). id 목록은 `Assets/Scripts/Core/CityLayout.cs`
  (장소 12곳: `park_center, park_gate, park_west_gate, bus_stop_1, store_1, apt_gate, market, school_gate, station, cafe, clinic, center_office`,
  교차로 16곳: `wp_A1`~`wp_D4`, A=북쪽 줄, 1=서쪽 열).
- 선택 필드 (기본값): `resolution` [1280,720], `target_speed` (0.7~0.9 무작위), `target_start_sec` 0, `target_pause_sec` [3,10],
  `target_after` "stay" | "wander", `wander_speed` [1.0,1.6], `wander_pause_sec` [3,10], `wander_pause_prob` 0.6,
  `hard_negative_jitter_sec` 60, `osd` true/false,
  `person_routes` `{"P07": {"waypoints": ["market","cafe"], "start_sec": 30, "speed": 1.1, "after": "wander"}}`, `lighting` day|evening|overcast.
- 행동: 타깃은 경로를 따라가며 웨이포인트마다 잠깐 멈추고, 끝나면 그 자리에 선다.
  헷갈리는 인물(role = hard_negative)은 타깃 경로의 연속 2~4구간을 지나간다(30%는 반대 방향). 구간 첫 지점에 닿는 목표 시각 =
  타깃 도착 예정 시각 ± 60초(0초 앞으로는 안 감, `Core/HardNegativeTiming.cs`). 시작 전에는 배회하다가 1초마다
  (지금 위치 → 첫 지점 NavMesh 경로 길이) / 속도로 출발 시각을 판단하므로 어디까지 배회했든 제시간에 닿는다.
  실제 시각은 `run.log` 끝에 `hard negative P02 @park_gate: 목표 14s, 실제 15s / 타깃 예정 23s, 실제 22s`처럼 남는다.
  나머지는 무작위 웨이포인트 사이를 1.0~1.6 m/s로 걷고 가끔 3~10초 멈춘다. 같은 seed면 배치·경로가 같다.

## 3. 영상과 GT가 맞는 원리

- `Time.captureFramerate = fps` → 1프레임 = 정확히 1/fps초 (실제 렌더 속도와 무관).
- 프레임 f의 GT는 `LateUpdate(f)`(렌더 직전, 최종 위치)에서 계산하고, 프레임 f의 영상은 다음 프레임 `LateUpdate`에서
  RenderTexture를 읽는다(그 시점 RT = 프레임 f 렌더 결과). 그래서 mp4의 f번째 프레임 = `gt/*.jsonl`의 f번째 줄.
- 읽은 RGBA는 카메라별 ffmpeg 프로세스의 stdin으로 들어간다(순서 보장 버퍼, 큐가 차면 렌더가 기다림).
  `-fps_mode passthrough`로 프레임 복제/누락이 없다.
- 읽은 버퍼가 위아래 어느 쪽부터인지는 시작할 때 위 절반만 빨간 테스트 화면을 렌더해서 자동 판정한다(`vflip = Auto`).
- bbox: 인물 메시 정점을 복셀로 솎은 100~200개 점 + 26방향 극값 정점(머리 끝·발끝·손끝 — 솎기에서 빠지면 bbox가 짧아짐)을 화면에 투영 (+좌우 2cm).
  화면 밖으로 나가면 잘라내고 `trunc = true`.
- **bbox는 가려진 부분까지 포함한 전신 박스(amodal)다.** 트럭·다른 사람 뒤에 있어도 몸 전체를 투영하고, 화면 밖 부분만 잘라낸다.
  얼마나 보이는지는 `vis`로 따로 준다(MOT17 등 다중 객체 추적 GT와 같은 관례). 검출기 박스는 보이는 부분만 감싸므로,
  평가에서 검출과 맞출 때는 `vis ≥ 0.5`로 거르거나 IoU 기준을 낮춘다(평가 쪽 결정).
- vis: 그중 ~20개 점으로 카메라에서 레이캐스트. vis = (화면 안 && 안 가려진 점) / 전체 점. 다른 사람·건물·나무·차량이 가린다.
  다른 사람은 몸통 캡슐로 근사: 반지름 = 키 35~85% 높이(몸통·팔) 정점의 (가로 폭 + 깊이) / 4 (`GtSampling.OccluderRadius`, 실제 모델 0.21~0.27m).
  자기 몸에 의한 가림은 세지 않는다.
- 기록: bbox 높이 ≥ 40px && vis > 0. 등장 구간: vis ≥ 0.3 && 높이 ≥ 40px.

## 4. 캐릭터 넣기 (gen-AI 정적 메시)

캐릭터는 **리깅 없는 정적 메시**(서 있는 자세)를 쓴다. 걷기 애니메이션은 보류(백로그) — 대신 NavMeshAgent가 모델을 옮기고
진행 방향을 바라보게 하며, `WalkBob`이 걸음마다 2~3cm 위아래·좌우 흔들림을 준다(멈추면 없음).

현재 P01~P16 모델이 들어 있다(Tripo 내보내기 GLB, 삼각형 약 4.8만, 키 1.0·발 y=0·정면 +z로 정규화된 상태). P17~P28은 마네킹.

1. `Assets/Characters/<pid>/<pid>.glb` 로 넣는다: `python3 asset-gen/import_models.py` 가 `asset-gen/raw/models/<pid>.glb`를 복사한다
   (FBX/OBJ도 가능. FBX/OBJ는 자동으로 정적·Read/Write 허용으로 임포트됨).
2. 메뉴 **CSE451 → Setup Character Prefabs** → `Assets/Characters/<pid>/<pid>.prefab` 생성
   (배치 모드: `Unity -batchmode -projectPath <unity-virtual-world 절대 경로> -executeMethod CSE451.EditorTools.CharacterPrefabBuilder.BatchSetup -quit`):
   - `<pid>` 루트: PersonAgent(pid, 역할, 속성, GT 샘플 점·가림 캡슐 반지름 미리 저장) + NavMeshAgent + CapsuleCollider(가림 판정용, 몸통 크기)
   - `Visual` (WalkBob) / `Model` (정규화: 발 y=0, x·z 중앙, +z 정면, 목표 키)
   - 목표 키: 아동 1.25m, 청년·중년 남 1.70 / 여 1.60, 노년 남 1.62 / 여 1.52
3. 모델 방향·크기가 틀리면 `Assets/Characters/character_overrides.json`(처음 실행 때 만들어짐)을 고치고 2를 다시 실행:
   ```json
   { "default": { "yaw": 180 }, "P04": { "yaw": 90, "height": 1.5 }, "P10": { "scale": 0.012 } }
   ```
   `yaw` = y축 회전(도, 정면이 +z가 되게), `height` = 목표 키, `scale` = 키 대신 고정 배율. `default`가 먼저 적용된다.
4. Play하면 Spawner가 `<pid>.prefab`을 자동으로 쓴다. 프리팹이 없는 인물은 **자리표시 마네킹**(상·하의 색, 모자, 가방, 지팡이/우산을
   프리미티브로 흉내)으로 나온다. 마네킹만 쓰려면 ScenarioRunner의 Spawner에서 `Force Placeholders`를 켠다.
5. QC: 씬에 프리팹을 끌어다 놓고 크기·방향 확인 → `overlay_gt.py --sheet`로 bbox가 사람에 맞는지 확인.
   배치 모드 QC 렌더: `…-executeMethod CSE451.EditorTools.VisualCheck.BatchCharacterQC -qcOut <폴더> -quit`
   → 프리팹마다 정면·측면·후면(도시 조명, 카페거리 인도) + CCTV 화면 2장(cam01·cam03 앞에 8명씩) + `measure.tsv`(키·발 높이·정면 방향·캡슐).
   2026-12-05 결과: `asset-gen/qc/unity_P01-P16.png`, `unity_cctv_P01-P16.png`, `unity_measure.tsv` — 16명 모두 목표 키, 발 y=0.000, 정면 +z.

## 5. 도시 고치기

- 건물: `Assets/Buildings/<category>*.prefab`(예: `apartment_01.prefab`, `convenience.prefab`)을 넣고 **CSE451 → Apply Building Prefabs**.
  슬롯의 `Prefab` 칸에 직접 지정해도 된다. 바닥 크기에 맞게 균일 스케일된다. 카테고리: apartment, office, school, market,
  convenience, cafe, shop, clinic, station, community_center, residential (차량 슬롯: truck, car).
- 카메라·웨이포인트: 씬에서 직접 옮겨도 된다(manifest는 씬의 실제 값을 쓴다). 기본 배치를 바꾸려면 `CityLayout.cs`를 고치고
  Build City Blockout을 다시 실행한다. 기본 배치는 S1 타깃 경로가 cam01→02→03→04→05, S2가 cam01→06→07→08을 지나고
  카메라 사이에 사각지대가 있도록 맞춰 놓았다 (`Assets/Scripts/Core/CityLayout.cs`의 주석 참고).
  공원 앞 트럭 2대(Vehicle_V0/V1)는 cam02/cam06이 공원 입구를 먼 화면 가장자리에서 잠깐 잡는 것을 가린다 — 지우면 정답 동선에 잡음이 생긴다.
- 인도·횡단보도를 바꾸면 **CSE451 → Rebake NavMesh**.

## 6. 문제 해결

| 증상 | 해결 |
|---|---|
| `ffmpeg 없음` / 영상이 안 생김 | ScenarioRunner `Ffmpeg Path` (기본 `/opt/homebrew/bin/ffmpeg`). Unity는 셸 PATH를 안 쓰므로 절대 경로로 |
| `영상 기록 실패` | `dataset/<id>/logs/camXX_ffmpeg.log` 확인. OSD 폰트 문제면 `Osd` 끄기 |
| 영상이 위아래로 뒤집힘 | `run.log`의 "방향 판정" 확인 후 ScenarioRunner `Vflip`을 `Flip`/`NoFlip`으로 고정 |
| `NavMesh가 없음` / 사람이 안 움직임 | **CSE451 → Rebake NavMesh** (NavMesh 데이터가 없으면 Play 때 자동으로 굽기도 함) |
| 컴파일 오류 `Newtonsoft` / `GLTFast` | Package Manager에서 패키지 설치가 끝났는지 확인 (Window → Package Manager → In Project) |
| 물체가 하늘색/분홍색 | 셰이더 컴파일 중(첫 실행). 워밍업에서 기다리지만 계속되면 `Warmup Frames`를 늘림 |
| 플레이가 바로 꺼짐 | Console의 `[CSE451] 실패:` 메시지와 `logs/run.log` 확인 (시나리오 필드 누락, persons.json 경로 등) |
| `INCOMPLETE.txt`가 있음 | 중간에 멈췄거나 인코딩 오류. 그 폴더 결과는 쓰지 말고 다시 실행 |
| 너무 느림 | `X264 Preset`을 `ultrafast`로, `Anti Aliasing` 끄기, 다른 창 닫기. GT만 필요하면 `Record Video` 끄기 |
| GLB가 GameObject로 안 열림 | glTFast 설치 확인. 아니면 FBX/OBJ로 받기 |

## 7. 코드 구성

| 파일 | 역할 |
|---|---|
| `Assets/Scripts/Core/*.cs` | Unity 없이 테스트하는 순수 C#: 시각 형식, 등장 구간 병합, 지도 변환, bbox, GT 줄, manifest/tracks JSON, ffmpeg 파이프, 시나리오 파싱, 도시 배치, 점 샘플링·가림 캡슐, hard negative 시각 |
| `ScenarioRunner.cs` | 실행 순서 (워밍업 → 지도·방향 판정 → 스폰 → 기록 → 마무리) |
| `VideoCapture.cs` | RenderTexture, GPU 읽기(AsyncGPUReadback / ReadPixels), 방향 판정 |
| `GtRecorder.cs` | 프레임별 bbox·vis, 궤적, 등장 구간 |
| `Spawner.cs`, `PersonBehaviour.cs`, `PersonAgent.cs`, `WalkBob.cs`, `PlaceholderMannequin.cs` | 인물 배치·행동·GT 점·걷기 흔들림·자리표시 |
| `CctvCamera.cs`, `Waypoint.cs`, `BuildingSlot.cs` | 씬 컴포넌트 (카메라 시야 기즈모 포함) |
| `Assets/Editor/*.cs` | 메뉴: 도시 생성, NavMesh, 캐릭터 프리팹, 건물 교체, 시나리오 실행. 외관: `CityMaterials`(텍스처 머티리얼), `CityMeshes`(미터 UV 메시), `CityBuildings`(창·상가·간판·배경 건물), `CityVisuals`(하늘·그림자·SSAO·Volume), `CityTextureImporter`(임포트 설정), `VisualCheck`(스틸·덤프·배치 SMOKE·캐릭터 QC) |
| `Tests~/` | Unity 밖에서 도는 테스트(§9). `~`로 끝나는 폴더라 Unity가 임포트하지 않는다 |

알려진 한계: 결정성은 같은 장비·같은 Unity 버전 기준(NavMesh 회피 계산 순서에 따라 미세하게 다를 수 있음).
자기 몸에 의한 가림은 계산하지 않는다(다른 사람·건물만). 걷기 애니메이션 없음(보류).

## 8. 외관 (텍스처·건물·조명·후처리)

CCTV 화면이 실제 한국 거리처럼 보이도록 2026-12-05에 추가했다. **콜라이더·걷는 영역(NavMesh)·카메라 자세·사람·GT 코드는 바꾸지 않았다**
(원래 빌더와 새 빌더로 만든 씬의 콜라이더 310개 전부(경로·종류·크기·위치), NavMesh 정점·인덱스·좌표 합, 카메라 8대 자세·화각을 덤프해 비교 → 완전히 같음).

**무엇이 바뀌었나**
- 재질: CC0 PBR 텍스처(ambientCG 14종 + Poly Haven HDRI, 출처 `Assets/Textures/CC0/SOURCES.md`)로 URP Lit 머티리얼
  (Base·Normal·Occlusion·MetalSmooth). 모든 박스 메시는 **미터 단위 월드 UV**라서 300m 바닥에도 늘어나지 않는다
  (아스팔트 5m, 보도블록 1.4m, 잔디 2.5~3m, 벽돌 1.5m 반복). 콜라이더는 원래 큐브 그대로 두고 메시만 바꾼다.
- 도로: 아스팔트 + 마모된 도색(중앙선은 정지선에서 끝남), 정지선, 연석 윗돌, 횡단보도 앞 점자블록(모두 높이 4mm 이하, 콜라이더 없음).
- 건물: 칸 3m·층 3m에 맞춘 창문 파사드 5종(벽돌 빌라, 오래된 상가, 석재 타일 띠창, 아파트 발코니, 학교) + CC0 Facade018A,
  건물마다 해시로 고정된 종류·색조. 1층 상가 정면(편의점·카페·약국·식당·미용실·부동산·은행·빈 가게 "임대문의")과
  **한글 간판 27종**(편의점, 약국, 카페, 부동산, 미용실, 분식, 치킨, 은행, 세탁, 안경, 정육점, 학원, 치과, 중앙시장, 지하철 중앙역, 보건소, 행정복지센터, 초등학교 …),
  2층 간판, 벽걸이 실외기, 화강석 걸레받이, 옥상 난간·계단실, 아파트 옆벽 색 띠 + 동 번호(101~104동).
- 도시 바깥(외곽 인도 밖 85m~) 배경 건물 줄 → 지평선이 비어 보이지 않음. 걷는 영역 밖이라 카메라–사람 사이를 가릴 수 없다.
- 공원 나무: 수관 구 콜라이더(r 1.7)는 그대로, 보이는 모양은 그 안에 들어가는 울퉁불퉁한 덩어리 4개. 줄기·벤치·차량(바퀴·등·짐칸 글씨)도 텍스처.
- 조명: HDRI 하늘(Skybox/Panoramic, 해 방위를 Sun에 맞춰 334° 회전) + 하늘 환경광·반사(빌드 때 `Lightmapping.Bake`로 환경만 굽기, 라이트맵 없음),
  부드러운 그림자 150m·캐스케이드 4(6/18/48/150m), SSAO(현재 품질 단계 PC_RPAsset의 PC_Renderer).
- 후처리(전역 Volume `PostFX Volume`, 레이어 30, 프로필 `Assets/Settings/CSE451_CityVolume.asset`): ACES 톤매핑, 노출 +0.6, 대비 +6, 채도 −5,
  약한 화이트밸런스·블룸. **CCTV 느낌(필름 그레인 0.22 + 비네트 0.18)은 기본 켬, 토글 가능.**
  렌즈 왜곡·색수차·파니니처럼 픽셀 위치를 옮기는 효과는 쓰지 않는다(GT bbox 그대로).
  CCTV·전경 카메라만 레이어 30 Volume을 본다 → `map.png`(위에서 본 지도)와 방향 판정 카메라에는 색 보정·그레인이 들어가지 않는다.
- `VideoCapture.cs`: CCTV 카메라는 **후처리를 항상 켠다**(전에는 Anti Aliasing을 끄면 후처리도 꺼졌음). 안티에일리어싱만 옵션.

**다시 만들기**
1. 메뉴 **CSE451 → Build City Blockout** (텍스처·머티리얼·메시·하늘·Volume·URP 설정·NavMesh·환경광까지 한 번에. 약 10초).
2. Play로 SMOKE를 끝까지 (§1). 끝나면 `overlay_gt.py --check-only`.
- 텍스처를 다시 만들 때(보통 필요 없음): CC0 zip을 각각 빈 폴더에 풀고
  `Edge_System/yolov5/.venv/bin/python -I unity-virtual-world/Assets/Textures/Tools~/make_city_textures.py --cc0-src <푼 폴더들의 상위> --hdr assets/kloofendal_48d_partly_cloudy_puresky_4k.hdr --out unity-virtual-world/Assets/Textures`
  (Pillow·numpy·opencv 필요, 결정적). 그다음 Build City Blockout.

**토글·도구 (메뉴 CSE451 → Visuals)**
| 메뉴 | 하는 일 |
|---|---|
| CCTV Look (film grain + vignette) | 그레인·비네트 켜기/끄기 (Volume 프로필에 바로 저장, 다시 빌드 불필요). 프로필 에셋에서 Film Grain 체크를 직접 꺼도 됨 |
| Use Flat Colors (no textures) | 켜고 Build City Blockout → 예전 단색 모습(비교용). 텍스처 폴더가 없을 때도 자동으로 단색 |
| Apply Lighting & Post Settings (no rebuild) | 열린 씬에 URP 그림자·SSAO·Volume·하늘만 다시 적용하고 환경광을 다시 굽기 |
| Render Visual Check Stills | 도시를 다시 만들고 CCTV 8대 + 전경 스틸(1280×720, 카메라마다 마네킹 3명) → `Logs/VisualCheck/` |

배치 모드(에디터가 꺼져 있을 때): `Unity -batchmode -projectPath <unity-virtual-world 절대 경로> -executeMethod CSE451.EditorTools.VisualCheck.BatchRender -visualOut <폴더> -visualTag after -quit`
(`-visualDumpColliders <파일>`: 콜라이더·NavMesh·카메라 덤프, `-visualTiming 40`: 8대 렌더 시간). SMOKE를 배치로: `…VisualCheck.BatchSmoke -smokeOut <폴더>` (‑quit 없이, 씬은 저장 안 함).

**알려진 한계**
- `lighting: evening/overcast` 프리셋은 해·환경광 세기만 바꾸고 하늘은 낮 HDRI 그대로다.
- 렌더 비용이 늘었다(그림자 거리 50→150m, SSAO, 건물·간판 메시). 아래 실측 참고 — 정확한 값은 에디터에서 SMOKE의 `run.log` fps로 확인.
- 상가 내부·창 안쪽은 텍스처(평면)라 아주 가까이서 비스듬히 보면 납작하다. (사람: P01~P16은 gen-AI 모델, 나머지는 마네킹 — §4)
- 편집 모드 스틸 도구는 마네킹 코드의 `Object.Destroy` 때문에 "Destroy may not be called from edit mode" 오류 로그를 남긴다(무해).

**검증 기록 (2026-12-05, 배치 모드)**
| 항목 | 결과 |
|---|---|
| 콜라이더·NavMesh·카메라 | 원래 빌더 대비 콜라이더 310개 전부 동일, NavMesh 정점 2922·인덱스 3906·좌표 합 동일, CCTV 8대 위치·각도·화각 동일 |
| SMOKE(배치 플레이) | 끝까지 완료: GT 1800프레임 × 8대, 각 mp4 1800프레임, `INCOMPLETE.txt` 없음, `overlay_gt.py --check-only` 0 issue, 방향 판정 `row0.R=4 rowN.R=206`(전과 같음), 타깃 순서 cam01 → cam02 → cam03 |
| YOLOv5s(conf 0.2) 스틸 | 마네킹 24명 배치: 사람 검출 전 21 / 후 21 (conf≥0.5: 18 → 20), 사람 외 클래스 전·후 0 |
| YOLOv5s 영상 | 같은 SMOKE 프레임 120장(옛 단색 영상과 같은 번호): GT 사람 59명 중 매칭 35 → 42, 사람 외 검출 umbrella 15 → 0. GT와 안 겹치는 사람 검출 7 → 9 (새 쪽 9개 중 4개는 GT 기록 기준 40px보다 작은 실제 마네킹, 5개는 cam01 공원 벤치 뒷모습 conf 0.23~0.37 — 옛 영상에서도 같은 자리 1회) |
| 렌더 시간(스틸, 카메라당 렌더+동기 읽기) | 전 7.5~12.3ms → 후 13~37ms. 다른 작업으로 머신 부하가 큰 상태(load ≈14)라 흔들림이 큼. 같은 URP 설정에서 옛/새 지오메트리를 번갈아 잰 8대 한 바퀴 중앙값은 304/264ms vs 189/328ms로 부하 잡음보다 차이가 작음 |

## 9. 테스트 (Unity 없이) — `Tests~/`

`Assets/Scripts/Core/*.cs`는 UnityEngine을 쓰지 않아서 dotnet으로 바로 컴파일·테스트한다. 자세한 내용은 `Tests~/README.md`.
```bash
dotnet run --project unity-virtual-world/Tests~/CoreTests      # 93개 (시각 형식, 병합 규칙, bbox·GT 줄, 점 샘플링·극값·가림 캡슐,
                                                              #  hard negative 시각, 시나리오 파싱, 카메라 커버리지, 실제 ffmpeg, 합성 데이터셋 → overlay_gt.py)
python3 unity-virtual-world/Tests~/compile_check.py           # Assets/Scripts·Assets/Editor 컴파일 확인 (에디터용·플레이어 빌드용)
```
Unity 쪽 동작(Run All 큐, 캡슐 크기, hard negative 실제 도착 시각)은 배치 SMOKE로 확인한다(§8 배치 모드 명령, 결과는 `run.log`).

**검증 기록 (2026-12-05, 수정 2차: 실제 캐릭터 + B17~B20)**
| 항목 | 결과 |
|---|---|
| 프리팹 P01~P16 | 16개 생성, 목표 키(1.25~1.70m) 그대로, 발 y=0.000, 정면 +z(정면 스틸에 얼굴), GT 점 128~191개 + 가시율 20개, 캡슐 r 0.21~0.27m (예전 공식 0.15) |
| bbox 극값 (B18) | 실제 GLB 16개로 오프라인 계산: CCTV 각도 6·12·20m × 방향 24개에서 샘플 bbox가 전체 정점 bbox보다 작은 정도 최대 3.1~6.8% → 0.5~2.2% (축 6개만 넣으면 2.5~6.8%) |
| SMOKE (실제 모델, 배치) | GT 1800프레임 × 8대, mp4 1800프레임, `overlay_gt.py --check-only` 0 issue, 타깃 P01 cam01 → cam02 → cam03. `dataset/SMOKE`에 복사 |
| hard negative (B20) | 5명 모두 목표 시각 ±1초에 첫 지점 도착, 타깃 실제 통과 시각과의 차 −50~+48초 (전에는 3명이 start=0s로 잘림) |
| YOLOv5s 사람 재현율 | 같은 SMOKE를 마네킹으로도 렌더(`-smokeForcePlaceholders`)해 같은 프레임(10프레임마다, 900장) 비교. GT vis≥0.5, conf≥0.25, IoU≥0.5: 실제 모델 76.8% vs 마네킹 65.4% (conf≥0.5: 65.1% vs 50.9%, 40~80px: 71.5% vs 51.7%). 예외: 버스정류장에 뒤돌아 서 있는 P01(86px, cam03 마지막 24초)은 실제 모델만 놓침 |
