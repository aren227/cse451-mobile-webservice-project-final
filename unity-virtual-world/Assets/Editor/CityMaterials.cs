// 도시 머티리얼 라이브러리: URP Lit + Base/Normal/Occlusion/MetalSmooth(금속도 R, 매끈함 A)
// 텍스처 폴더가 없거나 "CSE451/Visuals/Use Flat Colors"가 켜져 있으면 단색 머티리얼로 대체
// 모든 값은 빌드 때 코드 기준으로 다시 씀 (텍스처 머티리얼에는 옛 단색을 덮어쓰지 않음, 색 = tint)
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

namespace CSE451.EditorTools
{
    public static class CityMaterials
    {
        public const string MatDir = "Assets/Materials/CSE451";
        public const string TexRoot = "Assets/Textures";
        const string FlatPref = "CSE451.Visuals.FlatColors";
        static readonly Dictionary<string, Material> Cache = new Dictionary<string, Material>();

        public static bool FlatColors
        {
            get => EditorPrefs.GetBool(FlatPref, false);
            set => EditorPrefs.SetBool(FlatPref, value);
        }

        [MenuItem("CSE451/Visuals/Use Flat Colors (no textures)", priority = 60)]
        static void ToggleFlat() => FlatColors = !FlatColors;

        [MenuItem("CSE451/Visuals/Use Flat Colors (no textures)", true)]
        static bool ToggleFlatValidate()
        {
            Menu.SetChecked("CSE451/Visuals/Use Flat Colors (no textures)", FlatColors);
            return true;
        }

        public static void Reset() => Cache.Clear();

        static Texture2D Find(string set, string suffix)
        {
            foreach (var dir in new[] { $"{TexRoot}/CC0/{set}", $"{TexRoot}/Generated" })
                foreach (var ext in new[] { ".jpg", ".png" })
                {
                    string p = $"{dir}/{set}_{suffix}{ext}";
                    if (File.Exists(p)) return AssetDatabase.LoadAssetAtPath<Texture2D>(p);
                }
            return null;
        }

        public static bool HasSet(string set) => !FlatColors && Find(set, "Color") != null;

        static Material Load(string name, string shaderName = "Universal Render Pipeline/Lit")
        {
            Directory.CreateDirectory(MatDir);
            string path = $"{MatDir}/{name}.mat";
            var sh = Shader.Find(shaderName) ?? Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");
            var m = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (m == null)
            {
                m = new Material(sh) { name = name };
                AssetDatabase.CreateAsset(m, path);
            }
            else if (m.shader != sh) m.shader = sh;
            return m;
        }

        static void Kw(Material m, string kw, bool on)
        {
            if (on) m.EnableKeyword(kw); else m.DisableKeyword(kw);
        }

        static void SetTex(Material m, string prop, Texture t, string kw)
        {
            if (!m.HasProperty(prop)) return;
            m.SetTexture(prop, t);
            if (kw != null) Kw(m, kw, t != null);
        }

        // 단색 (텍스처 없음)
        public static Material Flat(string name, Color c, float smooth = 0.15f, float metallic = 0f)
        {
            if (Cache.TryGetValue(name, out var m) && m != null) return m;
            m = Load(name);
            SetTex(m, "_BaseMap", null, null);
            SetTex(m, "_MainTex", null, null);
            SetTex(m, "_BumpMap", null, "_NORMALMAP");
            SetTex(m, "_OcclusionMap", null, "_OCCLUSIONMAP");
            SetTex(m, "_MetallicGlossMap", null, "_METALLICSPECGLOSSMAP");
            m.SetTextureScale("_BaseMap", Vector2.one);
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", c);
            if (m.HasProperty("_Color")) m.SetColor("_Color", c);
            if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", smooth);
            if (m.HasProperty("_Metallic")) m.SetFloat("_Metallic", metallic);
            EditorUtility.SetDirty(m);
            Cache[name] = m;
            return m;
        }

