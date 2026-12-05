// 메뉴 CSE451/Build City Blockout: 프리미티브로 3×3 블록 도시(Assets/Scenes/City.unity)를 만든다
// 도로·인도·횡단보도·공원·건물 슬롯·가로등·벤치·웨이포인트·CCTV 8대·NavMesh·조명·ScenarioRunner
// 외관: CC0 텍스처(미터 단위 UV, CityMaterials/CityMeshes), 건물 창·상가·간판(CityBuildings), HDRI·후처리(CityVisuals)
// 콜라이더·걷는 영역·카메라 자세는 그대로 (장식은 렌더러만 → NavMesh·GT 가림 영향 없음)
using System.Collections.Generic;
using System.IO;
using System.Linq;
using CSE451.Core;
using Unity.AI.Navigation;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.AI;
using UnityEngine.SceneManagement;

namespace CSE451.EditorTools
{
    public static class CityBlockoutBuilder
    {
        public const string ScenePath = "Assets/Scenes/City.unity";
        const string NavDir = "Assets/Scenes/City";
        const string NavAsset = NavDir + "/NavMesh-Walkable.asset";
        const string DefaultScenario = "Assets/Scenarios/smoke_120s.json";
        const float H = CityLayout.CurbH;


        [MenuItem("CSE451/Build City Blockout", priority = 1)]
        public static void BuildMenu()
        {
            if (EditorApplication.isPlaying) { EditorUtility.DisplayDialog("CSE451", "플레이 모드를 끄고 실행하세요.", "확인"); return; }
            if (File.Exists(ScenePath) &&
                !EditorUtility.DisplayDialog("City 다시 만들기", ScenePath + " 를 새로 만들어 덮어씁니다. (건물 슬롯에 넣은 프리팹 등 수동 변경은 사라짐)", "덮어쓰기", "취소"))
                return;
            if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
            Build();
        }

        public static void Build()
        {
            CityMaterials.Reset();
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            try
            {
                EditorUtility.DisplayProgressBar("CSE451", "도시 만드는 중…", 0.1f);
                CityMeshes.Begin();
                CityVisuals.ConfigurePipeline();
                var env = Root("Environment");
                var walk = Root("Walkable");
                BuildGroundAndRoads(env.transform, walk.transform);
                BuildBlocks(env.transform, walk.transform);
                BuildCrosswalks(env.transform, walk.transform);
                BuildStreetDetails(env.transform);
                BuildPark(env.transform, walk.transform);
                CityBuildings.Build(env.transform);
                CityBuildings.BuildSkyline(env.transform);
                BuildVehicles(env.transform);
                var wpRoot = BuildWaypoints();
                var camRoot = BuildCameras(walk.transform);
                BuildLamps(walk.transform, camRoot);
                BuildBusStop(walk.transform);
                var sun = BuildLighting();
                var overview = BuildOverviewCamera();
                CityVisuals.BuildPostVolume();
                BuildRunner(sun, overview);
                CityMeshes.End();

                var surface = walk.AddComponent<NavMeshSurface>();
                surface.collectObjects = CollectObjects.Children;
                surface.useGeometry = NavMeshCollectGeometry.PhysicsColliders;
                surface.layerMask = ~0;

                Directory.CreateDirectory(Path.GetDirectoryName(ScenePath));
                EditorSceneManager.SaveScene(scene, ScenePath);
                EditorUtility.DisplayProgressBar("CSE451", "NavMesh 굽는 중…", 0.8f);
                Bake(surface);
                EditorSceneManager.MarkSceneDirty(scene);
                EditorSceneManager.SaveScene(scene, ScenePath);
                EditorUtility.DisplayProgressBar("CSE451", "하늘 환경광 굽는 중…", 0.9f);
                CityVisuals.BakeEnvironment();
                EditorSceneManager.SaveScene(scene, ScenePath);
                Debug.Log($"[CSE451] {ScenePath} 생성 완료: 웨이포인트 {wpRoot.transform.childCount}개, CCTV {camRoot.GetComponentsInChildren<CctvCamera>().Length}대. " +
                          "ScenarioRunner에 시나리오를 지정하고 Play.");
            }
            finally { EditorUtility.ClearProgressBar(); }
        }

        // ---------------------------------------------------------------- NavMesh
        [MenuItem("CSE451/Rebake NavMesh", priority = 2)]
        public static void RebakeMenu()
        {
            var s = Object.FindAnyObjectByType<NavMeshSurface>();
            if (s == null) { EditorUtility.DisplayDialog("CSE451", "열린 씬에 NavMeshSurface가 없습니다. City.unity를 여세요.", "확인"); return; }
            Bake(s);
            EditorSceneManager.MarkSceneDirty(s.gameObject.scene);
            EditorSceneManager.SaveScene(s.gameObject.scene);
        }

        public static void Bake(NavMeshSurface surface)
        {
            surface.BuildNavMesh();
            if (surface.navMeshData == null) { Debug.LogError("[CSE451] NavMesh 굽기 실패"); return; }
            Directory.CreateDirectory(NavDir);
            if (AssetDatabase.LoadAssetAtPath<NavMeshData>(NavAsset) != null) AssetDatabase.DeleteAsset(NavAsset);
            AssetDatabase.CreateAsset(surface.navMeshData, NavAsset);
            AssetDatabase.SaveAssets();
            EditorUtility.SetDirty(surface);
            var tri = NavMesh.CalculateTriangulation();
            Debug.Log($"[CSE451] NavMesh 저장: {NavAsset} (정점 {tri.vertices.Length})");
        }

        // ---------------------------------------------------------------- 공통 도우미
        static GameObject Root(string name) => new GameObject(name);

