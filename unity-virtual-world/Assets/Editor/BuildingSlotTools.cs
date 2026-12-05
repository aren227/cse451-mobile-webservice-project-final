// 메뉴 CSE451/Apply Building Prefabs: BuildingSlot의 자리표시 박스를 gen-AI 건물 프리팹으로 교체
// 프리팹: slot.prefab 지정 > Assets/Buildings/<category>*.prefab (여러 개면 slotId로 고정 선택)
// 교체 후 바닥 크기에 맞게 균일 스케일, 바닥을 지면에. 가림 판정용 BoxCollider 추가
using System.IO;
using System.Linq;
using CSE451.Core;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace CSE451.EditorTools
{
    public static class BuildingSlotTools
    {
        const string BuildingDir = "Assets/Buildings";

        [MenuItem("CSE451/Apply Building Prefabs", priority = 30)]
        public static void ApplyAll()
        {
            var slots = Object.FindObjectsByType<BuildingSlot>();
            int n = 0;
            foreach (var s in slots)
            {
                var prefab = s.prefab != null ? s.prefab : AutoPick(s);
                if (prefab == null) continue;
                Apply(s, prefab);
                n++;
            }
            if (slots.Length > 0) EditorSceneManager.MarkSceneDirty(slots[0].gameObject.scene);
            Debug.Log($"[CSE451] 건물 슬롯 {n}/{slots.Length}개 교체. NavMesh는 인도만 쓰므로 다시 구울 필요 없음 (건물이 인도를 침범하면 CSE451/Rebake NavMesh).");
        }

        [MenuItem("CSE451/Restore Building Placeholders", priority = 31)]
        public static void RestoreAll()
        {
            if (!EditorUtility.DisplayDialog("CSE451", "모든 슬롯을 자리표시 박스로 되돌리려면 City Blockout을 다시 만드세요.\n(이 메뉴는 슬롯의 프리팹 인스턴스만 지웁니다)", "지우기", "취소")) return;
            foreach (var s in Object.FindObjectsByType<BuildingSlot>())
                if (s.current != null && s.current.name != "Placeholder") { Object.DestroyImmediate(s.current); s.current = null; }
        }

        static GameObject AutoPick(BuildingSlot s)
        {
            if (!AssetDatabase.IsValidFolder(BuildingDir)) return null;
            var cands = AssetDatabase.FindAssets("t:Prefab", new[] { BuildingDir })
                .Select(AssetDatabase.GUIDToAssetPath)
                .Where(p => Path.GetFileNameWithoutExtension(p).StartsWith(s.category, System.StringComparison.OrdinalIgnoreCase))
                .OrderBy(p => p).ToList();
            if (cands.Count == 0) return null;
            return AssetDatabase.LoadAssetAtPath<GameObject>(cands[StableHash.Fnv1a(s.slotId ?? "") % cands.Count]);
        }

        public static void Apply(BuildingSlot s, GameObject prefab)
        {
            if (s.current != null) Object.DestroyImmediate(s.current);
            var inst = (GameObject)PrefabUtility.InstantiatePrefab(prefab, s.transform);
            inst.transform.localPosition = Vector3.zero;
            inst.transform.localRotation = Quaternion.identity;
            inst.transform.localScale = Vector3.one;
            var rs = inst.GetComponentsInChildren<Renderer>();
            if (rs.Length > 0)
            {
                var b = rs[0].bounds;
                foreach (var r in rs) b.Encapsulate(r.bounds);
                // 슬롯 좌표계 기준 크기 (회전 0/90/180 가정)
                Vector3 size = s.transform.InverseTransformVector(b.size);
                size = new Vector3(Mathf.Abs(size.x), Mathf.Abs(size.y), Mathf.Abs(size.z));
                float k = Mathf.Min(s.footprint.x / Mathf.Max(0.01f, size.x), s.footprint.y / Mathf.Max(0.01f, size.z));
                inst.transform.localScale = Vector3.one * k;
                b = rs[0].bounds;
                foreach (var r in rs) b.Encapsulate(r.bounds);
                var offset = s.transform.position - new Vector3(b.center.x, b.min.y, b.center.z);
                inst.transform.position += offset;
                if (inst.GetComponentInChildren<Collider>() == null)
                {
                    var bc = inst.AddComponent<BoxCollider>();
                    b = rs[0].bounds;
                    foreach (var r in rs) b.Encapsulate(r.bounds);
                    bc.center = inst.transform.InverseTransformPoint(b.center);
                    var ls = inst.transform.InverseTransformVector(b.size);
                    bc.size = new Vector3(Mathf.Abs(ls.x), Mathf.Abs(ls.y), Mathf.Abs(ls.z));
                }
                s.height = b.size.y;
            }
            GameObjectUtility.SetStaticEditorFlags(inst, StaticEditorFlags.BatchingStatic);
            s.current = inst;
            EditorUtility.SetDirty(s);
        }
    }
}
