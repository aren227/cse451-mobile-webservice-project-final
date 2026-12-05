// 조명·후처리 설정: HDRI 하늘(Skybox/Panoramic) + 하늘 환경광·반사 굽기, 그림자 150m·캐스케이드 4,
// SSAO(현재 품질 단계의 렌더러), 전역 Volume(ACES·색 보정·약한 블룸, 선택: CCTV 느낌 = 필름 그레인 + 비네트)
// 픽셀 위치를 바꾸는 효과(렌즈 왜곡·색수차·파니니)는 쓰지 않음 → GT bbox 그대로
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

namespace CSE451.EditorTools
{
    public static class CityVisuals
    {
        public const int PostFxLayer = 30;          // Volume 전용 레이어 (CCTV·전경 카메라만 이 레이어 Volume을 봄)
        public const float SkyRotation = 334f;      // HDRI 해(방위 124°)를 Sun(방위 150°)에 맞춤
        const string HdriPath = "Assets/Textures/HDRI/kloofendal_48d_partly_cloudy_puresky_2k.hdr";
        const string SkyMatPath = CityMaterials.MatDir + "/Sky_HDRI.mat";
        const string ProfilePath = "Assets/Settings/CSE451_CityVolume.asset";
        const string LightingPath = "Assets/Scenes/City/CityLighting.lighting";
        const string CctvLookMenu = "CSE451/Visuals/CCTV Look (film grain + vignette)";

        // ---------------------------------------------------------------- 하늘·환경광
        public static void ApplyEnvironment(Light sun)
        {
            var hdr = AssetDatabase.LoadAssetAtPath<Texture>(HdriPath);
            Material sky;
            if (hdr != null && !CityMaterials.FlatColors)
            {
                sky = AssetDatabase.LoadAssetAtPath<Material>(SkyMatPath);
                var sh = Shader.Find("Skybox/Panoramic");
                if (sky == null) { sky = new Material(sh); AssetDatabase.CreateAsset(sky, SkyMatPath); }
                else sky.shader = sh;
                sky.SetTexture("_MainTex", hdr);
                sky.SetFloat("_Mapping", 1f);      // Latitude-Longitude
                sky.SetFloat("_ImageType", 0f);    // 360°
                sky.SetFloat("_Rotation", SkyRotation);
                sky.SetFloat("_Exposure", 1.0f);
                sky.SetColor("_Tint", new Color(0.5f, 0.5f, 0.5f, 0.5f));
                EditorUtility.SetDirty(sky);
                RenderSettings.ambientMode = AmbientMode.Skybox;
                RenderSettings.defaultReflectionMode = DefaultReflectionMode.Skybox;
            }
            else
            {
                sky = AssetDatabase.GetBuiltinExtraResource<Material>("Default-Skybox.mat");
                RenderSettings.ambientMode = AmbientMode.Trilight;
                RenderSettings.ambientSkyColor = new Color(0.62f, 0.68f, 0.78f);
                RenderSettings.ambientEquatorColor = new Color(0.52f, 0.52f, 0.50f);
                RenderSettings.ambientGroundColor = new Color(0.30f, 0.30f, 0.28f);
            }
            RenderSettings.skybox = sky;
            RenderSettings.sun = sun;
            RenderSettings.defaultReflectionResolution = 256;
            RenderSettings.reflectionIntensity = 1f;
            RenderSettings.fog = false; // map.png(위 300m 정사영)이 뿌옇게 되지 않도록 안개는 끔
        }

