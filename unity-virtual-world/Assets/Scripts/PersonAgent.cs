// 인물: pid + NavMeshAgent(이동·진행 방향 바라보기) + GT 샘플 점
// GT 점 우선순위: ① 직접 지정(gtBodyPoints) ② 메시 정점 샘플(프리팹에 저장된 것, 없으면 스폰 때 샘플) ③ 렌더러 bounds
// (애니메이션은 보류: Animator가 있으면 "Speed" 파라미터만 넣어 줌)
using System.Collections.Generic;
using CSE451.Core;
using UnityEngine;
using UnityEngine.AI;

namespace CSE451
{
    [DisallowMultipleComponent]
    public class PersonAgent : MonoBehaviour
    {
        public string pid = "P00";
        public string role = "normal";
        [TextArea(1, 4)] public string attributesJson = "{}";
        [Tooltip("키 (m)")]
        public float height = 1.7f;

        [Header("GT 샘플 점: 메시 정점에서 고른 점 (부모 Transform 기준 로컬 좌표)")]
        public List<Transform> gtSampleParents = new List<Transform>();
        public List<Vector3> gtSampleLocals = new List<Vector3>();
        [Tooltip("가시율 레이캐스트에 쓸 샘플 번호 (~20개)")]
        public List<int> gtVisIndices = new List<int>();
        [Tooltip("가림 판정 캡슐 반지름 (m). 메시 몸통 높이의 폭·깊이로 계산 (SampleMeshPoints)")]
        public float occluderRadius;

        [Header("직접 지정 (선택): 있으면 위 샘플 대신 사용")]
        public List<Transform> gtBodyPoints = new List<Transform>();
        public Transform gtHeadTop;

        public const int SampleMin = 100, SampleMax = 200, VisTarget = 20;

        NavMeshAgent _agent;
        Animator _anim;
        int _speedHash;
        bool _hasSpeed;
        bool _inited;
        Renderer[] _renderers;
        readonly List<int> _nonVis = new List<int>();

        public NavMeshAgent Agent => _agent != null ? _agent : (_agent = GetComponent<NavMeshAgent>());
        public float Speed => Agent != null && Agent.enabled ? Agent.velocity.magnitude : 0f;
        public bool HasSamples => gtSampleParents.Count > 0 && gtSampleParents.Count == gtSampleLocals.Count;

        // bbox 좌우 여유 (m): 표면 점이면 작게, bounds면 0
        public float GtMarginM => gtBodyPoints.Count > 0 ? 0.08f : (HasSamples ? 0.02f : 0f);
        public Vector3 Center => transform.position + Vector3.up * height * 0.5f;

        // 스폰 후 (모든 자식이 만들어진 뒤) 호출. 여러 번 불러도 됨
        public void Init()
        {
            if (_inited) return;
            _inited = true;
            _agent = GetComponent<NavMeshAgent>();
            _anim = GetComponentInChildren<Animator>();
            if (_anim != null && _anim.runtimeAnimatorController != null)
            {
                _speedHash = Animator.StringToHash("Speed");
                foreach (var p in _anim.parameters)
                    if (p.nameHash == _speedHash && p.type == AnimatorControllerParameterType.Float) _hasSpeed = true;
            }
            if (gtBodyPoints.Count == 0 && !HasSamples)
            {
                SampleMeshPoints(this);
                if (!HasSamples) Debug.LogWarning($"[CSE451] {pid}: 메시 정점을 읽지 못해 렌더러 bounds로 GT 계산");
            }
            _nonVis.Clear();
            var vis = new HashSet<int>(gtVisIndices);
            for (int i = 0; i < gtSampleLocals.Count; i++) if (!vis.Contains(i)) _nonVis.Add(i);
        }

        void Update()
        {
            if (_hasSpeed) _anim.SetFloat(_speedHash, Speed);
        }

        public bool IsOwnCollider(Collider c) => c != null && c.transform.IsChildOf(transform);

