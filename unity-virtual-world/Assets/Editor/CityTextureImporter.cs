// Assets/Textures/** 임포트 설정 자동 지정: 노멀맵, 선형(AO·MetalSmooth), 반복·이방성 필터, HDRI(밉맵 끔)
using System.IO;
using UnityEditor;
using UnityEngine;

namespace CSE451.EditorTools
{
    public class CityTextureImporter : AssetPostprocessor
    {
        const string Root = "Assets/Textures/";

        public override uint GetVersion() => 2;

        void OnPreprocessTexture()
        {
            if (!assetPath.StartsWith(Root)) return;
            var ti = (TextureImporter)assetImporter;
            string f = Path.GetFileNameWithoutExtension(assetPath);
            if (assetPath.Contains("/HDRI/"))
            {
                // 하늘(Skybox/Panoramic): 2D 위경도, 밉맵 끔(이음새 방지)
                ti.textureShape = TextureImporterShape.Texture2D;
                ti.mipmapEnabled = false;
                ti.wrapModeU = TextureWrapMode.Repeat;
                ti.wrapModeV = TextureWrapMode.Clamp;
                ti.maxTextureSize = 4096;
                ti.textureCompression = TextureImporterCompression.CompressedHQ;
                return;
            }
            ti.mipmapEnabled = true;
            ti.filterMode = FilterMode.Trilinear;
            ti.anisoLevel = 8;   // CCTV는 바닥을 비스듬히 봄 → 이방성 필터 중요
            ti.maxTextureSize = 2048;
            ti.textureCompression = TextureImporterCompression.CompressedHQ;
            bool atlas = f.StartsWith("Signs") || f.StartsWith("Storefront") || f.StartsWith("AptNumbers");
            ti.wrapMode = atlas ? TextureWrapMode.Clamp : TextureWrapMode.Repeat;
            if (f.EndsWith("_NormalGL"))
            {
                ti.textureType = TextureImporterType.NormalMap;
                ti.sRGBTexture = false;
            }
            else if (f.EndsWith("_AO") || f.EndsWith("_MetalSmooth"))
            {
                ti.textureType = TextureImporterType.Default;
                ti.sRGBTexture = false;
            }
            else
            {
                ti.textureType = TextureImporterType.Default;
                ti.sRGBTexture = true;
            }
            ti.alphaSource = TextureImporterAlphaSource.FromInput;
            ti.alphaIsTransparency = f.StartsWith("AptNumbers");
        }
    }
}