        // 하늘 환경광(SH)·기본 반사 큐브맵을 LightingData로 굽기 (라이트맵은 굽지 않음). 씬 저장 후 호출
        public static void BakeEnvironment()
        {
            var ls = AssetDatabase.LoadAssetAtPath<LightingSettings>(LightingPath);
            if (ls == null)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(LightingPath));
                ls = new LightingSettings { name = "CityLighting" };
                AssetDatabase.CreateAsset(ls, LightingPath);
            }
            ls.bakedGI = false;
            ls.realtimeGI = false;
            EditorUtility.SetDirty(ls);
            Lightmapping.lightingSettings = ls;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            bool ok = Lightmapping.Bake();
            Debug.Log($"[CSE451] 환경광·반사 굽기 {(ok ? "완료" : "실패")} ({sw.Elapsed.TotalSeconds:F1}s)");
        }

        // ---------------------------------------------------------------- 카메라
        public static void ConfigureCamera(Camera cam, bool smaa = true)
        {
            var d = cam.GetUniversalAdditionalCameraData();
            if (d == null) return;
            d.renderPostProcessing = true;
            d.volumeLayerMask = d.volumeLayerMask | (1 << PostFxLayer);
            d.antialiasing = smaa ? AntialiasingMode.SubpixelMorphologicalAntiAliasing : AntialiasingMode.None;
            d.antialiasingQuality = AntialiasingQuality.Medium;
            d.renderShadows = true;
        }

        // ---------------------------------------------------------------- 파이프라인 (현재 품질 단계의 URP 에셋·렌더러)
        public static UniversalRenderPipelineAsset ActiveAsset =>
            (QualitySettings.renderPipeline ?? GraphicsSettings.defaultRenderPipeline) as UniversalRenderPipelineAsset;

        public static void ConfigurePipeline()
        {
            var asset = ActiveAsset;
            if (asset == null) { Debug.LogWarning("[CSE451] URP 에셋을 찾지 못해 그림자·SSAO 설정을 건너뜀"); return; }
            asset.shadowDistance = 150f;
            asset.shadowCascadeCount = 4;
            asset.cascade4Split = new Vector3(0.04f, 0.12f, 0.32f);   // 6m / 18m / 48m / 150m
            asset.mainLightShadowmapResolution = 2048;
            var so = new SerializedObject(asset);
            so.FindProperty("m_SoftShadowsSupported").boolValue = true;
            so.FindProperty("m_MainLightShadowsSupported").boolValue = true;
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(asset);

            int idx = so.FindProperty("m_DefaultRendererIndex").intValue;
            var list = so.FindProperty("m_RendererDataList");
            var data = list.arraySize > idx ? list.GetArrayElementAtIndex(idx).objectReferenceValue as ScriptableRendererData : null;
            if (data == null) { Debug.LogWarning("[CSE451] 기본 렌더러 데이터를 찾지 못함"); return; }
            var ssao = data.rendererFeatures.OfType<ScreenSpaceAmbientOcclusion>().FirstOrDefault();
            if (ssao == null)
            {
                ssao = ScriptableObject.CreateInstance<ScreenSpaceAmbientOcclusion>();
                ssao.name = "ScreenSpaceAmbientOcclusion";
                AssetDatabase.AddObjectToAsset(ssao, data);
                data.rendererFeatures.Add(ssao);
                data.SetDirty();
            }
            ssao.SetActive(true);
            var fso = new SerializedObject(ssao);
            void F(string p, float v) { var sp = fso.FindProperty("m_Settings." + p); if (sp != null) sp.floatValue = v; }
            F("Intensity", 0.9f);
            F("Radius", 0.4f);
            F("DirectLightingStrength", 0.2f);
            F("Falloff", 60f);
            fso.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(ssao);
            EditorUtility.SetDirty(data);
            AssetDatabase.SaveAssets();
            Debug.Log($"[CSE451] URP 설정: {asset.name} 그림자 150m·캐스케이드 4·2048, SSAO on ({data.name})");
        }

        // ---------------------------------------------------------------- 전역 Volume
        static T Comp<T>(VolumeProfile p) where T : VolumeComponent
        {
            if (!p.TryGet<T>(out var c))
            {
                c = p.Add<T>(false);
                c.name = typeof(T).Name;
                AssetDatabase.AddObjectToAsset(c, p);
            }
            c.active = true;
            EditorUtility.SetDirty(c);
            return c;
        }

        public static VolumeProfile Profile()
        {
            var p = AssetDatabase.LoadAssetAtPath<VolumeProfile>(ProfilePath);
            if (p == null)
            {
                p = ScriptableObject.CreateInstance<VolumeProfile>();
                AssetDatabase.CreateAsset(p, ProfilePath);
            }
            var tm = Comp<Tonemapping>(p);
            tm.mode.Override(TonemappingMode.ACES);
            var ca = Comp<ColorAdjustments>(p);
            ca.postExposure.Override(0.6f);
            ca.contrast.Override(6f);
            ca.saturation.Override(-5f);
            var wb = Comp<WhiteBalance>(p);
            wb.temperature.Override(-2f);
            wb.tint.Override(2f);
            var bl = Comp<Bloom>(p);
            bl.threshold.Override(1.3f);
            bl.intensity.Override(0.15f);
            bl.scatter.Override(0.6f);
            bool look = CctvLook;
            var fg = Comp<FilmGrain>(p);
            fg.type.Override(FilmGrainLookup.Medium3);
            fg.intensity.Override(0.22f);
            fg.response.Override(0.85f);
            fg.active = look;
            var vg = Comp<Vignette>(p);
            vg.intensity.Override(0.18f);
            vg.smoothness.Override(0.45f);
            vg.active = look;
            EditorUtility.SetDirty(p);
            AssetDatabase.SaveAssets();
            return p;
        }

        public static GameObject BuildPostVolume()
        {
            var go = new GameObject("PostFX Volume") { layer = PostFxLayer };
            var v = go.AddComponent<Volume>();
            v.isGlobal = true;
            v.priority = 10;
            v.weight = 1f;
            v.sharedProfile = Profile();
            return go;
        }

        // ---------------------------------------------------------------- CCTV 느낌 토글 (프로필 에셋에 저장 → 플레이·녹화에 바로 반영)
        const string LookPref = "CSE451.Visuals.CctvLook";
        public static bool CctvLook
        {
            get => EditorPrefs.GetBool(LookPref, true);
            set => EditorPrefs.SetBool(LookPref, value);
        }

        [MenuItem(CctvLookMenu, priority = 61)]
        static void ToggleLook()
        {
            CctvLook = !CctvLook;
            var p = AssetDatabase.LoadAssetAtPath<VolumeProfile>(ProfilePath);
            if (p == null) return;
            if (p.TryGet<FilmGrain>(out var fg)) { fg.active = CctvLook; EditorUtility.SetDirty(fg); }
            if (p.TryGet<Vignette>(out var vg)) { vg.active = CctvLook; EditorUtility.SetDirty(vg); }
            EditorUtility.SetDirty(p);
            AssetDatabase.SaveAssets();
            Debug.Log($"[CSE451] CCTV 느낌(필름 그레인·비네트): {(CctvLook ? "켬" : "끔")}");
        }

        [MenuItem(CctvLookMenu, true)]
        static bool ToggleLookValidate()
        {
            Menu.SetChecked(CctvLookMenu, CctvLook);
            return true;
        }

        [MenuItem("CSE451/Visuals/Apply Lighting && Post Settings (no rebuild)", priority = 62)]
        static void ApplyNoRebuild()
        {
            ConfigurePipeline();
            Profile();
            var sun = RenderSettings.sun != null ? RenderSettings.sun : Object.FindAnyObjectByType<Light>();
            if (sun != null) ApplyEnvironment(sun);
            foreach (var c in Object.FindObjectsByType<CctvCamera>()) ConfigureCamera(c.Cam);
            var scene = EditorSceneManager.GetActiveScene();
            EditorSceneManager.MarkSceneDirty(scene);
            if (!string.IsNullOrEmpty(scene.path)) { EditorSceneManager.SaveScene(scene); BakeEnvironment(); EditorSceneManager.SaveScene(scene); }
        }
    }
}