        // 메시 UV가 미터 단위일 때: tileM = 텍스처 한 장이 덮는 크기(m)
        public static Material TexM(string name, string set, float tileM, Color tint, Color flat, float smooth = 1f,
            float normal = 1f, float ao = 1f, string mapsFrom = null) =>
            Tex(name, set, new Vector2(1f / tileM, 1f / tileM), tint, flat, smooth, normal, ao, mapsFrom);

        // uvScale = 텍스처 반복 횟수 (UV 0~1 기준). mapsFrom = 노멀·AO·MetalSmooth를 가져올 다른 세트
        public static Material Tex(string name, string set, Vector2 uvScale, Color tint, Color flat, float smooth = 1f,
            float normal = 1f, float ao = 1f, string mapsFrom = null)
        {
            if (Cache.TryGetValue(name, out var m) && m != null) return m;
            var col = FlatColors ? null : Find(set, "Color");
            if (col == null)
            {
                return Flat(name, flat, 0.2f);
            }
            m = Load(name);
            string ms = mapsFrom ?? set;
            var nrm = Find(set, "NormalGL") ?? (mapsFrom != null ? Find(ms, "NormalGL") : null);
            var occ = Find(set, "AO") ?? (mapsFrom != null ? Find(ms, "AO") : null);
            var mgs = Find(set, "MetalSmooth") ?? (mapsFrom != null ? Find(ms, "MetalSmooth") : null);
            SetTex(m, "_BaseMap", col, null);
            SetTex(m, "_MainTex", col, null);
            m.SetTextureScale("_BaseMap", uvScale);
            m.SetTextureOffset("_BaseMap", Vector2.zero);
            if (m.HasProperty("_MainTex")) m.SetTextureScale("_MainTex", uvScale);
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", tint);
            if (m.HasProperty("_Color")) m.SetColor("_Color", tint);
            SetTex(m, "_BumpMap", nrm, "_NORMALMAP");
            if (m.HasProperty("_BumpScale")) m.SetFloat("_BumpScale", normal);
            SetTex(m, "_OcclusionMap", occ, "_OCCLUSIONMAP");
            if (m.HasProperty("_OcclusionStrength")) m.SetFloat("_OcclusionStrength", ao);
            SetTex(m, "_MetallicGlossMap", mgs, "_METALLICSPECGLOSSMAP");
            if (m.HasProperty("_SmoothnessTextureChannel")) m.SetFloat("_SmoothnessTextureChannel", 0);
            Kw(m, "_SMOOTHNESS_TEXTURE_ALBEDO_CHANNEL_A", false);
            // MetalSmooth가 있으면 _Smoothness는 알파에 곱하는 배율, 없으면 그 값 그대로
            if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", Mathf.Clamp01(smooth));
            if (m.HasProperty("_Metallic")) m.SetFloat("_Metallic", 0f);
            EditorUtility.SetDirty(m);
            Cache[name] = m;
            return m;
        }

        // 알파 컷아웃 (아파트 동 번호 같은 데칼)
        public static Material Cutout(string name, string set, Color flat, float smooth = 0.2f)
        {
            if (Cache.TryGetValue(name, out var m) && m != null) return m;
            var col = FlatColors ? null : Find(set, "Color");
            if (col == null) return null;
            m = Load(name);
            SetTex(m, "_BaseMap", col, null);
            SetTex(m, "_MainTex", col, null);
            m.SetTextureScale("_BaseMap", Vector2.one);
            if (m.HasProperty("_BaseColor")) m.SetColor("_BaseColor", Color.white);
            if (m.HasProperty("_Smoothness")) m.SetFloat("_Smoothness", smooth);
            m.SetFloat("_AlphaClip", 1f);
            m.SetFloat("_Cutoff", 0.5f);
            m.EnableKeyword("_ALPHATEST_ON");
            m.renderQueue = (int)RenderQueue.AlphaTest;
            m.SetOverrideTag("RenderType", "TransparentCutout");
            EditorUtility.SetDirty(m);
            Cache[name] = m;
            return m;
        }
    }
}
