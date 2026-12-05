// 도시 메시 도우미: 미터 단위 UV 박스, 머티리얼별 서브메시 빌더, 메시 에셋 묶음(CityMeshes.asset)
// 박스 메시는 단위 큐브(±0.5) 정점 + 실제 크기 기준 UV → 기존 프리미티브의 Transform·BoxCollider를 그대로 둔 채 메시만 바꿈
using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

namespace CSE451.EditorTools
{
    public sealed class MeshBuilder
    {
        readonly List<Vector3> _v = new List<Vector3>();
        readonly List<Vector3> _n = new List<Vector3>();
        readonly List<Vector2> _uv = new List<Vector2>();
        readonly List<List<int>> _tri = new List<List<int>>();
        readonly List<object> _keys = new List<object>();   // 보통 Material (서브메시 = 키 하나)

        public int VertexCount => _v.Count;
        public bool Empty => _v.Count == 0;

        int Sub(object key)
        {
            int i = _keys.IndexOf(key);
            if (i >= 0) return i;
            _keys.Add(key);
            _tri.Add(new List<int>());
            return _keys.Count - 1;
        }

        // a→b→c→d 순서의 사각형. 앞면(normal 쪽)에서 시계 방향이 되도록 자동 정렬
        public void Quad(Vector3 a, Vector3 b, Vector3 c, Vector3 d, Vector3 normal, Vector2 ua, Vector2 ub, Vector2 uc, Vector2 ud, object m)
        {
            if (Vector3.Dot(Vector3.Cross(b - a, c - a), normal) < 0)
            {
                (b, d) = (d, b);
                (ub, ud) = (ud, ub);
            }
            int s = Sub(m), i = _v.Count;
            _v.Add(a); _v.Add(b); _v.Add(c); _v.Add(d);
            for (int k = 0; k < 4; k++) _n.Add(normal);
            _uv.Add(ua); _uv.Add(ub); _uv.Add(uc); _uv.Add(ud);
            var t = _tri[s];
            t.Add(i); t.Add(i + 1); t.Add(i + 2);
            t.Add(i); t.Add(i + 2); t.Add(i + 3);
        }

        // 면 기준 사각형: origin(왼쪽 아래) + r(오른쪽, 길이 포함) + up(위쪽, 길이 포함), uv0~uv1 범위
        public void Face(Vector3 origin, Vector3 r, Vector3 up, Vector3 normal, Vector2 uv0, Vector2 uv1, object m) =>
            Quad(origin, origin + up, origin + up + r, origin + r, normal,
                uv0, new Vector2(uv0.x, uv1.y), uv1, new Vector2(uv1.x, uv0.y), m);

        // 축 정렬 박스 (meters). uvFront = 앞면(+frontAxis) UV 범위, 나머지 면은 uvOther. bottom = 밑면 포함
        public void Box(Vector3 center, Vector3 size, object m, Func<Vector3, (Vector2, Vector2)> uvOfFace, bool bottom = false)
        {
            foreach (var n in CityMeshes.FaceNormals)
            {
                if (n.y < -0.5f && !bottom) continue;
                CityMeshes.FaceBasis(n, out var r, out var t);
                Vector3 c = center + Vector3.Scale(n, size) * 0.5f;
                Vector3 rr = Vector3.Scale(r, size), tt = Vector3.Scale(t, size);
                var (u0, u1) = uvOfFace(n);
                Face(c - rr * 0.5f - tt * 0.5f, rr, tt, n, u0, u1, m);
            }
        }

        public Mesh ToMesh(string name, out Material[] mats)
        {
            var mesh = new Mesh { name = name };
            if (_v.Count > 65000) mesh.indexFormat = IndexFormat.UInt32;
            mesh.SetVertices(_v);
            mesh.SetNormals(_n);
            mesh.SetUVs(0, _uv);
            mesh.subMeshCount = _tri.Count;
            for (int i = 0; i < _tri.Count; i++) mesh.SetTriangles(_tri[i], i);
            mesh.RecalculateBounds();
            mesh.RecalculateTangents();
            mats = _keys.ConvertAll(k => k as Material).ToArray();
            return CityMeshes.Save(mesh);
        }

        // 렌더러만 있는 자식 오브젝트로 붙임 (콜라이더 없음 → NavMesh·GT 가림에 영향 없음)
        public GameObject Attach(string name, Transform parent)
        {
            if (Empty) return null;
            var go = new GameObject(name);
            go.transform.SetParent(parent, false);
            go.AddComponent<MeshFilter>().sharedMesh = ToMesh(name, out var mats);
            go.AddComponent<MeshRenderer>().sharedMaterials = mats;
            GameObjectUtility.SetStaticEditorFlags(go, StaticEditorFlags.BatchingStatic);
            return go;
        }
    }

    public static class CityMeshes
    {
        public const string AssetPath = "Assets/Scenes/City/CityMeshes.asset";
        static Mesh _root;
        static int _count;

        public static readonly Vector3[] FaceNormals =
            { Vector3.up, Vector3.right, Vector3.left, Vector3.forward, Vector3.back, Vector3.down };