        // 단색 머티리얼 (텍스처 없는 금속·유리·도색 등)
        static Material Mat(string name, Color c, float smooth = 0.15f, float metallic = 0f) => CityMaterials.Flat(name, c, smooth, metallic);

        static void Static(GameObject go) => GameObjectUtility.SetStaticEditorFlags(go, StaticEditorFlags.BatchingStatic);

        // 월드 기준 중심·크기 박스 (부모는 원점·회전 없음). 메시는 월드 미터 UV 단위 큐브(콜라이더는 원래 큐브 그대로)
        // side를 주면 윗면 = m, 옆면 = side
        static GameObject Box(string name, Transform parent, Vector3 center, Vector3 size, Material m, bool collider = true, bool visible = true, Material side = null)
        {
            var go = GameObject.CreatePrimitive(PrimitiveType.Cube);
            go.name = name;
            go.transform.SetParent(parent, false);
            go.transform.position = center;
            go.transform.localScale = size;
            if (!collider) Object.DestroyImmediate(go.GetComponent<Collider>());
            if (!visible)
            {
                Object.DestroyImmediate(go.GetComponent<MeshRenderer>());
                Object.DestroyImmediate(go.GetComponent<MeshFilter>());
            }
            else
            {
                go.GetComponent<MeshFilter>().sharedMesh = CityMeshes.UnitBox(center, size, side != null, false, name);
                go.GetComponent<Renderer>().sharedMaterials = side != null ? new[] { m, side } : new[] { m };
            }
            Static(go);
            return go;
        }

        // 로컬 크기 기준 미터 UV 단위 큐브로 메시 교체 (회전된 작은 부품: 벤치·차량)
        static void LocalUv(GameObject go, Vector3 size) =>
            go.GetComponent<MeshFilter>().sharedMesh = CityMeshes.UnitBox(Vector3.zero, size, false, true, go.name);

        // 콜라이더 없는 장식 프리미티브
        static GameObject Deco(PrimitiveType t, string name, Transform parent, Vector3 localPos, Vector3 scale, Quaternion rot, Material m)
        {
            var go = GameObject.CreatePrimitive(t);
            go.name = name;
            Object.DestroyImmediate(go.GetComponent<Collider>());
            go.transform.SetParent(parent, false);
            go.transform.localPosition = localPos;
            go.transform.localRotation = rot;
            go.transform.localScale = scale;
            go.GetComponent<Renderer>().sharedMaterial = m;
            Static(go);
            return go;
        }

        static GameObject Prim(PrimitiveType t, string name, Transform parent, Vector3 pos, Vector3 scale, Material m, bool collider = true)
        {
            var go = GameObject.CreatePrimitive(t);
            go.name = name;
            go.transform.SetParent(parent, false);
            go.transform.position = pos;
            go.transform.localScale = scale;
            if (!collider) Object.DestroyImmediate(go.GetComponent<Collider>());
            go.GetComponent<Renderer>().sharedMaterial = m;
            Static(go);
            return go;
        }

        // NavMesh에서 장애물(걸을 수 없음)로 표시
        static void Obstacle(GameObject go)
        {
            var mod = go.AddComponent<NavMeshModifier>();
            mod.overrideArea = true;
            mod.area = 1; // Not Walkable
            mod.applyToChildren = true;
        }

        static GameObject Group(string name, Transform parent)
        {
            var g = new GameObject(name);
            g.transform.SetParent(parent, false);
            return g;
        }

        // ---------------------------------------------------------------- 지면·도로
        static void BuildGroundAndRoads(Transform env, Transform walk)
        {
            var groundMat = CityMaterials.TexM("Ground", "Grass004", 3f, new Color(0.82f, 0.86f, 0.74f), new Color(0.33f, 0.40f, 0.28f));
            Box("Ground", env, new Vector3(0, -0.15f, 0), new Vector3(300, 0.1f, 300), groundMat);
            // 지평선까지 이어지는 땅 (보이기만, 콜라이더 없음, 20cm 아래) → 전경 카메라에서 하늘 아랫부분이 안 보이게
            Box("FarGround", env, new Vector3(0, -0.35f, 0), new Vector3(1200, 0.1f, 1200), groundMat, false);
            var roads = Group("Roads", env).transform;
            var asphalt = CityMaterials.TexM("Asphalt", "Road012A", 5f, Color.white, new Color(0.18f, 0.18f, 0.19f));
            var yellow = CityMaterials.TexM("LaneYellow", "RoadPaint", 5f, new Color(0.95f, 0.72f, 0.12f), new Color(0.95f, 0.75f, 0.1f), 1f, 1f, 1f, "Road012A");
            float L = CityLayout.OuterRoadEdge;
            foreach (float c in CityLayout.Lines)
            {
                Box($"RoadEW_{c}", roads, new Vector3(0, -0.05f, c), new Vector3(2 * L, 0.1f, 2 * CityLayout.RoadHalf), asphalt);
                Box($"RoadNS_{c}", roads, new Vector3(c, -0.0505f, 0), new Vector3(2 * CityLayout.RoadHalf, 0.1f, 2 * L), asphalt);
                for (int i = 0; i + 1 < CityLayout.Lines.Length; i++)
                {
                    // 중앙선은 정지선에서 끝남 (횡단보도 위로 지나가지 않게)
                    float stop = CityLayout.WalkOffset + CityLayout.SidewalkW / 2 + 0.6f;
                    float a = CityLayout.Lines[i] + stop, b = CityLayout.Lines[i + 1] - stop, mid = (a + b) / 2, len = b - a;
                    foreach (float off in new[] { -0.12f, 0.12f })
                    {
                        Box("LaneEW", roads, new Vector3(mid, 0.004f, c + off), new Vector3(len, 0.01f, 0.12f), yellow, false);
                        Box("LaneNS", roads, new Vector3(c + off, 0.004f, mid), new Vector3(0.12f, 0.01f, len), yellow, false);
                    }
                }
            }
            // 외곽 인도 (윗면 보도블록, 옆면 연석 콘크리트)
            var sw = SidewalkMat;
            var curb = CurbMat;
            var outer = Group("OuterSidewalk", walk).transform;
            float o = (CityLayout.OuterRoadEdge + CityLayout.OuterWalkEdge) / 2, wlen = 2 * CityLayout.OuterWalkEdge;
            float sh = H + 0.1f, sy = (H - 0.1f) / 2;
            Box("N", outer, new Vector3(0, sy, o), new Vector3(wlen, sh, CityLayout.SidewalkW), sw, side: curb);
            Box("S", outer, new Vector3(0, sy, -o), new Vector3(wlen, sh, CityLayout.SidewalkW), sw, side: curb);
            Box("E", outer, new Vector3(o, sy, 0), new Vector3(CityLayout.SidewalkW, sh, 2 * CityLayout.OuterRoadEdge), sw, side: curb);
            Box("W", outer, new Vector3(-o, sy, 0), new Vector3(CityLayout.SidewalkW, sh, 2 * CityLayout.OuterRoadEdge), sw, side: curb);
        }

