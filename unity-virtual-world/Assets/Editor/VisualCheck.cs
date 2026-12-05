// 메뉴 CSE451/Visuals/Render Visual Check Stills: 도시를 다시 만들고 CCTV 8대 + 전경 카메라 스틸(1280×720 PNG)을 저장
// 배치 모드: -executeMethod CSE451.EditorTools.VisualCheck.BatchRender -visualOut <폴더> -visualTag <before|after> [-visualNoBuild]
// 사람 대신 자리표시 마네킹을 카메라마다 3명씩 고정 위치에 세운다 (씬에는 저장하지 않음)
// 캐릭터 QC: -executeMethod CSE451.EditorTools.VisualCheck.BatchCharacterQC -qcOut <폴더> → 프리팹별 정면·측면·후면 + CCTV 스틸 2장 + 치수표
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using CSE451.Core;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.AI;
using Debug = UnityEngine.Debug;

namespace CSE451.EditorTools
{
    public static class VisualCheck
    {
        const int W = 1280, Hgt = 720;

        [MenuItem("CSE451/Visuals/Render Visual Check Stills", priority = 52)]
        public static void RenderMenu()
        {
            if (EditorApplication.isPlaying) { EditorUtility.DisplayDialog("CSE451", "플레이 모드를 끄고 실행하세요.", "확인"); return; }
            if (!EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
            string dir = Path.Combine(ProjectPaths.ProjectDir, "Logs", "VisualCheck");
            Run(dir, "still", true);
            EditorUtility.RevealInFinder(dir);
        }

        public static void BatchRender()
        {
            try
            {
                string outDir = Arg("-visualOut") ?? Path.Combine(ProjectPaths.ProjectDir, "Logs", "VisualCheck");
                string tag = Arg("-visualTag") ?? "still";
                bool build = !Environment.GetCommandLineArgs().Contains("-visualNoBuild");
                Run(outDir, tag, build);
            }
            catch (Exception e)
            {
                Debug.LogError("[VisualCheck] 실패: " + e);
                EditorApplication.Exit(1);
            }
        }

        // 배치 모드 SMOKE 실행 검증: -executeMethod CSE451.EditorTools.VisualCheck.BatchSmoke -smokeOut <폴더> (‑quit 없이)
        // -smokeForcePlaceholders: 캐릭터 프리팹이 있어도 마네킹으로 (같은 시나리오로 실제 모델 vs 마네킹 비교용)
        // 씬은 저장하지 않고 ScenarioRunner.outputRoot만 바꿔 플레이 → 끝나면(에디트 모드 복귀) 에디터 종료. 25분 넘으면 강제 종료
        public const string SmokeKey = "CSE451.VisualSmoke";
        public static void BatchSmoke()
        {
            try
            {
                string outRoot = Arg("-smokeOut") ?? Path.Combine(ProjectPaths.ProjectDir, "Logs", "VisualSmoke");
                Directory.CreateDirectory(outRoot);
                EditorSceneManager.OpenScene(CityBlockoutBuilder.ScenePath);
                var runner = UnityEngine.Object.FindAnyObjectByType<ScenarioRunner>();
                runner.scenario = AssetDatabase.LoadAssetAtPath<TextAsset>(Arg("-smokeScenario") ?? "Assets/Scenarios/smoke_120s.json");
                runner.scenarioPathOverride = "";
                runner.outputRoot = outRoot;
                runner.stopPlayModeWhenDone = true;
                var spawner = UnityEngine.Object.FindAnyObjectByType<Spawner>();
                if (spawner != null) spawner.forcePlaceholders = Environment.GetCommandLineArgs().Contains("-smokeForcePlaceholders");
                SessionState.SetBool(SmokeKey, true);
                SessionState.SetFloat(SmokeKey + ".t0", (float)EditorApplication.timeSinceStartup);
                // -smokeTimeoutMin <분>: 강제 종료 시간 (기본 25분, 600초 시나리오는 더 길게)
                float limitMin = float.TryParse(Arg("-smokeTimeoutMin"), out float m) && m > 0 ? m : 25f;
                SessionState.SetFloat(SmokeKey + ".limit", limitMin * 60f);
                VisualSmokeHook.Hook();
                Debug.Log("[VisualCheck] SMOKE 플레이 시작 → " + outRoot);
                EditorApplication.isPlaying = true;
            }
            catch (Exception e)
            {
                Debug.LogError("[VisualCheck] SMOKE 실패: " + e);
                EditorApplication.Exit(1);
            }
        }

        static string Arg(string name)
        {
            var a = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(a, name);
            return i >= 0 && i + 1 < a.Length ? a[i + 1] : null;
        }

        public static void Run(string outDir, string tag, bool build)
        {
            Directory.CreateDirectory(outDir);
            var sw = Stopwatch.StartNew();
            if (build) CityBlockoutBuilder.Build();
            else EditorSceneManager.OpenScene(CityBlockoutBuilder.ScenePath);
            Debug.Log($"[VisualCheck] 도시 준비 {sw.Elapsed.TotalSeconds:F1}s");
            ShaderUtil.allowAsyncCompilation = false;
            var sun = RenderSettings.sun != null ? RenderSettings.sun : UnityEngine.Object.FindAnyObjectByType<Light>();
            LightingPresets.Apply("day", sun);   // ScenarioRunner와 같은 조명 (기본 시나리오 lighting = day)

            var people = SpawnMannequins();
            var report = new StringBuilder();
            try
            {
                var cams = UnityEngine.Object.FindObjectsByType<CctvCamera>().OrderBy(c => c.id, StringComparer.Ordinal).ToList();
                foreach (var c in cams)
                {
                    double ms = RenderToPng(c.Cam, Path.Combine(outDir, $"{tag}_{c.id}.png"));
                    report.AppendLine($"{c.id}\t{ms:F1} ms/frame");
                }
                if (int.TryParse(Arg("-visualTiming") ?? "", out int rounds) && rounds > 0)
                    report.AppendLine(TimeRounds(cams.Select(c => c.Cam).ToList(), rounds));
                var ov = UnityEngine.Object.FindObjectsByType<Camera>().FirstOrDefault(c => c.name == "OverviewCamera");
                if (ov != null)
                {
                    double ms = RenderToPng(ov, Path.Combine(outDir, $"{tag}_overview.png"));
                    report.AppendLine($"overview\t{ms:F1} ms/frame");
                }
            }
            finally
            {
                foreach (var p in people) if (p != null) UnityEngine.Object.DestroyImmediate(p);
            }
            File.WriteAllText(Path.Combine(outDir, $"{tag}_timing.txt"), report.ToString());
            string dump = Arg("-visualDumpColliders");
            if (!string.IsNullOrEmpty(dump)) DumpColliders(dump);
            Debug.Log($"[VisualCheck] 완료 → {outDir}\n{report}");
        }

        // GT·NavMesh 입력 비교용: 모든 콜라이더(경로·종류·월드 범위) + NavMesh 지문을 텍스트로
        public static void DumpColliders(string path)
        {
            string P(Transform t) => t.parent == null ? t.name : P(t.parent) + "/" + t.name;
            string V(Vector3 v) => $"({v.x:F3},{v.y:F3},{v.z:F3})";
            Physics.SyncTransforms();
            string Shape(Collider c) => c switch
            {
                BoxCollider b => $"box{V(b.center)}{V(b.size)}",
                SphereCollider sp => $"sphere{V(sp.center)}r{sp.radius:F3}",
                CapsuleCollider cp => $"capsule{V(cp.center)}r{cp.radius:F3}h{cp.height:F3}d{cp.direction}",
                MeshCollider mc => $"mesh{(mc.sharedMesh != null ? mc.sharedMesh.vertexCount : 0)}",
                _ => "?",
            };
            var lines = UnityEngine.Object.FindObjectsByType<Collider>(FindObjectsInactive.Include)
                .Where(c => c.GetComponentInParent<PersonAgent>() == null)
                .Select(c => $"{P(c.transform)}\t{c.GetType().Name}\t{c.enabled}\t{c.isTrigger}\t{Shape(c)}\tpos{V(c.transform.position)}" +
                             $"\trot{V(c.transform.eulerAngles)}\tscl{V(c.transform.lossyScale)}\tb{V(c.bounds.center)}{V(c.bounds.size)}")
                .OrderBy(x => x, StringComparer.Ordinal).ToList();
            var tri = NavMesh.CalculateTriangulation();
            double sum = 0;
            foreach (var v in tri.vertices) sum += v.x * 1.31 + v.y * 7.7 + v.z * 0.37;
            lines.Insert(0, $"# navmesh verts={tri.vertices.Length} idx={tri.indices.Length} sum={sum:F2}");
            lines.Insert(1, $"# colliders={lines.Count - 1} cams=" + string.Join(";", UnityEngine.Object.FindObjectsByType<CctvCamera>()
                .OrderBy(c => c.id, StringComparer.Ordinal).Select(c => $"{c.id}{V(c.transform.position)}{V(c.transform.eulerAngles)}fov{c.Cam.fieldOfView:F1}")));
            File.WriteAllLines(path, lines);
            Debug.Log($"[VisualCheck] 콜라이더 {lines.Count - 2}개 → {path}");
        }

        // CCTV 8대를 한 바퀴씩 렌더(+동기 읽기) → 한 프레임(8대) 시간의 중앙값·p90 (ms)
        static string TimeRounds(List<Camera> cams, int rounds)
        {
            var rts = cams.Select(c => RtUtil.Create(W, Hgt, "TimingRT")).ToList();
            Texture2D tex = null;
            var buf = new byte[W * Hgt * 4];
            var prev = cams.Select(c => c.targetTexture).ToList();
            var times = new List<double>();
            try
            {
                for (int i = 0; i < cams.Count; i++) { cams[i].targetTexture = rts[i]; cams[i].aspect = W / (float)Hgt; RtUtil.SetupUrp(cams[i], true); }
                for (int r = -3; r < rounds; r++)
                {
                    var sw = Stopwatch.StartNew();
                    for (int i = 0; i < cams.Count; i++) cams[i].Render();
                    for (int i = 0; i < cams.Count; i++) RtUtil.ReadPixelsInto(rts[i], ref tex, buf);
                    if (r >= 0) times.Add(sw.Elapsed.TotalMilliseconds);
                }
            }
            finally
            {
                for (int i = 0; i < cams.Count; i++) { cams[i].targetTexture = prev[i]; rts[i].Release(); UnityEngine.Object.DestroyImmediate(rts[i]); }
                if (tex != null) UnityEngine.Object.DestroyImmediate(tex);
            }
            times.Sort();
            return $"8cam_round\tmedian {times[times.Count / 2]:F1} ms\tp90 {times[(int)(times.Count * 0.9)]:F1} ms\tn={times.Count}";
        }

        // 카메라 하나를 RT로 렌더 → PNG. 반환값 = 프레임당 렌더+읽기 평균 ms (워밍업 제외)
        static double RenderToPng(Camera cam, string path, int reps = 12, int w = W, int h = Hgt)
        {
            var rt = RtUtil.Create(w, h, "VisualCheckRT");
            var prevT = cam.targetTexture;
            bool prevEn = cam.enabled;
            float prevAspect = cam.aspect;
            Texture2D tex = null;
            var buf = new byte[w * h * 4];
            try
            {
                cam.targetTexture = rt;
                cam.aspect = w / (float)h;
                RtUtil.SetupUrp(cam, true);
                for (int i = 0; i < 3; i++) { cam.Render(); RtUtil.ReadPixelsInto(rt, ref tex, buf); }
                var sw = Stopwatch.StartNew();
                for (int i = 0; i < reps; i++) { cam.Render(); RtUtil.ReadPixelsInto(rt, ref tex, buf); }
                double ms = sw.Elapsed.TotalMilliseconds / reps;
                File.WriteAllBytes(path, tex.EncodeToPNG());
                return ms;
            }
            finally
            {
                cam.targetTexture = prevT;
                cam.aspect = prevAspect;
                cam.enabled = prevEn;
                rt.Release();
                UnityEngine.Object.DestroyImmediate(rt);
                if (tex != null) UnityEngine.Object.DestroyImmediate(tex);
            }
        }

        // ---- 캐릭터 프리팹 QC ----
        public static void BatchCharacterQC()
        {
            try
            {
                string outDir = Arg("-qcOut") ?? Path.Combine(ProjectPaths.ProjectDir, "Logs", "CharacterQC");
                CharacterQC(outDir);
            }
            catch (Exception e)
            {
                Debug.LogError("[VisualCheck] 캐릭터 QC 실패: " + e);
                EditorApplication.Exit(1);
            }
        }

        // 도시 조명 아래에서 프리팹마다 정면·측면·후면(480×720) + CCTV 화면 2장(사람 8명씩) + 치수(키·발 높이·정면 방향·캡슐)
        public static void CharacterQC(string outDir)
        {
            Directory.CreateDirectory(outDir);
            EditorSceneManager.OpenScene(CityBlockoutBuilder.ScenePath);
            ShaderUtil.allowAsyncCompilation = false;
            var sun = RenderSettings.sun != null ? RenderSettings.sun : UnityEngine.Object.FindAnyObjectByType<Light>();
            LightingPresets.Apply("day", sun);
            var prefabs = AssetDatabase.GetSubFolders(CharacterPrefabBuilder.CharDir).OrderBy(f => f)
                .Select(f => AssetDatabase.LoadAssetAtPath<GameObject>($"{f}/{Path.GetFileName(f)}.prefab"))
                .Where(p => p != null).ToList();
            var report = new StringBuilder("pid\theight\tfeet_y\tcenter_xz\ttoe_fwd(+면 +z 정면)\tcapsule_r\tgt_pts\n");

            // 1) 정면·측면·후면: 카페거리 인도(19.5, 0)에 세우고 차도 쪽(+x)에서 1m 높이로 촬영 (배경 = 상가)
            var spot = new Vector3(19.5f, CityLayout.CurbH, 0f);
            var camGo = new GameObject("_QcCam");
            var cam = camGo.AddComponent<Camera>();
            cam.fieldOfView = 32f;
            cam.transform.position = spot + new Vector3(3.9f, 0.85f, 0f);
            cam.transform.LookAt(spot + new Vector3(0, 0.8f, 0));
            try
            {
                foreach (var pf in prefabs)
                {
                    var go = Spawn(pf, spot, 0f);
                    var pa = go.GetComponent<PersonAgent>();
                    report.AppendLine($"{pf.name}\t{Measure(go)}\t{go.GetComponent<CapsuleCollider>()?.radius:F2}\t{pa?.gtSampleLocals.Count}");
                    // 모델 정면은 +z → 카메라(+x 방향)를 보게 하려면 yaw 90
                    foreach (var (view, yaw) in new[] { ("front", 90f), ("side", 0f), ("back", 270f) })
                    {
                        go.transform.rotation = Quaternion.Euler(0, yaw, 0);
                        RenderToPng(cam, Path.Combine(outDir, $"{pf.name}_{view}.png"), 1, 480, 720);
                    }
                    UnityEngine.Object.DestroyImmediate(go);
                }
            }
            finally { UnityEngine.Object.DestroyImmediate(camGo); }

            // 2) CCTV 화면: cam01·cam03 앞 6~20m에 8명씩 (방향은 제각각)
            var cams = UnityEngine.Object.FindObjectsByType<CctvCamera>().ToDictionary(c => c.id);
            float[] dist = { 6f, 8f, 10f, 12f, 14f, 16f, 18f, 20f };
            float[] side = { -2f, 1.5f, -0.5f, 2.5f, -2.5f, 0.5f, -1.5f, 2f };
            int k = 0;
            foreach (var camId in new[] { "cam01", "cam03" })
            {
                if (!cams.TryGetValue(camId, out var cc)) continue;
                var t = cc.transform;
                var fwd = Vector3.ProjectOnPlane(t.forward, Vector3.up).normalized;
                var right = Vector3.Cross(Vector3.up, fwd);
                var placed = new List<GameObject>();
                for (int i = 0; i < dist.Length && k < prefabs.Count; i++, k++)
                {
                    var want = new Vector3(t.position.x, 0, t.position.z) + fwd * dist[i] + right * side[i];
                    if (!NavMesh.SamplePosition(want + Vector3.up * CityLayout.CurbH, out var hit, 4f, NavMesh.AllAreas)) continue;
                    placed.Add(Spawn(prefabs[k], hit.position, i * 47f + 20f));
                }
                RenderToPng(cc.Cam, Path.Combine(outDir, $"cctv_{camId}.png"), 1);
                foreach (var p in placed) UnityEngine.Object.DestroyImmediate(p);
            }
            File.WriteAllText(Path.Combine(outDir, "measure.tsv"), report.ToString());
            Debug.Log($"[VisualCheck] 캐릭터 QC {prefabs.Count}명 → {outDir}\n{report}");
        }

        static GameObject Spawn(GameObject prefab, Vector3 pos, float yaw)
        {
            var go = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            go.transform.SetPositionAndRotation(pos, Quaternion.Euler(0, yaw, 0));
            var agent = go.GetComponent<NavMeshAgent>();
            if (agent != null) agent.enabled = false; // 에디트 모드에선 필요 없음
            return go;
        }

        // 루트 기준 치수: 키, 발 높이(0이어야 함), 가로 중심, 발끝이 +z로 나왔는지(발 정점 z 평균 − 정강이 정점 z 평균)
        static string Measure(GameObject go)
        {
            Vector3 o = go.transform.position;
            float minY = float.MaxValue, maxY = float.MinValue, minX = float.MaxValue, maxX = float.MinValue, minZ = float.MaxValue, maxZ = float.MinValue;
            var pts = new List<Vector3>();
            foreach (var mf in go.GetComponentsInChildren<MeshFilter>())
                foreach (var v in mf.sharedMesh.vertices)
                {
                    var p = mf.transform.TransformPoint(v) - o;
                    pts.Add(p);
                    minY = Mathf.Min(minY, p.y); maxY = Mathf.Max(maxY, p.y);
                    minX = Mathf.Min(minX, p.x); maxX = Mathf.Max(maxX, p.x);
                    minZ = Mathf.Min(minZ, p.z); maxZ = Mathf.Max(maxZ, p.z);
                }
            float h = maxY - minY;
            var foot = pts.Where(p => p.y < minY + 0.04f * h).ToList();
            var shin = pts.Where(p => p.y > minY + 0.15f * h && p.y < minY + 0.3f * h).ToList();
            float toe = foot.Count > 0 && shin.Count > 0 ? foot.Average(p => p.z) - shin.Average(p => p.z) : float.NaN;
            return $"{h:F3}\t{minY:F3}\t({(minX + maxX) / 2:F3},{(minZ + maxZ) / 2:F3})\t{toe:F3}";
        }

        // 카메라 앞 6·10·15m 근처 NavMesh 위에 마네킹 3명 (결정적 배치)
        static List<GameObject> SpawnMannequins()
        {
            var list = new List<GameObject>();
            string catPath = ProjectPaths.Resolve("../asset-gen/persons.json");
            if (!File.Exists(catPath)) { Debug.LogWarning("[VisualCheck] persons.json 없음 → 사람 없이 렌더"); return list; }
            var cat = PersonCatalogData.Parse(File.ReadAllText(catPath));
            if (cat.Persons.Count == 0) return list;
            var cams = UnityEngine.Object.FindObjectsByType<CctvCamera>().OrderBy(c => c.id, StringComparer.Ordinal).ToList();
            float[] dist = { 6f, 10f, 15f };
            float[] side = { -1.2f, 1.0f, -0.3f };
            int k = 0;
            {
                foreach (var c in cams)
                {
                    var t = c.transform;
                    var fwd = Vector3.ProjectOnPlane(t.forward, Vector3.up).normalized;
                    var right = Vector3.Cross(Vector3.up, fwd);
                    for (int i = 0; i < dist.Length; i++, k++)
                    {
                        var want = new Vector3(t.position.x, 0, t.position.z) + fwd * dist[i] + right * side[i];
                        if (!NavMesh.SamplePosition(want + Vector3.up * CityLayout.CurbH, out var hit, 4f, NavMesh.AllAreas)) continue;
                        var e = cat.Persons[k % cat.Persons.Count];
                        float yaw = Mathf.Atan2(-fwd.x, -fwd.z) * Mathf.Rad2Deg + (i - 1) * 50f; // 대체로 카메라 쪽
                        // 마네킹 코드는 플레이 모드용 Object.Destroy를 써서 에디트 모드에선 "Destroy may not be called" 오류 로그가 남음 (무해)
                        var pa = PlaceholderMannequin.Build(e, hit.position, Quaternion.Euler(0, yaw, 0));
                        foreach (var col in pa.GetComponentsInChildren<Collider>()) UnityEngine.Object.DestroyImmediate(col);
                        list.Add(pa.gameObject);
                    }
                }
            }
            Debug.Log($"[VisualCheck] 마네킹 {list.Count}명");
            return list;
        }
    }

