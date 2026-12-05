// 메뉴 CSE451/Setup Character Prefabs: Assets/Characters/<pid>/<pid>.glb|fbx|obj (리깅 없는 정적 메시) → <pid>.prefab
// 구조: <pid>(PersonAgent + NavMeshAgent + CapsuleCollider(가림 판정, 몸통 크기)) / Visual(WalkBob) / 모델(정규화: 발 y=0, x·z 중앙, +z 정면, 연령·성별 목표 키)
// 방향·크기가 틀린 모델은 Assets/Characters/character_overrides.json 의 yaw/height/scale로 보정. 애니메이션은 보류
using System.IO;
using System.Linq;
using System.Text;
using CSE451.Core;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEngine;
using UnityEngine.AI;

namespace CSE451.EditorTools
{
    public static class CharacterPrefabBuilder
    {
        public const string CharDir = "Assets/Characters";
        public const string OverridesPath = CharDir + "/character_overrides.json";
        static readonly string[] ModelExt = { ".glb", ".gltf", ".fbx", ".obj" };

        const string OverridesTemplate = @"{
  ""_note"": ""캐릭터 모델 보정. yaw = 모델을 y축으로 돌릴 각도(도, 정면이 +z가 되게), height = 목표 키(m, 없으면 연령·성별 표), scale = 키 대신 고정 배율. default는 모든 인물에 먼저 적용"",
  ""default"": { ""yaw"": 0 },
  ""P00"": { ""yaw"": 180, ""height"": 1.6 }
}
";

        [MenuItem("CSE451/Setup Character Prefabs", priority = 20)]
        public static void SetupAll()
        {
            if (!AssetDatabase.IsValidFolder(CharDir))
            {
                AssetDatabase.CreateFolder("Assets", "Characters");
                EditorUtility.DisplayDialog("CSE451", "Assets/Characters/<pid>/<pid>.glb 형태로 모델을 넣은 뒤 다시 실행하세요.", "확인");
            }
            string report = BuildAll(out int ok);
            EditorUtility.DisplayDialog("CSE451", $"프리팹 {ok}개 생성/갱신 (Console에 상세)\n\n{report}", "확인");
        }

        // 배치 모드: Unity -batchmode -projectPath <unity-virtual-world> -executeMethod CSE451.EditorTools.CharacterPrefabBuilder.BatchSetup -quit
        public static void BatchSetup()
        {
            BuildAll(out int ok);
            if (ok == 0) EditorApplication.Exit(1);
        }

        public static string BuildAll(out int ok)
        {
            ok = 0;
            if (!AssetDatabase.IsValidFolder(CharDir)) return "Assets/Characters 없음";
            if (!File.Exists(OverridesPath))
            {
                File.WriteAllText(OverridesPath, OverridesTemplate, new UTF8Encoding(false));
                AssetDatabase.ImportAsset(OverridesPath);
            }
            JObject ov;
            try { ov = JsonUtil.ParseObject(File.ReadAllText(OverridesPath)); }
            catch (System.Exception e) { Debug.LogError("[CSE451] character_overrides.json 오류: " + e.Message); return "character_overrides.json 오류: " + e.Message; }
            PersonCatalogData cat = null;
            try { cat = PersonCatalogData.Parse(File.ReadAllText(ProjectPaths.Resolve("../asset-gen/persons.json"))); }
            catch (System.Exception e) { Debug.LogWarning("[CSE451] persons.json 읽기 실패 (기본 키 1.70m 사용): " + e.Message); }

            var report = new StringBuilder();
            foreach (var folder in AssetDatabase.GetSubFolders(CharDir).OrderBy(f => f))
            {
                string pid = Path.GetFileName(folder);
                try
                {
                    string msg = SetupOne(folder, pid, cat, ov);
                    report.AppendLine($"{pid}: {msg}");
                    if (msg.StartsWith("OK")) ok++;
                }
                catch (System.Exception e)
                {
                    report.AppendLine($"{pid}: 오류 {e.Message}");
                    Debug.LogException(e);
                }
            }
            AssetDatabase.SaveAssets();
            Debug.Log("[CSE451] Setup Character Prefabs\n" + report);
            return report.ToString();
        }

        static string FindModel(string folder, string pid)
        {
            var paths = Directory.GetFiles(folder)
                .Where(p => ModelExt.Contains(Path.GetExtension(p).ToLowerInvariant()))
                .Select(p => p.Replace('\\', '/')).OrderBy(p => p).ToList();
            return paths.FirstOrDefault(p => Path.GetFileNameWithoutExtension(p) == pid) ?? paths.FirstOrDefault();
        }