        static Material SidewalkMat => CityMaterials.TexM("Sidewalk", "PavingStones073", 1.4f, new Color(0.97f, 0.96f, 0.94f), new Color(0.66f, 0.64f, 0.60f));
        static Material CurbMat => CityMaterials.TexM("Curb", "Concrete030", 2f, new Color(0.95f, 0.95f, 0.93f), new Color(0.62f, 0.61f, 0.58f));

        // ---------------------------------------------------------------- 블록 (인도 고리 + 건물 부지)
        static void BuildBlocks(Transform env, Transform walk)
        {
            var sw = SidewalkMat;
            var curb = CurbMat;
            var lot = CityMaterials.TexM("Lot", "Concrete030", 4f, new Color(0.88f, 0.87f, 0.85f), new Color(0.52f, 0.50f, 0.47f));
            var blocks = Group("Sidewalks", walk).transform;
            var lots = Group("Lots", env).transform;
            float sh = H + 0.1f, sy = (H - 0.1f) / 2, bh = CityLayout.BlockHalf, w = CityLayout.SidewalkW, band = bh - w / 2;
            float inner = 2 * CityLayout.InteriorHalf;
            foreach (float bx in CityLayout.Blocks)
                foreach (float bz in CityLayout.Blocks)
                {
                    var g = Group($"Block_{bx}_{bz}", blocks).transform;
                    Box("N", g, new Vector3(bx, sy, bz + band), new Vector3(2 * bh, sh, w), sw, side: curb);
                    Box("S", g, new Vector3(bx, sy, bz - band), new Vector3(2 * bh, sh, w), sw, side: curb);
                    Box("E", g, new Vector3(bx + band, sy, bz), new Vector3(w, sh, inner), sw, side: curb);
                    Box("W", g, new Vector3(bx - band, sy, bz), new Vector3(w, sh, inner), sw, side: curb);
                    if (!CityLayout.IsPark(bx, bz))
                        Box($"Lot_{bx}_{bz}", lots, new Vector3(bx, sy, bz), new Vector3(inner, sh, inner), lot); // 걸을 수 없는 건물 부지
                }
        }

        // ---------------------------------------------------------------- 횡단보도
        static void BuildCrosswalks(Transform env, Transform walk)
        {
            var white = CityMaterials.TexM("CrosswalkWhite", "RoadPaint", 5f, new Color(0.96f, 0.96f, 0.94f), new Color(0.93f, 0.93f, 0.92f), 1f, 1f, 1f, "Road012A");
            var stripes = Group("CrosswalkStripes", env).transform;
            var slabs = Group("Crosswalks", walk).transform;
            float rh = CityLayout.RoadHalf, off = CityLayout.WalkOffset, w = CityLayout.SidewalkW, max = CityLayout.Lines.Last(), min = CityLayout.Lines.First();
            foreach (float cx in CityLayout.Lines)
                foreach (float cz in CityLayout.Lines)
                {
                    var arms = new List<(string n, Vector3 c, bool alongX)>();
                    if (cz < max) arms.Add(("N", new Vector3(cx, 0, cz + off), true));
                    if (cz > min) arms.Add(("S", new Vector3(cx, 0, cz - off), true));
                    if (cx < max) arms.Add(("E", new Vector3(cx + off, 0, cz), false));
                    if (cx > min) arms.Add(("W", new Vector3(cx - off, 0, cz), false));
                    foreach (var a in arms)
                    {
                        // 보이지 않는 보행 판 (도로 위 2cm) → NavMesh가 길을 건널 수 있는 곳
                        Vector3 size = a.alongX ? new Vector3(2 * rh, 0.12f, w) : new Vector3(w, 0.12f, 2 * rh);
                        Box($"XW_{cx}_{cz}_{a.n}", slabs, a.c + new Vector3(0, -0.04f, 0), size, null, true, false);
                        for (int i = 0; i < 8; i++)
                        {
                            float t = -rh + 0.5f + i * 1.0f;
                            Vector3 p = a.c + (a.alongX ? new Vector3(t, 0.026f, 0) : new Vector3(0, 0.026f, t));
                            Vector3 s = a.alongX ? new Vector3(0.5f, 0.01f, w - 0.2f) : new Vector3(w - 0.2f, 0.01f, 0.5f);
                            Box("Stripe", stripes, p, s, white, false);
                        }
                    }
                }
        }

