# 텍스처 출처 (모두 CC0 1.0)

사용자가 직접 내려받은 원본(`<repo>/assets/`, git 제외)에서 필요한 맵만 골라 넣었다.
각 폴더: `<이름>_Color.jpg`, `<이름>_NormalGL.jpg`(OpenGL 노멀 = Unity 규약), `<이름>_AO.jpg`(있을 때),
`<이름>_MetalSmooth.png`(R = 금속도, A = 1 − 거칠기; 원본 Roughness/Metalness에서 생성, 512px, Facade018A만 1024px).
3MB가 넘는 JPG(Road012A·PavingStones073의 노멀 등)는 같은 해상도로 JPEG q90 재압축했다.
변환 스크립트: `Assets/Textures/Tools~/make_city_textures.py` (Unity는 `~`로 끝나는 폴더를 무시).

| 에셋 | 해상도 | 출처 | 라이선스 | 쓰는 곳 |
|---|---|---|---|---|
| Road012A | 2K | ambientCG — https://ambientcg.com/view?id=Road012A | CC0 | 차도 아스팔트, 차선 도색의 노멀·거칠기 |
| PavingStones073 | 2K | ambientCG — https://ambientcg.com/view?id=PavingStones073 | CC0 | 인도 보도블록 |
| Concrete030 | 1K | ambientCG — https://ambientcg.com/view?id=Concrete030 | CC0 | 연석 옆면, 건물 부지, 옥상, Facade018A 건물의 민벽 |
| Concrete049 | 1K | ambientCG — https://ambientcg.com/view?id=Concrete049 | CC0 | 연석 윗돌, 공원 광장, 석재(기둥·분수), 걸레받이 |
| Grass004 | 1K | ambientCG — https://ambientcg.com/view?id=Grass004 | CC0 | 지면, 공원 잔디, 산울타리, 나무 수관 |
| Gravel005 | 1K | ambientCG — https://ambientcg.com/view?id=Gravel005 | CC0 | 공원 길(마사토 톤으로 색 보정) |
| Bricks080B | 1K | ambientCG — https://ambientcg.com/view?id=Bricks080B | CC0 | 벽돌 건물(창문 파사드 FacadeBrick의 벽) |
| PaintedPlaster006 | 1K | ambientCG — https://ambientcg.com/view?id=PaintedPlaster006 | CC0 | 오래된 상가(FacadePainted) |
| Plaster005 | 1K | ambientCG — https://ambientcg.com/view?id=Plaster005 | CC0 | 아파트·학교(FacadeApt, FacadeSchool), 아파트 옆벽 |
| Tiles009 | 1K | ambientCG — https://ambientcg.com/view?id=Tiles009 | CC0 | 사무실·보건소 석재 타일(FacadeTiles) |
| Facade018A | 1K | ambientCG — https://ambientcg.com/view?id=Facade018A | CC0 | 창이 그려진 벽돌 파사드 그대로 (사무실·주거 일부) |
| Planks012 | 1K | ambientCG — https://ambientcg.com/view?id=Planks012 | CC0 | 벤치 |
| Bark014 | 1K | ambientCG — https://ambientcg.com/view?id=Bark014 | CC0 | 나무 줄기 |
| RoofingTiles012B | 1K | ambientCG — https://ambientcg.com/view?id=RoofingTiles012B | CC0 | 낮은 건물(시장·카페) 지붕 |
| kloofendal_48d_partly_cloudy_puresky | 4K → 2K | Poly Haven — https://polyhaven.com/a/kloofendal_48d_partly_cloudy_puresky | CC0 | 하늘(Skybox/Panoramic) + 환경광·반사. `../HDRI/` 에 2048×1024로 축소, 태양 원반은 50으로 잘라 둠(직사광은 Sun 라이트가 담당) |

## 생성 텍스처 (`../Generated/`)
위 CC0 맵을 바탕으로 스크립트가 만든 것 (같은 CC0 조건으로 취급 가능, 외부 이미지 없음).

| 파일 | 내용 |
|---|---|
| `FacadeBrick/Painted/Tiles/Apt/School_*` | 4칸 × 2층(칸 3m·층 3m) 창문 파사드: 벽 = 위 CC0 벽 텍스처, 창·창틀·창턱은 높이맵에서 노멀·AO·매끈함 생성 |
| `Storefront_*` | 1층 상가 정면 8종 아틀라스(편의점·카페·약국·식당·미용실·부동산·은행·빈 가게) |
| `Signs_Color.jpg` | 한글 간판 27종 아틀라스. 글자는 macOS 시스템 글꼴 Apple SD Gothic Neo로 렌더(글꼴 파일은 포함하지 않음). 상호는 모두 가상 |
| `AptNumbers_Color.png` | 아파트 동 번호(101~104동), 알파 컷아웃 |
| `RoadPaint_Color.jpg` | 차선·횡단보도 도색(Road012A 기반 마모) |
| `Tactile_*` | 점자블록(노랑, 점 돌기 노멀) |
| `TruckCargo_*` | 탑차 짐칸(가상 회사명 "한빛물류", 뒷문) |