        static float? Num(JObject o, string k) => o != null && o[k] != null && o[k].Type != JTokenType.Null ? (float?)(float)o[k] : null;

        static string SetupOne(string folder, string pid, PersonCatalogData cat, JObject overrides)
        {
            string modelPath = FindModel(folder, pid);
            if (modelPath == null) return "모델 파일(.glb/.fbx/.obj) 없음 (건너뜀)";
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(modelPath);
            if (model == null) return $"모델을 GameObject로 불러오지 못함: {modelPath} (GLB면 glTFast 패키지 설치 확인)";

            var def = overrides["default"] as JObject;
            var mine = overrides[pid] as JObject;
            float yaw = Num(mine, "yaw") ?? Num(def, "yaw") ?? 0f;
            float? scaleOv = Num(mine, "scale") ?? Num(def, "scale");
            var entry = cat?.Get(pid);
            float targetH = Num(mine, "height") ?? (entry != null ? PlaceholderMannequin.HeightFor(entry) : 1.70f);

            // 조립
            var root = new GameObject(pid);
            var visual = new GameObject("Visual");
            visual.transform.SetParent(root.transform, false);
            var inst = PrefabUtility.InstantiatePrefab(model) as GameObject;
            if (inst == null) inst = Object.Instantiate(model);
            // 모델 프리팹 연결을 풀어 자유롭게 수정 (메시·머티리얼은 원본 에셋을 그대로 참조). 모델 교체 후엔 메뉴를 다시 실행
            if (PrefabUtility.IsPartOfPrefabInstance(inst))
                PrefabUtility.UnpackPrefabInstance(inst, PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);
            inst.name = "Model";
            inst.transform.SetParent(visual.transform, false);
            inst.transform.localPosition = Vector3.zero;
            inst.transform.localRotation = Quaternion.Euler(0, yaw, 0);
            inst.transform.localScale = Vector3.one;
            // 모델에 붙어 온 콜라이더/애니메이터는 제거 (가림 판정은 루트 캡슐로)
            foreach (var c in inst.GetComponentsInChildren<Collider>()) Object.DestroyImmediate(c);
            foreach (var a in inst.GetComponentsInChildren<Animator>()) Object.DestroyImmediate(a);

            var b = Bounds(inst);
            if (b.size.y < 1e-4f) { Object.DestroyImmediate(root); return "렌더러가 없거나 크기 0"; }
            float s = scaleOv ?? targetH / b.size.y;
            inst.transform.localScale = Vector3.one * s;
            b = Bounds(inst);
            inst.transform.position += new Vector3(-b.center.x, -b.min.y, -b.center.z) + root.transform.position;
            b = Bounds(inst);
            float height = b.size.y;
            visual.AddComponent<WalkBob>();

            var pa = root.AddComponent<PersonAgent>();
            pa.pid = pid;
            pa.role = entry?.Role ?? "normal";
            pa.attributesJson = entry != null ? entry.Attributes.ToString(Newtonsoft.Json.Formatting.None) : "{}";
            pa.height = height;
            PersonAgent.SampleMeshPoints(pa); // GT 점 미리 저장 (런타임에 메시를 읽지 않아도 됨)
            var agent = root.AddComponent<NavMeshAgent>();
            agent.radius = 0.28f;
            agent.height = Mathf.Max(1f, height);
            agent.baseOffset = 0;
            // 가림 판정 캡슐: 몸통 높이 정점의 폭·깊이로 계산한 반지름 (SampleMeshPoints, Spawner와 같은 값)
            var cc = root.AddComponent<CapsuleCollider>();
            cc.height = height;
            cc.radius = pa.occluderRadius > 0 ? pa.occluderRadius : 0.2f;
            cc.center = new Vector3(0, height * 0.5f, 0);

            string prefabPath = $"{folder}/{pid}.prefab";
            float capR = cc.radius;
            int nPts = pa.gtSampleLocals.Count, nVis = pa.gtVisIndices.Count;
            PrefabUtility.SaveAsPrefabAsset(root, prefabPath);
            Object.DestroyImmediate(root);
            return $"OK {prefabPath} 키 {height:F2}m (목표 {targetH:F2}) 배율 ×{s:F3} yaw {yaw:F0}° 폭 {b.size.x:F2}×{b.size.z:F2}m 발 y={b.min.y:F3} 캡슐 r={capR:F2} GT점 {nPts}개(가시율 {nVis})";
        }

        static Bounds Bounds(GameObject go)
        {
            var rs = go.GetComponentsInChildren<Renderer>();
            if (rs.Length == 0) return new Bounds(go.transform.position, Vector3.zero);
            var b = rs[0].bounds;
            foreach (var r in rs) b.Encapsulate(r.bounds);
            return b;
        }
    }
}