        // ---------------------------------------------------------------- 도로 장식 (모두 높이 4mm 이하, 콜라이더 없음 → NavMesh·GT 영향 없음)
        // 연석 윗돌(인도 가장자리), 정지선, 횡단보도 앞 점자블록
        static void BuildStreetDetails(Transform env)
        {
            var root = Group("StreetDetails", env).transform;
            var curbTop = CityMaterials.TexM("CurbTop", "Concrete049", 1f, new Color(1f, 1f, 0.98f), new Color(0.72f, 0.71f, 0.68f));
            var white = CityMaterials.TexM("CrosswalkWhite", "RoadPaint", 5f, new Color(0.96f, 0.96f, 0.94f), new Color(0.93f, 0.93f, 0.92f), 1f, 1f, 1f, "Road012A");
            var tactile = CityMaterials.TexM("Tactile", "Tactile", 0.6f, Color.white, new Color(0.9f, 0.75f, 0.15f), 0.3f);
            float bh = CityLayout.BlockHalf, y = H + 0.0015f, t = 0.003f, cw = 0.2f;
            foreach (float bx in CityLayout.Blocks)
                foreach (float bz in CityLayout.Blocks)
                {
                    Box("CurbTop", root, new Vector3(bx, y, bz + bh - cw / 2), new Vector3(2 * bh, t, cw), curbTop, false);
                    Box("CurbTop", root, new Vector3(bx, y, bz - bh + cw / 2), new Vector3(2 * bh, t, cw), curbTop, false);
                    Box("CurbTop", root, new Vector3(bx + bh - cw / 2, y, bz), new Vector3(cw, t, 2 * bh), curbTop, false);
                    Box("CurbTop", root, new Vector3(bx - bh + cw / 2, y, bz), new Vector3(cw, t, 2 * bh), curbTop, false);
                }
            float e = CityLayout.OuterRoadEdge;
            Box("CurbTop", root, new Vector3(0, y, e + cw / 2), new Vector3(2 * e, t, cw), curbTop, false);
            Box("CurbTop", root, new Vector3(0, y, -e - cw / 2), new Vector3(2 * e, t, cw), curbTop, false);
            Box("CurbTop", root, new Vector3(e + cw / 2, y, 0), new Vector3(cw, t, 2 * e), curbTop, false);
            Box("CurbTop", root, new Vector3(-e - cw / 2, y, 0), new Vector3(cw, t, 2 * e), curbTop, false);

            float rh = CityLayout.RoadHalf, off = CityLayout.WalkOffset, w = CityLayout.SidewalkW, max = CityLayout.Lines.Last(), min = CityLayout.Lines.First();
            float sl = off + w / 2 + 0.6f, ty = H + 0.0035f;
            foreach (float cx in CityLayout.Lines)
                foreach (float cz in CityLayout.Lines)
                {
                    // 정지선: 우측 통행 → 교차로로 들어오는 차로 쪽 절반
                    if (cz < max) Box("StopLine", root, new Vector3(cx - rh / 2, 0.006f, cz + sl), new Vector3(rh - 0.5f, 0.01f, 0.45f), white, false);
                    if (cz > min) Box("StopLine", root, new Vector3(cx + rh / 2, 0.006f, cz - sl), new Vector3(rh - 0.5f, 0.01f, 0.45f), white, false);
                    if (cx < max) Box("StopLine", root, new Vector3(cx + sl, 0.006f, cz + rh / 2), new Vector3(0.45f, 0.01f, rh - 0.5f), white, false);
                    if (cx > min) Box("StopLine", root, new Vector3(cx - sl, 0.006f, cz - rh / 2), new Vector3(0.45f, 0.01f, rh - 0.5f), white, false);
                    // 점자블록: 횡단보도 양 끝 인도 위 (연석에서 0.25m 안쪽, 깊이 0.6m)
                    float d = rh + 0.25f + 0.3f;
                    if (cz < max) foreach (float s in new[] { -1f, 1f }) Box("Tactile", root, new Vector3(cx + s * d, ty, cz + off), new Vector3(0.6f, 0.003f, w - 0.4f), tactile, false);
                    if (cz > min) foreach (float s in new[] { -1f, 1f }) Box("Tactile", root, new Vector3(cx + s * d, ty, cz - off), new Vector3(0.6f, 0.003f, w - 0.4f), tactile, false);
                    if (cx < max) foreach (float s in new[] { -1f, 1f }) Box("Tactile", root, new Vector3(cx + off, ty, cz + s * d), new Vector3(w - 0.4f, 0.003f, 0.6f), tactile, false);
                    if (cx > min) foreach (float s in new[] { -1f, 1f }) Box("Tactile", root, new Vector3(cx - off, ty, cz + s * d), new Vector3(w - 0.4f, 0.003f, 0.6f), tactile, false);
                }
        }

