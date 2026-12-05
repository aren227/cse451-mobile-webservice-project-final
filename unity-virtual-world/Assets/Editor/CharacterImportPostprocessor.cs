// Assets/Characters/** 의 FBX/OBJ → 리깅 없는 정적 메시로 임포트 (애니메이션·아바타 안 만듦, 정점 읽기 허용)
// GLB/glTF는 glTFast가 임포트하므로 여기서 다루지 않음. 예외: 에셋 userData에 "cse451:keep" 이 있으면 건드리지 않음
using UnityEditor;

namespace CSE451.EditorTools
{
    public class CharacterImportPostprocessor : AssetPostprocessor
    {
        public const string CharactersRoot = "Assets/Characters/";

        void OnPreprocessModel()
        {
            if (!assetPath.StartsWith(CharactersRoot)) return;
            var mi = assetImporter as ModelImporter;
            if (mi == null || (mi.userData != null && mi.userData.Contains("cse451:keep"))) return;
            mi.animationType = ModelImporterAnimationType.None;
            mi.importAnimation = false;
            mi.importCameras = false;
            mi.importLights = false;
            mi.isReadable = true; // GT 점 샘플링용
            mi.addCollider = false;
        }
    }
}