    // 도메인 리로드(플레이 진입) 뒤에도 SMOKE 종료 감시를 다시 등록
    [InitializeOnLoad]
    static class VisualSmokeHook
    {
        static VisualSmokeHook() { if (SessionState.GetBool(VisualCheck.SmokeKey, false)) Hook(); }

        static bool _hooked;
        static double _lastBeat;
        public static void Hook()
        {
            if (_hooked) return;
            _hooked = true;
            EditorApplication.playModeStateChanged += s =>
            {
                if (s != PlayModeStateChange.EnteredEditMode || !SessionState.GetBool(VisualCheck.SmokeKey, false)) return;
                SessionState.EraseBool(VisualCheck.SmokeKey);
                Debug.Log("[VisualCheck] SMOKE 끝 → 에디터 종료");
                EditorApplication.Exit(0);
            };
            EditorApplication.update += () =>
            {
                if (!SessionState.GetBool(VisualCheck.SmokeKey, false)) return;
                // 배치 모드에선 창 포커스가 없어 플레이 루프가 멈춰 있음 → 매 업데이트마다 한 프레임 진행 요청
                if (EditorApplication.isPlaying) { EditorApplication.isPaused = false; EditorApplication.QueuePlayerLoopUpdate(); }
                if (EditorApplication.timeSinceStartup - _lastBeat > 10)
                {
                    _lastBeat = EditorApplication.timeSinceStartup;
                    Debug.Log($"[VisualCheck] tick playing={EditorApplication.isPlaying} paused={EditorApplication.isPaused} frame={Time.frameCount}");
                }
                float t0 = SessionState.GetFloat(VisualCheck.SmokeKey + ".t0", 0f);
                float limit = SessionState.GetFloat(VisualCheck.SmokeKey + ".limit", 25 * 60f);
                if (EditorApplication.timeSinceStartup - t0 > limit)
                {
                    Debug.LogError("[VisualCheck] SMOKE 시간 초과 → 강제 종료");
                    SessionState.EraseBool(VisualCheck.SmokeKey);
                    EditorApplication.Exit(3);
                }
            };
        }
    }
}