        // ---------------------------------------------------------------- 공원 (실종 시작 지점)
        static void BuildPark(Transform env, Transform walk)
        {
            float px = CityLayout.ParkCX, pz = CityLayout.ParkCZ, ih = CityLayout.InteriorHalf;
            var park = Group("Park", walk).transform;
            var grass = CityMaterials.TexM("ParkGrass", "Grass004", 2.5f, Color.white, new Color(0.30f, 0.55f, 0.25f));
            var path = CityMaterials.TexM("ParkPath", "Gravel005", 2f, new Color(1.0f, 0.90f, 0.74f), new Color(0.78f, 0.72f, 0.60f));
            var plaza = CityMaterials.Tex("Plaza", "Concrete049", new Vector2(4.5f, 4.5f), new Color(1.0f, 0.97f, 0.92f), new Color(0.78f, 0.72f, 0.60f));
            var hedge = CityMaterials.TexM("Hedge", "Grass004", 1.2f, new Color(0.45f, 0.62f, 0.40f), new Color(0.16f, 0.36f, 0.14f), 0.6f);
            var stone = CityMaterials.TexM("Stone", "Concrete049", 1.5f, new Color(0.95f, 0.94f, 0.92f), new Color(0.6f, 0.58f, 0.55f));
            var wood = CityMaterials.TexM("Wood", "Planks012", 1.2f, Color.white, new Color(0.45f, 0.30f, 0.16f));
            var trunk = CityMaterials.Tex("Trunk", "Bark014", new Vector2(1f, 2.5f), Color.white, new Color(0.35f, 0.24f, 0.14f));
            var leaf = CityMaterials.Tex("Leaves", "Grass004", new Vector2(5f, 3f), new Color(0.68f, 0.84f, 0.52f), new Color(0.20f, 0.45f, 0.18f), 0.6f);
            var water = Mat("Water", new Color(0.20f, 0.32f, 0.40f), 0.92f);
            float sh = H + 0.1f, sy = (H - 0.1f) / 2;
            Box("Grass", park, new Vector3(px, sy, pz), new Vector3(2 * ih, sh, 2 * ih), grass);
            var deco = Group("ParkPaths", env).transform;
            Box("PathNS", deco, new Vector3(px, H + 0.004f, pz), new Vector3(2.6f, 0.01f, 2 * ih), path, false);
            Box("PathEW", deco, new Vector3(px, H + 0.004f, pz), new Vector3(2 * ih, 0.01f, 2.6f), path, false);
            Prim(PrimitiveType.Cylinder, "Plaza", deco, new Vector3(px, H + 0.006f, pz), new Vector3(9f, 0.005f, 9f), plaza, false);

            // 산울타리: 문(가운데 6m)만 뚫림
            var hedges = Group("Hedges", park).transform;
            float gate = 3f, hh = 0.9f, ht = 0.6f;
            void HedgeLine(Vector3 a, Vector3 b)
            {
                Vector3 c = (a + b) / 2, d = b - a;
                var go = Box("Hedge", hedges, c + Vector3.up * (H + hh / 2), new Vector3(Mathf.Max(Mathf.Abs(d.x), ht), hh, Mathf.Max(Mathf.Abs(d.z), ht)), hedge);
                Obstacle(go);
            }
            foreach (float s in new[] { -1f, 1f })
            {
                float z = pz + s * (ih - ht / 2), x = px + s * (ih - ht / 2);
                HedgeLine(new Vector3(px - ih, 0, z), new Vector3(px - gate, 0, z));
                HedgeLine(new Vector3(px + gate, 0, z), new Vector3(px + ih, 0, z));
                HedgeLine(new Vector3(x, 0, pz - ih + ht), new Vector3(x, 0, pz - gate));
                HedgeLine(new Vector3(x, 0, pz + gate), new Vector3(x, 0, pz + ih - ht));
            }
            // 정문(북) 기둥
            foreach (float s in new[] { -1f, 1f })
                Obstacle(Box("GatePillar", park, new Vector3(px + s * (gate + 0.4f), H + 1.1f, pz + ih - 0.3f), new Vector3(0.7f, 2.2f, 0.7f), stone));

            // 나무 (가지 아래 2.4m 이상 → 밑으로 지나갈 수 있음)
            var trees = Group("Trees", park).transform;
            Vector2[] tp =
            {
                new Vector2(-12, 12), new Vector2(-6, 10), new Vector2(6, 10), new Vector2(12, 12), new Vector2(-13, 4), new Vector2(13, 4),
                new Vector2(-12, -12), new Vector2(-6, -10), new Vector2(6, -10), new Vector2(12, -12), new Vector2(-13, -4), new Vector2(13, -4),
            };
            var lumps = new[] { CityMeshes.LumpySphere(11), CityMeshes.LumpySphere(23), CityMeshes.LumpySphere(37) };
            int ti = 0;
            foreach (var t in tp)
            {
                var g = Group("Tree", trees);
                Prim(PrimitiveType.Cylinder, "Trunk", g.transform, new Vector3(px + t.x, H + 1.5f, pz + t.y), new Vector3(0.35f, 1.5f, 0.35f), trunk);
                // 수관: 콜라이더(구, 반지름 1.7)는 그대로 두고 렌더러만 끈 뒤, 그 안에 들어가는 울퉁불퉁한 덩어리 4개로 모양을 냄
                var canopy = Prim(PrimitiveType.Sphere, "Canopy", g.transform, new Vector3(px + t.x, H + 4.2f, pz + t.y), new Vector3(3.4f, 3.0f, 3.4f), leaf);
                canopy.GetComponent<MeshRenderer>().enabled = false;
                var c = canopy.transform.position;
                var rng = new System.Random(1000 + ti);
                Deco(PrimitiveType.Sphere, "Leaves", g.transform, c, new Vector3(2.8f, 2.4f, 2.8f), Quaternion.Euler(0, rng.Next(360), 0), leaf)
                    .GetComponent<MeshFilter>().sharedMesh = lumps[ti % 3];
                for (int k = 0; k < 3; k++)
                {
                    float a = (k * 120 + rng.Next(40)) * Mathf.Deg2Rad;
                    var off = new Vector3(Mathf.Cos(a) * 0.62f, 0.25f + 0.2f * (float)rng.NextDouble(), Mathf.Sin(a) * 0.62f);
                    float sc = 1.35f + 0.2f * (float)rng.NextDouble();
                    Deco(PrimitiveType.Sphere, "Leaves", g.transform, c + off, new Vector3(sc, sc * 0.9f, sc), Quaternion.Euler(rng.Next(360), rng.Next(360), 0), leaf)
                        .GetComponent<MeshFilter>().sharedMesh = lumps[(ti + k + 1) % 3];
                }
                Obstacle(g);
                ti++;
            }
            // 벤치
            var benches = Group("Benches", park).transform;
            foreach (var b in new[] { new Vector2(-4.5f, 3), new Vector2(4.5f, 3), new Vector2(-4.5f, -3), new Vector2(4.5f, -3) })
                Bench(benches, new Vector3(px + b.x, H, pz + b.y), b.x < 0 ? 90f : -90f, wood, stone);
            // 분수 (남쪽 길 위)
            var f = Group("Fountain", park);
            Prim(PrimitiveType.Cylinder, "Basin", f.transform, new Vector3(px, H + 0.3f, pz - 10f), new Vector3(4.4f, 0.3f, 4.4f), stone);
            Prim(PrimitiveType.Cylinder, "Water", f.transform, new Vector3(px, H + 0.61f, pz - 10f), new Vector3(3.9f, 0.01f, 3.9f), water, false);
            Obstacle(f);
        }