        // body: 가시율 레이캐스트 대상 / extent: bbox용. extent는 항상 body로 시작 (GtRecorder가 앞부분을 재사용)
        public void GetGtPoints(List<Vector3> body, List<Vector3> extent)
        {
            if (!_inited) Init();
            body.Clear(); extent.Clear();
            if (gtBodyPoints.Count > 0)
            {
                foreach (var t in gtBodyPoints) if (t != null) body.Add(t.position);
                extent.AddRange(body);
                if (gtHeadTop != null) extent.Add(gtHeadTop.position);
                return;
            }
            if (HasSamples)
            {
                foreach (int i in gtVisIndices)
                    if (i >= 0 && i < gtSampleLocals.Count && gtSampleParents[i] != null)
                        body.Add(gtSampleParents[i].TransformPoint(gtSampleLocals[i]));
                extent.AddRange(body);
                foreach (int i in _nonVis)
                    if (gtSampleParents[i] != null) extent.Add(gtSampleParents[i].TransformPoint(gtSampleLocals[i]));
                return;
            }
            // 마지막 수단: 렌더러 bounds
            if (_renderers == null || _renderers.Length == 0) _renderers = GetComponentsInChildren<Renderer>();
            Bounds b = new Bounds(Center, new Vector3(0.45f, height, 0.3f));
            bool any = false;
            foreach (var r in _renderers)
            {
                if (r == null || !r.enabled) continue;
                if (!any) { b = r.bounds; any = true; } else b.Encapsulate(r.bounds);
            }
            for (int iy = 0; iy < 5; iy++)
                for (int ix = -1; ix <= 1; ix++)
                    body.Add(new Vector3(b.center.x + ix * b.extents.x * 0.5f, b.min.y + (iy + 0.5f) / 5f * b.size.y, b.center.z));
            extent.AddRange(body);
            for (int i = 0; i < 8; i++)
                extent.Add(new Vector3((i & 1) == 0 ? b.min.x : b.max.x, (i & 2) == 0 ? b.min.y : b.max.y, (i & 4) == 0 ? b.min.z : b.max.z));
        }

        // 자식 렌더러의 메시 정점 → 복셀로 솎아 100~200개(+극값) + 가시율용 ~20개 + 가림 캡슐 반지름. 에디터(프리팹 생성)와 런타임 둘 다 사용
        public static void SampleMeshPoints(PersonAgent pa)
        {
            var parents = new List<Transform>();
            var locals = new List<Vector3>();
            var xs = new List<float>(); var ys = new List<float>(); var zs = new List<float>();
            Vector3 origin = pa.transform.position;
            Quaternion toLocal = Quaternion.Inverse(pa.transform.rotation); // 인물 기준 축 (스폰 방향과 무관하게 같은 결과)
            Mesh baked = null;
            float minY = float.MaxValue, maxY = float.MinValue;
            foreach (var r in pa.GetComponentsInChildren<Renderer>())
            {
                Mesh mesh = null;
                if (r is SkinnedMeshRenderer smr)
                {
                    if (baked == null) baked = new Mesh();
                    try { smr.BakeMesh(baked, true); mesh = baked; } catch { mesh = null; }
                }
                else if (r is MeshRenderer)
                {
                    var mf = r.GetComponent<MeshFilter>();
                    mesh = mf != null ? mf.sharedMesh : null;
                }
                if (mesh == null) continue;
                Vector3[] verts;
                try { verts = mesh.vertices; } catch { continue; } // 플레이어 빌드에서 Read/Write 꺼진 메시
                if (verts == null) continue;
                bool skinned = r is SkinnedMeshRenderer;
                foreach (var v in verts)
                {
                    // BakeMesh(useScale=true) 결과는 스케일 포함 로컬 → 회전·이동만 적용
                    Vector3 w = skinned ? r.transform.position + r.transform.rotation * v : r.transform.TransformPoint(v);
                    Vector3 rel = toLocal * (w - origin);
                    xs.Add(rel.x); ys.Add(rel.y); zs.Add(rel.z);
                    parents.Add(r.transform);
                    locals.Add(skinned ? r.transform.InverseTransformPoint(w) : v);
                    if (rel.y < minY) minY = rel.y;
                    if (rel.y > maxY) maxY = rel.y;
                }
            }
            if (baked != null) { if (Application.isPlaying) Object.Destroy(baked); else Object.DestroyImmediate(baked); }
            if (xs.Count == 0) return;
            float h = Mathf.Max(0.5f, maxY - minY);
            var sel = GtSampling.SampleWithExtremes(xs, ys, zs, h, SampleMin, SampleMax);
            var vis = GtSampling.VisSubset(xs, ys, zs, sel, h, VisTarget);
            pa.gtSampleParents = new List<Transform>();
            pa.gtSampleLocals = new List<Vector3>();
            foreach (int i in sel) { pa.gtSampleParents.Add(parents[i]); pa.gtSampleLocals.Add(locals[i]); }
            pa.gtVisIndices = new List<int>(vis);
            pa.occluderRadius = GtSampling.OccluderRadius(xs, ys, zs);
        }
    }
}