        // 면의 오른쪽(r)·위쪽(t) 방향: 옆면은 바깥에서 봤을 때 오른쪽·월드 위, 윗면은 +x·+z
        public static void FaceBasis(Vector3 n, out Vector3 r, out Vector3 t)
        {
            if (n.y > 0.5f) { r = Vector3.right; t = Vector3.forward; return; }
            if (n.y < -0.5f) { r = Vector3.right; t = Vector3.back; return; }
            t = Vector3.up;
            r = Vector3.Cross(Vector3.up, -n);
        }

        public static void Begin()
        {
            System.IO.Directory.CreateDirectory(System.IO.Path.GetDirectoryName(AssetPath));
            if (AssetDatabase.LoadMainAssetAtPath(AssetPath) != null) AssetDatabase.DeleteAsset(AssetPath);
            _root = new Mesh { name = "CityMeshes" };
            AssetDatabase.CreateAsset(_root, AssetPath);
            _count = 0;
        }

        public static Mesh Save(Mesh m)
        {
            if (_root != null)
            {
                m.name = $"{m.name}_{_count++}";
                AssetDatabase.AddObjectToAsset(m, _root);
            }
            return m;
        }

        public static void End()
        {
            if (_root != null) AssetDatabase.SaveAssets();
            Debug.Log($"[CSE451] 메시 {_count}개 → {AssetPath}");
            _root = null;
        }

        // 단위 큐브 메시 + 미터 UV. origin = UV 기준점(월드 UV면 박스 중심의 월드 좌표, 로컬이면 0)
        // top/side: 윗면·옆면 서브메시 분리(2개) 여부. bottom = 밑면 포함
        public static Mesh UnitBox(Vector3 origin, Vector3 size, bool splitTop, bool bottom = false, string name = "Box")
        {
            var mb = new MeshBuilder();
            object top = "top", side = splitTop ? "side" : "top";   // 서브메시 0 = 윗면, 1 = 옆면
            foreach (var n in FaceNormals)
            {
                if (n.y < -0.5f && !bottom) continue;
                FaceBasis(n, out var r, out var t);
                Vector3 cu = n * 0.5f;
                Vector3[] corners = { cu - r * 0.5f - t * 0.5f, cu - r * 0.5f + t * 0.5f, cu + r * 0.5f + t * 0.5f, cu + r * 0.5f - t * 0.5f };
                var uv = new Vector2[4];
                for (int k = 0; k < 4; k++)
                {
                    Vector3 p = origin + Vector3.Scale(corners[k], size);
                    uv[k] = new Vector2(Vector3.Dot(p, r), Vector3.Dot(p, t));
                }
                mb.Quad(corners[0], corners[1], corners[2], corners[3], n, uv[0], uv[1], uv[2], uv[3], n.y > 0.5f ? top : side);
            }
            return mb.ToMesh(name, out _);
        }

        // 울퉁불퉁한 구 (나무 수관용). 같은 위치 정점의 노멀을 평균해 이음새를 없앰
        public static Mesh LumpySphere(int seed, float amp = 0.14f)
        {
            var tmp = GameObject.CreatePrimitive(PrimitiveType.Sphere);
            var src = tmp.GetComponent<MeshFilter>().sharedMesh;
            var v = src.vertices;
            var uv = src.uv;
            var tri = src.triangles;
            UnityEngine.Object.DestroyImmediate(tmp);
            var rng = new System.Random(seed);
            float o1 = (float)rng.NextDouble() * 100, o2 = (float)rng.NextDouble() * 100, o3 = (float)rng.NextDouble() * 100;
            for (int i = 0; i < v.Length; i++)
            {
                var p = v[i].normalized;
                float nz = (Mathf.PerlinNoise(p.x * 2.2f + o1, p.y * 2.2f + o2) + Mathf.PerlinNoise(p.y * 2.2f + o2, p.z * 2.2f + o3)
                            + Mathf.PerlinNoise(p.z * 2.2f + o3, p.x * 2.2f + o1)) / 3f;
                float fine = Mathf.PerlinNoise(p.x * 7f + o3, p.z * 7f + o1) - 0.5f;
                v[i] = v[i] * (1f + amp * (nz - 0.5f) * 2f + 0.05f * fine);
            }
            var mesh = new Mesh { name = "Canopy", vertices = v, uv = uv, triangles = tri };
            mesh.RecalculateNormals();
            var nrm = mesh.normals;
            var groups = new Dictionary<Vector3Int, Vector3>();
            Vector3Int Key(Vector3 p) => new Vector3Int(Mathf.RoundToInt(p.x * 1e4f), Mathf.RoundToInt(p.y * 1e4f), Mathf.RoundToInt(p.z * 1e4f));
            for (int i = 0; i < v.Length; i++) { var k = Key(v[i]); groups[k] = (groups.TryGetValue(k, out var s) ? s : Vector3.zero) + nrm[i]; }
            for (int i = 0; i < v.Length; i++) nrm[i] = groups[Key(v[i])].normalized;
            mesh.normals = nrm;
            mesh.RecalculateTangents();
            mesh.RecalculateBounds();
            return Save(mesh);
        }
    }
}