        static void Bench(Transform parent, Vector3 pos, float yaw, Material wood, Material metal)
        {
            var g = new GameObject("Bench");
            g.transform.SetParent(parent, false);
            g.transform.position = pos;
            g.transform.rotation = Quaternion.Euler(0, yaw, 0);
            void Part(string n, Vector3 lp, Vector3 s, Material m)
            {
                var p = GameObject.CreatePrimitive(PrimitiveType.Cube);
                p.name = n;
                p.transform.SetParent(g.transform, false);
                p.transform.localPosition = lp;
                p.transform.localScale = s;
                p.GetComponent<Renderer>().sharedMaterial = m;
                LocalUv(p, s);
                Static(p);
            }
            Part("Seat", new Vector3(0, 0.45f, 0), new Vector3(1.7f, 0.06f, 0.5f), wood);
            Part("Back", new Vector3(0, 0.75f, -0.22f), new Vector3(1.7f, 0.5f, 0.05f), wood);
            Part("LegL", new Vector3(-0.75f, 0.22f, 0), new Vector3(0.06f, 0.44f, 0.45f), metal);
            Part("LegR", new Vector3(0.75f, 0.22f, 0), new Vector3(0.06f, 0.44f, 0.45f), metal);
            Obstacle(g);
        }

        // ---------------------------------------------------------------- 주차 차량 (가림막 역할 포함)
        static void BuildVehicles(Transform env)
        {
            var root = Group("Vehicles", env).transform;
            foreach (var v in CityLayout.Vehicles())
            {
                var slotGo = new GameObject($"Vehicle_{v.SlotId}_{v.Category}");
                slotGo.transform.SetParent(root, false);
                slotGo.transform.position = new Vector3(v.CX, 0, v.CZ);
                bool alongX = v.SX > v.SZ;
                slotGo.transform.rotation = Quaternion.Euler(0, alongX ? 90f : 0f, 0);
                float len = Mathf.Max(v.SX, v.SZ), wid = Mathf.Min(v.SX, v.SZ);
                var slot = slotGo.AddComponent<BuildingSlot>();
                slot.slotId = v.SlotId; slot.category = v.Category; slot.footprint = new Vector2(wid, len); slot.height = v.Height;
                var ph = new GameObject("Placeholder");
                ph.transform.SetParent(slotGo.transform, false);
                bool truck = v.Category == "truck";
                var bodyCol = truck ? new Color(0.85f, 0.85f, 0.82f) : new Color(0.2f, 0.3f, 0.55f);
                GameObject Part(string n, Vector3 lp, Vector3 s, Material m)
                {
                    var p = GameObject.CreatePrimitive(PrimitiveType.Cube);
                    p.name = n;
                    p.transform.SetParent(ph.transform, false);
                    p.transform.localPosition = lp;
                    p.transform.localScale = s;
                    p.GetComponent<Renderer>().sharedMaterial = m;
                    LocalUv(p, s);
                    Static(p);
                    return p;
                }
                // 장식(콜라이더 없음): 바퀴·전조등·후미등 — 대부분 차체 박스 안쪽이라 가림 판정 차이는 무시할 수준
                var tire = Mat("Tire", new Color(0.07f, 0.07f, 0.075f), 0.3f);
                var hub = Mat("WheelHub", new Color(0.55f, 0.56f, 0.58f), 0.6f, 0.8f);
                var headL = Mat("HeadLight", new Color(0.95f, 0.95f, 0.9f), 0.9f);
                var tailL = Mat("TailLight", new Color(0.7f, 0.05f, 0.05f), 0.8f);
                void Wheels(float r, float w, params float[] zs)
                {
                    foreach (float z in zs)
                        foreach (float sx in new[] { -1f, 1f })
                        {
                            Deco(PrimitiveType.Cylinder, "Wheel", ph.transform, new Vector3(sx * (wid / 2 - w / 2 + 0.02f), r, z),
                                new Vector3(2 * r, w / 2, 2 * r), Quaternion.Euler(0, 0, 90), tire);
                            Deco(PrimitiveType.Cylinder, "Hub", ph.transform, new Vector3(sx * (wid / 2 + 0.03f), r, z),
                                new Vector3(1.1f * r, 0.012f, 1.1f * r), Quaternion.Euler(0, 0, 90), hub);
                        }
                }
                if (truck)
                {
                    // 짐칸: 옆면 = 회사 이름 패널, 뒷면 = 문 (TruckCargo 아틀라스). 콜라이더는 그대로
                    var cmat = CityMaterials.Tex("TruckCargo", "TruckCargo", Vector2.one, Color.white, bodyCol, 0.5f);
                    var cargo = Part("Cargo", new Vector3(0, v.Height * 0.55f, -len * 0.12f), new Vector3(wid, v.Height * 0.85f, len * 0.76f), cmat);
                    var plain = (new Vector2(0.02f, 0.05f), new Vector2(0.06f, 0.25f));
                    var mbc = new MeshBuilder();
                    mbc.Box(Vector3.zero, Vector3.one, cmat, n => Mathf.Abs(n.x) > 0.5f ? (Vector2.zero, new Vector2(0.75f, 1f))
                        : (n.z < -0.5f ? (new Vector2(0.75f, 0f), Vector2.one) : plain), bottom: true);
                    cargo.GetComponent<MeshFilter>().sharedMesh = mbc.ToMesh("Cargo", out _);
                    cargo.GetComponent<MeshRenderer>().sharedMaterial = cmat;
                    Part("Cab", new Vector3(0, v.Height * 0.38f, len * 0.38f), new Vector3(wid, v.Height * 0.62f, len * 0.22f), Mat("TruckCab", new Color(0.2f, 0.35f, 0.6f), 0.7f, 0.3f));
                    Deco(PrimitiveType.Cube, "Windshield", ph.transform, new Vector3(0, v.Height * 0.55f, len * 0.49f + 0.01f), new Vector3(wid * 0.85f, v.Height * 0.22f, 0.02f), Quaternion.identity, Mat("Glass", new Color(0.08f, 0.10f, 0.12f), 0.95f));
                    Wheels(0.45f, 0.3f, len * 0.36f, -len * 0.28f, -len * 0.42f);
                    foreach (float sx in new[] { -1f, 1f })
                    {
                        Deco(PrimitiveType.Cube, "HeadLight", ph.transform, new Vector3(sx * (wid / 2 - 0.25f), 0.7f, len / 2 + 0.01f), new Vector3(0.3f, 0.15f, 0.03f), Quaternion.identity, headL);
                        Deco(PrimitiveType.Cube, "TailLight", ph.transform, new Vector3(sx * (wid / 2 - 0.2f), 0.6f, -len / 2 - 0.01f), new Vector3(0.2f, 0.25f, 0.03f), Quaternion.identity, tailL);
                    }
                }
                else
                {
                    Part("Body", new Vector3(0, 0.45f, 0), new Vector3(wid, 0.6f, len), Mat("CarBody", bodyCol, 0.75f, 0.35f));
                    Part("Cabin", new Vector3(0, 1.1f, -0.2f), new Vector3(wid * 0.9f, 0.7f, len * 0.5f), Mat("Glass", new Color(0.08f, 0.10f, 0.12f), 0.95f));
                    Wheels(0.32f, 0.22f, len / 2 - 0.8f, -len / 2 + 0.8f);
                    foreach (float sx in new[] { -1f, 1f })
                    {
                        Deco(PrimitiveType.Cube, "HeadLight", ph.transform, new Vector3(sx * (wid / 2 - 0.25f), 0.55f, len / 2 + 0.01f), new Vector3(0.32f, 0.12f, 0.03f), Quaternion.identity, headL);
                        Deco(PrimitiveType.Cube, "TailLight", ph.transform, new Vector3(sx * (wid / 2 - 0.2f), 0.6f, -len / 2 - 0.01f), new Vector3(0.25f, 0.12f, 0.03f), Quaternion.identity, tailL);
                    }
                }
                slot.current = ph;
            }
        }

