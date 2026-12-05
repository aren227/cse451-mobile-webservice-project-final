// CCTV 카메라: id/한글 이름 + 매니페스트용 위치·화각 (contracts §1: x=Unity x, y=Unity z, yaw=eulerAngles.y)
using CSE451.Core;
using UnityEngine;
#if UNITY_EDITOR
using UnityEditor;
#endif

namespace CSE451
{
    [RequireComponent(typeof(Camera))]
    public class CctvCamera : MonoBehaviour
    {
        public string id = "cam01";
        public string displayName = "카메라";
        [Header("기즈모 (화면 해상도 기준 40px 기록 한계까지 표시)")]
        public int gizmoWidth = 1280;
        public int gizmoHeight = 720;
        public Color gizmoColor = new Color(1f, 0.3f, 0.2f, 0.9f);

        Camera _cam;
        public Camera Cam => _cam != null ? _cam : (_cam = GetComponent<Camera>());

        public float X => transform.position.x;
        public float Y => transform.position.z;
        public float HeightM => transform.position.y;
        public float YawDeg => (float)Angles.NormYaw(transform.eulerAngles.y);
        public float PitchDeg => (float)Angles.NormPitch(transform.eulerAngles.x);
        public float FovDeg => Cam.fieldOfView;

        // 키 1.7m 사람이 bbox 40px가 되는 깊이
        public float RecordRange(int heightPx) =>
            0.5f * heightPx / Mathf.Tan(FovDeg * 0.5f * Mathf.Deg2Rad) * 1.7f / AppearanceMerger.MinHeightPx;

        void OnDrawGizmos()
        {
            var c = Cam;
            if (c == null) return;
            float aspect = gizmoWidth / (float)gizmoHeight;
            float range = RecordRange(gizmoHeight);
            Gizmos.color = gizmoColor;
            var m = Gizmos.matrix;
            Gizmos.matrix = Matrix4x4.TRS(transform.position, transform.rotation, Vector3.one);
            Gizmos.DrawFrustum(Vector3.zero, c.fieldOfView, Mathf.Min(range, 8f), c.nearClipPlane, aspect);
            Gizmos.matrix = m;

            // 지면 발자국: 화면 네 모서리 광선 ∩ 보행면(높이 0.15), 기록 한계 깊이에서 자름
            float th = Mathf.Tan(c.fieldOfView * 0.5f * Mathf.Deg2Rad);
            Vector3 f = transform.forward, r = transform.right, u = transform.up, o = transform.position;
            Vector3[] pts = new Vector3[4];
            Vector2[] uv = { new Vector2(-1, -1), new Vector2(1, -1), new Vector2(1, 1), new Vector2(-1, 1) };
            float groundY = CityLayout.CurbH;
            for (int i = 0; i < 4; i++)
            {
                Vector3 d = f + r * (uv[i].x * th * aspect) + u * (uv[i].y * th);
                float tMax = range / Mathf.Max(0.01f, Vector3.Dot(d, f));
                float t = d.y < -1e-4f ? (groundY - o.y) / d.y : tMax;
                t = Mathf.Min(t, tMax);
                pts[i] = o + d * t;
                pts[i].y = Mathf.Max(groundY, pts[i].y);
            }
            Gizmos.color = new Color(gizmoColor.r, gizmoColor.g, gizmoColor.b, 0.6f);
            for (int i = 0; i < 4; i++)
            {
                Gizmos.DrawLine(pts[i], pts[(i + 1) % 4]);
                Gizmos.DrawLine(o, pts[i]);
            }
#if UNITY_EDITOR
            Handles.color = gizmoColor;
            Handles.Label(o + Vector3.up * 1.2f, $"{id} {displayName}\nyaw {YawDeg:F0} pitch {PitchDeg:F0} fov {FovDeg:F0}");
#endif
        }
    }
}