        // ---------------------------------------------------------------- 웨이포인트
        static GameObject BuildWaypoints()
        {
            var root = new GameObject("Waypoints");
            foreach (var w in CityLayout.AllWaypoints())
            {
                var go = new GameObject("WP_" + w.Id);
                go.transform.SetParent(root.transform, false);
                go.transform.position = new Vector3(w.X, H, w.Z);
                var wp = go.AddComponent<Waypoint>();
                wp.id = w.Id; wp.displayName = w.NameKo; wp.isPlace = w.IsPlace; wp.aliases = w.Aliases ?? new string[0];
                wp.radius = w.Id == "park_center" ? 3f : (w.IsPlace ? 1.0f : 1.2f);
            }
            return root;
        }

        // ---------------------------------------------------------------- CCTV
        static GameObject BuildCameras(Transform walk)
        {
            var root = new GameObject("CCTV");
            var poles = Group("CctvPoles", walk).transform;
            var metal = PoleMetal;
            var housing = Mat("CctvHousing", new Color(0.9f, 0.9f, 0.88f), 0.4f);
            foreach (var c in CityLayout.Cameras)
            {
                var go = new GameObject(c.Id);
                go.transform.SetParent(root.transform, false);
                go.transform.position = new Vector3(c.X, c.Height, c.Z);
                go.transform.rotation = Quaternion.Euler(c.Pitch, c.Yaw, 0);
                var cam = go.AddComponent<Camera>();
                cam.fieldOfView = c.Fov;
                cam.nearClipPlane = 0.2f;
                cam.farClipPlane = 250f;
                cam.enabled = false; // ScenarioRunner가 RenderTexture를 붙이고 켬
                CityVisuals.ConfigureCamera(cam); // 후처리(Volume) 켜기
                var cc = go.AddComponent<CctvCamera>();
                cc.id = c.Id; cc.displayName = c.NameKo;
                // 하우징 (렌즈 뒤, 화면에 안 보임)
                var hs = GameObject.CreatePrimitive(PrimitiveType.Cube);
                hs.name = "Housing";
                hs.transform.SetParent(go.transform, false);
                hs.transform.localPosition = new Vector3(0, 0.02f, -0.28f);
                hs.transform.localScale = new Vector3(0.16f, 0.14f, 0.42f);
                hs.GetComponent<Renderer>().sharedMaterial = housing;
                Object.DestroyImmediate(hs.GetComponent<Collider>());
                // 기둥: 카메라 뒤 0.45m, 수직
                Vector3 back = -new Vector3(Mathf.Sin(c.Yaw * Mathf.Deg2Rad), 0, Mathf.Cos(c.Yaw * Mathf.Deg2Rad)) * 0.45f;
                var pole = Prim(PrimitiveType.Cylinder, "Pole_" + c.Id, poles, new Vector3(c.X, (c.Height + 0.1f) / 2, c.Z) + back,
                    new Vector3(0.12f, (c.Height + 0.1f) / 2, 0.12f), metal);
                Obstacle(pole);
            }
            return root;
        }

        // ---------------------------------------------------------------- 가로등
        static void BuildLamps(Transform walk, GameObject camRoot)
        {
            var root = Group("Lamps", walk).transform;
            var metal = PoleMetal;
            var lampHead = Mat("LampHead", new Color(0.95f, 0.93f, 0.8f), 0.6f);
            var avoid = CityLayout.Cameras.Select(c => new Vector2(c.X, c.Z))
                .Concat(CityLayout.AllWaypoints().Select(w => new Vector2(w.X, w.Z))).ToList();
            float edge = CityLayout.BlockHalf - 0.35f; // 연석 쪽
            foreach (float bx in CityLayout.Blocks)
                foreach (float bz in CityLayout.Blocks)
                    foreach (float t in new[] { -12f, 0f, 12f })
                    {
                        var pts = new[]
                        {
                            new Vector2(bx + t, bz + edge), new Vector2(bx + t, bz - edge),
                            new Vector2(bx + edge, bz + t), new Vector2(bx - edge, bz + t),
                        };
                        foreach (var p in pts)
                        {
                            if (avoid.Any(a => Vector2.Distance(a, p) < 4f)) continue;
                            var g = Group("Lamp", root);
                            Prim(PrimitiveType.Cylinder, "Pole", g.transform, new Vector3(p.x, H + 2.5f, p.y), new Vector3(0.14f, 2.5f, 0.14f), metal);
                            Prim(PrimitiveType.Cube, "Head", g.transform, new Vector3(p.x, H + 5.05f, p.y), new Vector3(0.5f, 0.15f, 0.5f), lampHead, false);
                            Obstacle(g);
                        }
                    }
        }

        // ---------------------------------------------------------------- 버스정류장
        static void BuildBusStop(Transform walk)
        {
            var wp = CityLayout.Places.First(p => p.Id == "bus_stop_1");
            var g = Group("BusStopShelter", walk);
            var metal = PoleMetal;
            var roof = Mat("ShelterRoof", new Color(0.2f, 0.45f, 0.35f), 0.5f);
            float x = wp.X + 1.2f; // 건물 쪽 가장자리
            foreach (float dz in new[] { -1.8f, 1.8f })
                Prim(PrimitiveType.Cylinder, "Post", g.transform, new Vector3(x + 0.2f, H + 1.25f, wp.Z + dz), new Vector3(0.1f, 1.25f, 0.1f), metal);
            Box("Roof", g.transform, new Vector3(x - 0.3f, H + 2.55f, wp.Z), new Vector3(1.6f, 0.1f, 4.2f), roof);
            Box("Sign", g.transform, new Vector3(x + 0.2f, H + 1.9f, wp.Z + 2.3f), new Vector3(0.08f, 0.8f, 0.5f), Mat("Sign_bus", new Color(0.15f, 0.35f, 0.75f)));
            Obstacle(g);
        }

        // ---------------------------------------------------------------- 조명·카메라·실행기
        static Material PoleMetal => Mat("PoleMetal", new Color(0.32f, 0.33f, 0.35f), 0.55f, 0.5f);

        static Light BuildLighting()
        {
            var go = new GameObject("Sun");
            var l = go.AddComponent<Light>();
            l.type = LightType.Directional;
            l.shadows = LightShadows.Soft;
            l.shadowBias = 0.05f;
            l.shadowNormalBias = 0.4f;
            LightingPresets.Apply("day", l);   // 실행 때와 같은 값 (ScenarioRunner가 시나리오 lighting으로 다시 적용)
            CityVisuals.ApplyEnvironment(l);   // HDRI 하늘 + 하늘 환경광·반사
            return l;
        }

        static Camera BuildOverviewCamera()
        {
            var go = new GameObject("OverviewCamera");
            go.tag = "MainCamera";
            go.transform.position = new Vector3(0, 115, -125);
            go.transform.LookAt(new Vector3(0, 0, -8));
            var cam = go.AddComponent<Camera>();
            cam.fieldOfView = 50;
            cam.farClipPlane = 600;
            cam.depth = -10;
            CityVisuals.ConfigureCamera(cam);
            go.AddComponent<AudioListener>();
            return cam;
        }

        static void BuildRunner(Light sun, Camera overview)
        {
            var go = new GameObject("ScenarioRunner");
            var spawner = go.AddComponent<Spawner>();
            var r = go.AddComponent<ScenarioRunner>();
            r.spawner = spawner;
            r.sun = sun;
            r.overviewCamera = overview;
            r.scenario = AssetDatabase.LoadAssetAtPath<TextAsset>(DefaultScenario);
            var spec = MapSpec.FromCenter(0, 0, 180, 180, 8);
            r.mapCenter = new Vector2((float)spec.CenterX, (float)spec.CenterY);
        }
    }
}
